from __future__ import annotations

import contextlib
import gzip
import http.client
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.stack.fake_upstream import Reply, Upstream, call, fake_upstream
from tidewater.core.errors import UsageError
from tidewater.core.protocols import Stage, StoreOp
from tidewater.meter.meter import RequestMeter
from tidewater.meter.prices import load_price_table
from tidewater.stack.forward import parse_request
from tidewater.stack.proxy import Hold, HoldEnd, S3Proxy, classify, main, multi_delete_keys, split_path, under

CASES = [
    ("GET", "/", {}, StoreOp.LIST, "ListBuckets"),
    ("GET", "/b", {}, StoreOp.LIST, "ListObjects"),
    ("GET", "/b/?prefix=wh/", {}, StoreOp.LIST, "ListObjects"),
    ("GET", "/b?list-type=2&prefix=wh/", {}, StoreOp.LIST, "ListObjectsV2"),
    ("GET", "/b?uploads", {}, StoreOp.LIST, "ListMultipartUploads"),
    ("GET", "/b?versions", {}, StoreOp.LIST, "ListObjectVersions"),
    ("GET", "/b?location", {}, StoreOp.GET, "GetBucketSubresource"),
    ("GET", "/b/k/x.parquet", {}, StoreOp.GET, "GetObject"),
    ("GET", "/b/k?uploadId=u1", {}, StoreOp.LIST, "ListParts"),
    ("HEAD", "/b/k", {}, StoreOp.HEAD, "HeadObject"),
    ("HEAD", "/b", {}, StoreOp.HEAD, "HeadBucket"),
    ("PUT", "/b", {}, StoreOp.PUT, "CreateBucket"),
    ("PUT", "/b?versioning", {}, StoreOp.PUT, "PutBucketSubresource"),
    ("PUT", "/b/k", {}, StoreOp.PUT, "PutObject"),
    ("PUT", "/b/k", {"x-amz-copy-source": "/b/other"}, StoreOp.COPY, "CopyObject"),
    ("PUT", "/b/k?partNumber=1&uploadId=u1", {}, StoreOp.MULTIPART, "UploadPart"),
    ("PUT", "/b/k?partNumber=1&uploadId=u1", {"X-Amz-Copy-Source": "/b/o"}, StoreOp.MULTIPART, "UploadPartCopy"),
    ("POST", "/b/k?uploads", {}, StoreOp.MULTIPART, "CreateMultipartUpload"),
    ("POST", "/b/k?uploadId=u1", {}, StoreOp.MULTIPART, "CompleteMultipartUpload"),
    ("POST", "/b?delete", {}, StoreOp.DELETE, "DeleteObjects"),
    ("POST", "/b/k", {}, StoreOp.PUT, "PostObject"),
    ("DELETE", "/b/k", {}, StoreOp.DELETE, "DeleteObject"),
    ("DELETE", "/b/k?uploadId=u1", {}, StoreOp.DELETE, "AbortMultipartUpload"),
    ("DELETE", "/b", {}, StoreOp.DELETE, "DeleteBucket"),
    ("OPTIONS", "/b/k", {}, StoreOp.GET, "Other"),
]


@pytest.mark.parametrize(("method", "target", "headers", "op", "api"), CASES)
def test_classification(method: str, target: str, headers: dict[str, str], op: StoreOp, api: str) -> None:
    assert classify(parse_request("c", method, target, headers)) == (op, api)


def test_split_path() -> None:
    assert split_path("/b/wh/data/x.parquet") == ("b", "wh/data/x.parquet")
    assert split_path("/b") == ("b", "")
    assert split_path("/") == ("", "")


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def meter() -> RequestMeter:
    return RequestMeter()


@pytest.fixture
def proxy(upstream: Upstream, meter: RequestMeter) -> Iterator[S3Proxy]:
    s3 = S3Proxy(("127.0.0.1", upstream.port), meter)
    s3.add_listener("engine")
    s3.add_listener("writer")
    try:
        yield s3
    finally:
        s3.stop()


