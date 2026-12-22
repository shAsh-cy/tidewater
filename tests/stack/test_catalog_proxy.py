from __future__ import annotations

import contextlib
import http.client
import json
from collections.abc import Iterator

import pytest

from tests.stack.fake_upstream import Sending, Upstream, call, fake_upstream
from tidewater.core.errors import UsageError
from tidewater.stack.catalog_proxy import CatalogProxy, FaultKind, commit_target
from tidewater.stack.forward import parse_request

COMMIT = "/catalog/v1/wh-uuid/namespaces/ns/tables/t"


@pytest.mark.parametrize(
    ("method", "target", "expected"),
    [
        ("POST", COMMIT, "ns.t"),
        ("POST", "/catalog/v1/namespaces/a%1Fb/tables/t", "a.b.t"),
        ("POST", "/catalog/v1/wh/transactions/commit", ""),
        ("GET", COMMIT, None),
        ("POST", "/catalog/v1/wh/namespaces/ns/tables", None),
        ("POST", COMMIT + "/metrics", None),
        ("POST", "/catalog/v1/wh/namespaces", None),
    ],
)
def test_commit_target(method: str, target: str, expected: str | None) -> None:
    assert commit_target(parse_request("c", method, target, {})) == expected


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def proxy(upstream: Upstream) -> Iterator[CatalogProxy]:
    catalog = CatalogProxy(("127.0.0.1", upstream.port))
    catalog.add_listener("engine")
    catalog.add_listener("writer")
    try:
        yield catalog
    finally:
        catalog.stop()


def test_requests_pass_through_and_are_labelled(proxy: CatalogProxy, upstream: Upstream) -> None:
    assert call(proxy.ports["engine"], "GET", "/catalog/v1/config?warehouse=tw").status == 200
    assert call(proxy.ports["writer"], "POST", COMMIT, b"{}").status == 200
    assert proxy.settle()
    records = proxy.records()
    assert [(r.client, r.method, r.status, r.commit_target, r.fault) for r in records] == [
        ("engine", "GET", 200, None, None),
        ("writer", "POST", 200, "ns.t", None),
    ]
    assert len(proxy.records(client="writer")) == 1
    assert len(upstream.seen) == 2
    proxy.clear_records()
    assert proxy.records() == ()


def test_definite_conflict_never_reaches_the_catalog(proxy: CatalogProxy, upstream: Upstream) -> None:
    fault = proxy.arm("engine", FaultKind.DEFINITE_CONFLICT)
    reply = call(proxy.ports["engine"], "POST", COMMIT, b'{"updates":[]}')
    assert reply.status == 409
    assert json.loads(reply.body)["error"]["type"] == "CommitFailedException"
    assert upstream.seen == []
    assert fault.wait_fired(5)
    record = proxy.records()[0]
    assert (record.status, record.upstream_status, record.fault) == (409, 0, FaultKind.DEFINITE_CONFLICT)
    assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 200
    assert fault.fired == 1


def test_ambiguous_status_applies_the_commit_then_hides_the_answer(proxy: CatalogProxy, upstream: Upstream) -> None:
    fault = proxy.arm("engine", FaultKind.AMBIGUOUS_STATUS, status=504)
    reply = call(proxy.ports["engine"], "POST", COMMIT, b'{"updates":[]}')
    assert reply.status == 504
    assert json.loads(reply.body)["error"]["code"] == 504
    assert upstream.targets() == [f"POST {COMMIT}"]
    assert fault.wait_fired(5)
    record = proxy.records()[0]
    assert (record.status, record.upstream_status) == (504, 200)


def test_ambiguous_drop_applies_the_commit_then_closes(proxy: CatalogProxy, upstream: Upstream) -> None:
    fault = proxy.arm("engine", FaultKind.AMBIGUOUS_DROP)
    with pytest.raises((http.client.HTTPException, ConnectionError)):
        call(proxy.ports["engine"], "POST", COMMIT, b'{"updates":[]}')
    assert upstream.targets() == [f"POST {COMMIT}"]
    assert fault.wait_fired(5)
    record = proxy.records()[0]
    assert (record.status, record.upstream_status, record.fault) == (0, 200, FaultKind.AMBIGUOUS_DROP)


