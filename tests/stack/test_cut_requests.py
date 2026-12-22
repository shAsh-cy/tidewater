"""A client that is cut off at each point of a request: what the store carried out is on record once."""

from __future__ import annotations

import socket
import threading
from collections import Counter
from collections.abc import Iterator

import pytest

from tests.stack.fake_upstream import Sending, Upstream, call, fake_upstream
from tests.stack.test_own_listeners import cut_off_while_the_store_works, store_proxy
from tidewater.core.protocols import StoreOp
from tidewater.meter.meter import RequestMeter
from tidewater.meter.prices import load_price_table
from tidewater.stack.catalog_proxy import CatalogProxy, FaultKind
from tidewater.stack.forward import Exchange
from tidewater.stack.proxy import S3Proxy, under

COMMIT = "/catalog/v1/p/namespaces/db/tables/t"
PART = "/b/wh/data/a.parquet?partNumber=1&uploadId=u-7"
COMPLETE = "/b/wh/data/a.parquet?uploadId=u-7"
KEYS = b"<Delete><Object><Key>wh/data/a.parquet</Key></Object><Object><Key>wh/data/b.parquet</Key></Object></Delete>"
UNFINISHED = [
    ("PUT", "/b/wh/data/a.parquet", 3_000_000),
    ("PUT", PART, 3_000_000),
    ("POST", COMPLETE, 400),
    ("POST", "/b?delete", 400),
]


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def s3(upstream: Upstream) -> Iterator[S3Proxy]:
    with store_proxy(upstream) as running:
        yield running


class ToldCatalog(CatalogProxy):
    """A catalog proxy that says when it is done with a request, whatever became of it."""

    def __init__(self, upstream: tuple[str, int]) -> None:
        super().__init__(upstream)
        self.done = threading.Semaphore(0)

    def completed(self, exchange: Exchange) -> None:
        super().completed(exchange)
        self.done.release()


@pytest.fixture
def catalog(upstream: Upstream) -> Iterator[ToldCatalog]:
    running = ToldCatalog(("127.0.0.1", upstream.port))
    running.add_listener("engine0")
    try:
        yield running
    finally:
        running.stop()


def head(method: str, target: str, framing: str) -> bytes:
    return f"{method} {target} HTTP/1.1\r\nHost: x\r\n{framing}\r\n\r\n".encode()