def test_requests_are_recorded_by_client_label(proxy: S3Proxy, meter: RequestMeter) -> None:
    engine, writer = proxy.ports["engine"], proxy.ports["writer"]
    call(writer, "PUT", "/b/wh/data/a.parquet", b"x" * 1000)
    call(engine, "GET", "/big/500")
    call(engine, "HEAD", "/b/wh/data/a.parquet")
    call(engine, "GET", "/b?list-type=2&prefix=wh")
    call(engine, "DELETE", "/b/wh/data/a.parquet")

    assert proxy.settle()
    assert [(r.client, r.api, r.status) for r in proxy.records()] == [
        ("writer", "PutObject", 200),
        ("engine", "GetObject", 200),
        ("engine", "HeadObject", 200),
        ("engine", "ListObjectsV2", 200),
        ("engine", "DeleteObject", 200),
    ]
    put = proxy.records(client="writer")[0]
    assert (put.bucket, put.key, put.bytes_in, put.op) == ("b", "wh/data/a.parquet", 1000, StoreOp.PUT)
    assert put.latency_ns > 0

    r2 = load_price_table("r2")
    writer_requests = meter.requests(r2, operation="writer")
    assert (writer_requests.class_a, writer_requests.bytes_written) == (1, 1000)
    engine_requests = meter.requests(r2, operation="engine")
    assert (engine_requests.class_a, engine_requests.class_b, engine_requests.free_ops) == (1, 2, 1)
    assert meter.events(operation="engine")[0].nbytes == 500
    assert {e.stage for e in meter.events(operation="engine")} == {Stage.READ, Stage.LIST, Stage.DELETE}
    assert "parquet" not in json.dumps([e.to_dict() for e in meter.events()])

    proxy.clear_records()
    assert proxy.records() == ()


def test_set_operation_relabels_a_client(proxy: S3Proxy, meter: RequestMeter) -> None:
    proxy.set_operation("engine", "compact")
    call(proxy.ports["engine"], "GET", "/b/k")
    proxy.set_operation("engine", None)
    call(proxy.ports["engine"], "GET", "/b/k")
    assert proxy.settle()
    assert [e.operation for e in meter.events()] == ["engine:compact", "engine"]


def test_unreachable_upstream_is_not_metered(meter: RequestMeter) -> None:
    with fake_upstream() as gone:
        dead = gone.port
    s3 = S3Proxy(("127.0.0.1", dead), meter)
    try:
        assert call(s3.add_listener("engine"), "GET", "/b/k").status == 502
    finally:
        s3.stop()
    assert meter.events() == ()
    assert s3.records() == ()
    assert s3.settle()


def test_hold_parks_the_first_matching_request(proxy: S3Proxy, upstream: Upstream) -> None:
    hold = proxy.hold("engine", under("data/", method="PUT"))
    replies: list[Reply] = []
    engine = proxy.ports["engine"]

    def engine_run() -> None:
        call(engine, "GET", "/b/wh/metadata/v1.json")
        replies.append(call(engine, "PUT", "/b/wh/data/new.parquet", b"rows"))
        replies.append(call(engine, "PUT", "/b/wh/data/second.parquet", b"rows"))

    thread = threading.Thread(target=engine_run)
    thread.start()
    assert hold.wait_reached(10)
    assert hold.request is not None
    assert hold.request.path == "/b/wh/data/new.parquet"
    assert upstream.targets() == ["GET /b/wh/metadata/v1.json"]

    call(proxy.ports["writer"], "PUT", "/b/wh/data/concurrent.parquet", b"other")
    assert upstream.targets()[-1] == "PUT /b/wh/data/concurrent.parquet"
    assert replies == []

    hold.release()
    thread.join(timeout=10)
    assert [r.status for r in replies] == [200, 200]
    assert not hold.expired
    assert upstream.targets()[2:] == ["PUT /b/wh/data/new.parquet", "PUT /b/wh/data/second.parquet"]
    assert proxy.settle()
    held = next(r for r in proxy.records(client="engine") if r.key == "wh/data/new.parquet")
    assert held.latency_ns < 5_000_000_000


class Sending:
    """One request on its own thread, as a process that waits for its answer."""

    def __init__(self, port: int, method: str, target: str, start: threading.Barrier | None = None) -> None:
        self._answer: int | None = None
        self._thread = threading.Thread(target=self._send, args=(port, method, target, start), daemon=True)
        self._thread.start()

    def _send(self, port: int, method: str, target: str, start: threading.Barrier | None) -> None:
        if start is not None:
            start.wait(10)
        with contextlib.suppress(OSError, http.client.HTTPException):
            self._answer = call(port, method, target, b"rows").status

    @property
    def waiting(self) -> bool:
        return self._thread.is_alive()

    def status(self) -> int | None:
        """The status received, or None when the connection was closed without an answer."""
        self._thread.join(10)
        assert not self._thread.is_alive()
        return self._answer