def test_fault_applies_only_to_its_client_table_and_count(proxy: CatalogProxy) -> None:
    fault = proxy.arm("engine", FaultKind.DEFINITE_CONFLICT, table="ns.t", count=2)
    engine, writer = proxy.ports["engine"], proxy.ports["writer"]
    assert call(writer, "POST", COMMIT, b"{}").status == 200
    assert call(engine, "POST", COMMIT.replace("/t", "/other"), b"{}").status == 200
    assert call(engine, "POST", "/catalog/v1/wh/transactions/commit", b"{}").status == 200
    assert call(engine, "GET", COMMIT).status == 200
    assert not fault.wait_fired(0.01)
    assert [call(engine, "POST", COMMIT, b"{}").status for _ in range(3)] == [409, 409, 200]
    assert fault.wait_fired(5, times=2)
    assert fault.fired == 2


def test_transaction_commit_is_hit_by_an_untargeted_fault(proxy: CatalogProxy) -> None:
    proxy.arm("engine", FaultKind.DEFINITE_CONFLICT)
    assert call(proxy.ports["engine"], "POST", "/catalog/v1/wh/transactions/commit", b"{}").status == 409


def test_a_cancelled_fault_is_disarmed(proxy: CatalogProxy) -> None:
    fault = proxy.arm("engine", FaultKind.DEFINITE_CONFLICT)
    fault.cancel()
    assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 200
    assert fault.fired == 0


@pytest.mark.parametrize("kind", [FaultKind.AMBIGUOUS_STATUS, FaultKind.AMBIGUOUS_DROP])
@pytest.mark.parametrize("refusal", [409, 500])
def test_a_commit_the_catalog_refused_leaves_the_fault_armed(
    proxy: CatalogProxy, upstream: Upstream, kind: FaultKind, refusal: int
) -> None:
    """The client gets the catalog's own answer, and the next commit that is applied meets the fault."""
    fault = proxy.arm("engine", kind, status=504)
    refused = f"/status/v1/wh/namespaces/ns/tables/{refusal}"
    assert call(proxy.ports["engine"], "POST", refused, b"{}").status == refusal
    assert proxy.settle()
    assert fault.fired == 0
    with contextlib.suppress(http.client.HTTPException, ConnectionError):
        assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 504
    assert fault.wait_fired(5)
    assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 200
    assert proxy.settle()
    assert [(record.upstream_status, record.fault) for record in proxy.records()] == [
        (refusal, None),
        (200, kind),
        (200, None),
    ]


def test_a_fault_cancelled_while_its_commit_is_refused_stays_cancelled(proxy: CatalogProxy, upstream: Upstream) -> None:
    upstream.may_answer.clear()
    fault = proxy.arm("engine", FaultKind.AMBIGUOUS_STATUS)
    refused = Sending(proxy.ports["engine"], "POST", "/status/v1/wh/namespaces/ns/tables/409")
    assert upstream.arrived.acquire(timeout=10)
    fault.cancel()
    upstream.may_answer.set()
    assert refused.status() == 409
    assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 200
    assert fault.fired == 0


def test_arm_validates_arguments(proxy: CatalogProxy) -> None:
    with pytest.raises(UsageError):
        proxy.arm("engine", FaultKind.AMBIGUOUS_STATUS, count=0)
    with pytest.raises(UsageError):
        proxy.arm("engine", FaultKind.AMBIGUOUS_STATUS, status=200)


def test_endpoint_rewrite_points_each_client_at_its_own_listener(proxy: CatalogProxy) -> None:
    proxy.set_endpoint_rewrite("engine", "http://127.0.0.1:1111", "http://127.0.0.1:2222")
    headers = {"X-S3-Endpoint": "http://127.0.0.1:1111", "Accept-Encoding": "gzip"}
    engine = json.loads(call(proxy.ports["engine"], "GET", "/headers", headers=headers).body)
    writer = json.loads(call(proxy.ports["writer"], "GET", "/headers", headers=headers).body)
    assert engine["x-s3-endpoint"] == "http://127.0.0.1:2222"
    assert writer["x-s3-endpoint"] == "http://127.0.0.1:1111"
    assert "accept-encoding" not in engine
    assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 200
    proxy.arm("engine", FaultKind.DEFINITE_CONFLICT)
    assert call(proxy.ports["engine"], "POST", COMMIT, b"{}").status == 409
