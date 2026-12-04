from __future__ import annotations

import gzip
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.stack.fake_upstream import Reply, Upstream, call, fake_upstream
from tidewater.core.errors import UsageError
from tidewater.core.protocols import Stage, StoreOp
from tidewater.meter.meter import RequestMeter
from tidewater.meter.prices import load_price_table
from tidewater.stack.forward import parse_request
from tidewater.stack.proxy import S3Proxy, classify, main, multi_delete_keys, split_path, under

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


def test_hold_ignores_other_clients_and_expires(proxy: S3Proxy) -> None:
    hold = proxy.hold("engine", under("data/"), timeout_s=0.2)
    assert call(proxy.ports["writer"], "PUT", "/b/data/x", b"1").status == 200
    assert not hold.wait_reached(0.05)
    assert call(proxy.ports["engine"], "PUT", "/b/data/x", b"1").status == 200
    assert hold.wait_reached(1)
    assert hold.expired
    with pytest.raises(UsageError):
        proxy.hold("engine", under("x"), timeout_s=0)


def test_stop_releases_parked_requests(upstream: Upstream, meter: RequestMeter) -> None:
    s3 = S3Proxy(("127.0.0.1", upstream.port), meter)
    port = s3.add_listener("engine")
    hold = s3.hold("engine", under("data/"))
    unused = s3.hold("engine", under("never/"))
    outcome: list[object] = []

    def run() -> None:
        try:
            outcome.append(call(port, "PUT", "/b/data/x", b"1").status)
        except OSError as exc:
            outcome.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    assert hold.wait_reached(10)
    s3.stop()
    thread.join(timeout=10)
    assert len(outcome) == 1
    assert not hold.expired
    assert not unused.wait_reached(0.01)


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