def test_the_same_request_of_two_processes_at_the_same_moment_meets_each_its_own_hold(
    proxy: S3Proxy, upstream: Upstream
) -> None:
    """Only the port tells the two apart: method, path and body are equal and they start together."""
    clients = ("engine0", "engine1")
    ports = {client: proxy.add_listener(client) for client in clients}
    for turn in range(10):
        target = f"/b/wh/data/same-{turn}.parquet"
        holds = {client: proxy.hold(client, under("data/", method="PUT")) for client in clients}
        start = threading.Barrier(2)
        sent = {client: Sending(ports[client], "PUT", target, start) for client in clients}
        for client, hold in holds.items():
            assert hold.wait_reached(10)
            assert hold.request is not None
            assert hold.request.client == client
        assert f"PUT {target}" not in upstream.targets()

        first, second = clients if turn % 2 else reversed(clients)
        holds[first].release()
        assert sent[first].status() == 200
        assert proxy.settle()  # an answer can arrive before its request is on record
        assert sent[second].waiting
        assert upstream.targets().count(f"PUT {target}") == 1

        holds[second].release()
        assert sent[second].status() == 200
        assert proxy.settle()
        assert [record.client for record in proxy.records()[-2:]] == [first, second]


def test_a_request_never_reaches_the_hold_of_another_process(proxy: S3Proxy) -> None:
    """Without a hold of its own a process goes on, whatever the other one's hold waits for."""
    proxy.add_listener("engine0")
    proxy.add_listener("engine1")
    hold = proxy.hold("engine1", under("data/", method="PUT"))
    for index in range(20):
        assert call(proxy.ports["engine0"], "PUT", f"/b/wh/data/{index % 2}.parquet", b"rows").status == 200
    assert hold.request is None
    assert hold.ended is None


def test_every_repeat_of_the_parked_request_is_parked_and_other_requests_pass(proxy: S3Proxy) -> None:
    """Seen in the engine tier: the client sent a parked delete again after 3 s."""
    hold = proxy.hold("engine", under("data/", method="PUT"))
    engine = proxy.ports["engine"]
    first = Sending(engine, "PUT", "/b/wh/data/a.parquet")
    assert hold.wait_reached(10)
    repeats = [Sending(engine, "PUT", "/b/wh/data/a.parquet") for _ in range(9)]
    assert call(engine, "PUT", "/b/wh/data/b.parquet", b"rows").status == 200
    assert proxy.settle()
    assert [record.key for record in proxy.records()] == ["wh/data/b.parquet"]
    assert all(sending.waiting for sending in (first, *repeats))
    hold.release()
    assert [sending.status() for sending in (first, *repeats)] == [200] * 10
    assert proxy.settle()
    assert len(proxy.records(client="engine")) == 11


def test_hanging_up_drops_what_is_parked_and_ends_the_holds_of_that_client_only(
    proxy: S3Proxy, upstream: Upstream
) -> None:
    mine, other = (proxy.hold(client, under("data/", method="PUT")) for client in ("engine", "writer"))
    sent = Sending(proxy.ports["engine"], "PUT", "/b/wh/data/a.parquet")
    assert mine.wait_reached(10)
    proxy.hang_up("engine")
    assert sent.status() is None
    assert mine.ended is HoldEnd.DISCARDED
    assert other.ended is None
    assert proxy.settle()
    assert proxy.records() == ()
    assert upstream.targets() == []
    assert call(proxy.ports["engine"], "PUT", "/b/wh/data/a.parquet", b"rows").status == 200


CLIENTS = st.sampled_from(["engine0", "engine1"])
ARRIVALS = st.tuples(CLIENTS, st.sampled_from(["PUT", "DELETE"]), st.sampled_from(["/b/data/x", "/b/data/y"]))


@given(st.lists(st.one_of(ARRIVALS, st.sampled_from(["release", "discard"])), max_size=30))
def test_a_hold_takes_one_request_of_its_own_client_and_its_repeats(events: list[tuple[str, str, str] | str]) -> None:
    hold = Hold("engine0", under("data/", method="PUT"), 1.0)
    first: str | None = None
    end: str | None = None
    for event in events:
        if isinstance(event, str):
            getattr(hold, event)()
            end = end or event
            continue
        client, method, target = event
        wanted = end is None and client == "engine0" and method == "PUT" and first in (None, target)
        assert hold.takes(parse_request(client, method, target, {})) == wanted
        if wanted:
            first = target
    assert hold.wait_reached(0) == (first is not None)
    if end is not None:
        assert hold.park() == (end == "release")


