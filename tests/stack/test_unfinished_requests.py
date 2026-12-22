"""What was never sent whole must not be completed by the proxy, nor counted as applied."""

from __future__ import annotations

import socket

import pytest

from tests.stack.fake_upstream import fake_upstream
from tests.stack.test_cut_requests import COMMIT, ToldCatalog, head
from tidewater.meter.null import NullMeter
from tidewater.stack.catalog_proxy import FaultKind
from tidewater.stack.proxy import S3Proxy

DELETE = head("DELETE", "/b/wh/data/a.parquet", "Content-Length: 0")
UPLOAD = head("PUT", "/b/wh/data/a.parquet", "Content-Length: 4")
CHUNKED = head("PUT", "/b/wh/data/a.parquet", "Transfer-Encoding: chunked")
UNFINISHED = {
    "a chunked upload after its first chunk": CHUNKED + b"4\r\nrows\r\n",
    "a chunked upload before its first chunk": CHUNKED,
    "a delete before the end of its head": DELETE[:-2],
    "a delete inside its last header": DELETE[: -len("Length: 0\r\n\r\n")],
    "an upload before the header with its length": UPLOAD[: UPLOAD.index(b"Content-Length")],
}


@pytest.mark.parametrize("sent", UNFINISHED.values(), ids=UNFINISHED)
def test_a_request_its_client_never_finished_does_not_reach_the_store_as_a_whole_one(sent: bytes) -> None:
    """The end of the connection is not the end of a request: without the proxy the store would drop it."""
    with fake_upstream() as upstream:
        s3 = S3Proxy(("127.0.0.1", upstream.port), NullMeter())
        try:
            with socket.create_connection(("127.0.0.1", s3.add_listener("engine0")), timeout=10) as client:
                client.sendall(sent)
                client.shutdown(socket.SHUT_WR)
                while client.recv(1000):  # until the proxy has closed its side: it is done with the request
                    pass
            s3.hang_up("engine0")
            assert upstream.targets() == []
            assert s3.records() == ()
        finally:
            s3.stop()


@pytest.mark.parametrize("kind", list(FaultKind))
def test_a_commit_fault_has_not_fired_when_the_catalog_never_got_the_commit(kind: FaultKind) -> None:
    """An ambiguous commit is one the catalog applied. A cell is judged by whether the fault fired."""
    with fake_upstream() as upstream:
        catalog = ToldCatalog(("127.0.0.1", upstream.port))
        try:
            fault = catalog.arm("engine0", kind)
            with socket.create_connection(("127.0.0.1", catalog.add_listener("engine0")), timeout=10) as client:
                client.sendall(head("POST", COMMIT, "Content-Length: 1000") + b"{")
            assert catalog.done.acquire(timeout=10)
            assert [record.upstream_status for record in catalog.records()] == [0]
            assert fault.fired == 0
        finally:
            catalog.stop()