@pytest.mark.parametrize(("method", "target", "size"), UNFINISHED)
@pytest.mark.parametrize("cut_by", ["client", "end of the run"])
def test_a_request_whose_body_never_arrived_whole_is_not_on_record_and_its_repeat_is(
    s3: S3Proxy, method: str, target: str, size: int, cut_by: str
) -> None:
    """The hold only says that the proxy has begun with the request: it is opened before the cut."""
    port = s3.ports["engine0"]
    begun = s3.hold("engine0", under(""))
    with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
        client.sendall(head(method, target, f"Content-Length: {size}") + b"x" * 100)
        assert begun.wait_reached(10)
        begun.release()
        client.sendall(b"x" * (size // 2))
        if cut_by == "end of the run":
            s3.hang_up("engine0")
    s3.hang_up("engine0")  # returns when the request that was cut has ended
    assert s3.records() == ()
    assert call(port, method, target, b"y" * size).status == 200
    assert s3.settle()
    (record,) = s3.records()
    assert (record.status, record.client_status, record.bytes_in) == (200, 200, size)


@pytest.mark.parametrize(
    ("request_sent", "api", "op"),
    [
        (("POST", "/b/wh/data/a.parquet?uploads", b""), "CreateMultipartUpload", StoreOp.MULTIPART),
        (("PUT", PART, b"x" * 700_000), "UploadPart", StoreOp.MULTIPART),
        (("POST", COMPLETE, b"<Complete/>"), "CompleteMultipartUpload", StoreOp.MULTIPART),
        (("DELETE", COMPLETE, b""), "AbortMultipartUpload", StoreOp.DELETE),
    ],
)
def test_each_request_of_a_multipart_upload_is_on_record_once_when_its_answer_is_cut_off(
    s3: S3Proxy, upstream: Upstream, request_sent: tuple[str, str, bytes], api: str, op: StoreOp
) -> None:
    cut_off_while_the_store_works(upstream, s3, request_sent)
    (record,) = s3.records()
    assert (record.api, record.op, record.status, record.client_status) == (api, op, 200, 0)
    assert record.bytes_in == len(request_sent[2])


def test_a_multi_object_delete_whose_answer_is_cut_off_names_every_key(s3: S3Proxy, upstream: Upstream) -> None:
    cut_off_while_the_store_works(upstream, s3, ("POST", "/b?delete", KEYS))
    (record,) = s3.records()
    assert record.deleted_keys == ("wh/data/a.parquet", "wh/data/b.parquet")


@pytest.mark.parametrize("status", [204, 404, 503])
def test_the_record_of_a_cut_request_has_the_status_the_store_gave(
    s3: S3Proxy, upstream: Upstream, status: int
) -> None:
    """A delete the store refused must not look like one it carried out."""
    cut_off_while_the_store_works(upstream, s3, ("DELETE", f"/status/{status}", b""))
    (record,) = s3.records()
    assert (record.status, record.client_status) == (status, 0)


def test_a_request_sent_again_after_its_answer_was_cut_off_is_on_record_twice(upstream: Upstream) -> None:
    """The store carried it out twice, and each is metered as one request."""
    meter = RequestMeter()
    s3 = S3Proxy(("127.0.0.1", upstream.port), meter)
    s3.add_listener("engine0")
    try:
        cut_off_while_the_store_works(upstream, s3, ("DELETE", "/b/wh/data/a.parquet", b""))
        assert call(s3.ports["engine0"], "DELETE", "/b/wh/data/a.parquet").status == 200
        assert s3.settle()
    finally:
        s3.stop()
    assert [(record.status, record.client_status) for record in s3.records()] == [(200, 0), (200, 200)]
    assert meter.requests(load_price_table("r2"), operation="engine0").free_ops == 2


def test_many_requests_cut_at_the_same_moment_are_each_on_record_once(s3: S3Proxy, upstream: Upstream) -> None:
    upstream.may_answer.clear()
    count = 12
    sent = {
        client: [Sending(s3.ports[client], "PUT", f"/b/wh/data/{client}-{index}.parquet") for index in range(count)]
        for client in ("engine0", "engine1")
    }
    for _ in range(2 * count):
        assert upstream.arrived.acquire(timeout=10)
    cutting = [threading.Thread(target=s3.hang_up, args=(client,), daemon=True) for client in sent]
    for thread in cutting:
        thread.start()
    assert [sending.status() for sendings in sent.values() for sending in sendings] == [None] * 2 * count
    upstream.may_answer.set()
    for thread in cutting:
        thread.join(20)
        assert not thread.is_alive()
    carried_out = Counter(f"PUT /b/{record.key}" for record in s3.records())
    assert carried_out == Counter(upstream.targets())
    assert set(carried_out.values()) == {1}
    assert {(record.status, record.client_status) for record in s3.records()} == {(200, 0)}
    assert Counter(record.client for record in s3.records()) == {"engine0": count, "engine1": count}


def test_a_commit_that_is_repeated_after_its_answer_was_cut_off_has_two_records(
    catalog: CatalogProxy, upstream: Upstream
) -> None:
    cut_off_while_the_store_works(upstream, catalog, ("POST", COMMIT, b"{}"))
    assert call(catalog.ports["engine0"], "POST", COMMIT, b"{}").status == 200
    assert catalog.settle()
    assert [(record.status, record.upstream_status) for record in catalog.records()] == [(0, 200), (200, 200)]


def test_a_commit_that_never_arrived_whole_is_not_recorded_as_applied(catalog: ToldCatalog) -> None:
    with socket.create_connection(("127.0.0.1", catalog.ports["engine0"]), timeout=10) as client:
        client.sendall(head("POST", COMMIT, "Content-Length: 1000") + b"{")
    assert catalog.done.acquire(timeout=10)
    (record,) = catalog.records()
    assert (record.status, record.upstream_status, record.commit_target) == (0, 0, "db.t")


@pytest.mark.parametrize("kind", [FaultKind.AMBIGUOUS_STATUS, FaultKind.AMBIGUOUS_DROP])
def test_a_commit_fault_counts_as_fired_when_the_client_leaves_after_the_catalog_applied_it(
    catalog: CatalogProxy, upstream: Upstream, kind: FaultKind
) -> None:
    fault = catalog.arm("engine0", kind)
    cut_off_while_the_store_works(upstream, catalog, ("POST", COMMIT, b"{}"))
    assert fault.fired == 1


def test_a_client_that_leaves_while_the_store_works_does_not_end_the_request(s3: S3Proxy, upstream: Upstream) -> None:
    """The client closes by itself, and the next request on a new connection is served meanwhile."""
    upstream.may_answer.clear()
    with socket.create_connection(("127.0.0.1", s3.ports["engine0"]), timeout=10) as client:
        client.sendall(head("DELETE", "/b/wh/data/a.parquet", "Content-Length: 0"))
        assert upstream.arrived.acquire(timeout=10)
    again = Sending(s3.ports["engine0"], "DELETE", "/b/wh/data/a.parquet")
    assert upstream.arrived.acquire(timeout=10)
    upstream.may_answer.set()
    assert again.status() == 200
    s3.hang_up("engine0")
    assert [(record.api, record.status) for record in s3.records()] == [("DeleteObject", 200)] * 2