def test_hold_ignores_other_clients_and_expires(proxy: S3Proxy) -> None:
    hold = proxy.hold("engine", under("data/"), timeout_s=0.2)
    assert call(proxy.ports["writer"], "PUT", "/b/data/x", b"1").status == 200
    assert not hold.wait_reached(0.05)
    assert call(proxy.ports["engine"], "PUT", "/b/data/x", b"1").status == 200
    assert hold.wait_reached(1)
    assert hold.expired
    with pytest.raises(UsageError):
        proxy.hold("engine", under("x"), timeout_s=0)
    with pytest.raises(UsageError, match="no listener"):
        proxy.hold("nobody", under("x"))


def test_stop_drops_parked_requests(upstream: Upstream, meter: RequestMeter) -> None:
    s3 = S3Proxy(("127.0.0.1", upstream.port), meter)
    port = s3.add_listener("engine")
    hold = s3.hold("engine", under("data/"))
    unused = s3.hold("engine", under("never/"))
    sent = Sending(port, "PUT", "/b/data/x")
    assert hold.wait_reached(10)
    s3.stop()
    assert sent.status() is None
    assert (hold.ended, unused.ended) == (HoldEnd.DISCARDED, HoldEnd.DISCARDED)
    assert not unused.wait_reached(0.01)
    assert upstream.targets() == []
    assert s3.records() == ()


def test_main_runs_until_stopped_and_exports(
    upstream: Upstream, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stop = threading.Event()
    export = tmp_path / "events.jsonl.gz"
    result: list[int] = []
    argv = ["--upstream", f"127.0.0.1:{upstream.port}", "--listen", "engine=0", "--export", str(export)]
    thread = threading.Thread(target=lambda: result.append(main(argv, stop=stop)))
    thread.start()
    line = ""
    for _ in range(200):
        line = capsys.readouterr().out
        if line:
            break
        stop.wait(0.02)
    port = json.loads(line)["listening"]["engine"]
    assert call(port, "PUT", "/b/k", b"abc").status == 200
    stop.set()
    thread.join(timeout=10)
    assert result == [0]
    lines = gzip.decompress(export.read_bytes()).decode().splitlines()
    assert json.loads(lines[0])["events_total"] == 1
    assert json.loads(lines[1])["op"] == "put"


@pytest.mark.parametrize(
    "argv",
    [
        ["--upstream", "nohost", "--listen", "engine=0"],
        ["--upstream", "127.0.0.1:1", "--listen", "engine"],
        ["--upstream", "127.0.0.1:1", "--listen", "=5"],
    ],
)
def test_main_rejects_bad_arguments(argv: list[str]) -> None:
    with pytest.raises(UsageError):
        main(argv, stop=threading.Event())


def test_multi_object_delete_keys_and_payload_bytes_are_recorded(proxy: S3Proxy, meter: RequestMeter) -> None:
    engine = proxy.ports["engine"]
    body = b"<Delete><Object><Key>wh/data/a.parquet</Key></Object><Object><Key>wh/a&amp;b</Key></Object></Delete>"
    call(engine, "POST", "/b?delete", body)
    call(engine, "PUT", "/b/wh/data/x?partNumber=1&uploadId=u-7", b"x" * 60, {"x-amz-decoded-content-length": "50"})
    call(engine, "POST", "/b/wh/data/x?uploadId=u-7", b"<Complete/>")
    assert proxy.settle()
    deleted, part, complete = proxy.records()
    assert deleted.deleted_keys == ("wh/data/a.parquet", "wh/a&b")
    assert (deleted.api, deleted.op) == ("DeleteObjects", StoreOp.DELETE)
    assert (part.api, part.bytes_in, part.payload_bytes, part.upload_id) == ("UploadPart", 60, 50, "u-7")
    assert (complete.api, complete.upload_id, complete.payload_bytes) == ("CompleteMultipartUpload", "u-7", 11)
    assert multi_delete_keys(b"") == ()
    written = [e.nbytes for e in meter.events() if e.op is StoreOp.MULTIPART]
    assert written == [50, 11]
