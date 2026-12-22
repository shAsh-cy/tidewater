"""A maintainer's listeners are its own: what one process does never touches the other's."""

from __future__ import annotations

import contextlib
import http.client
import socket
import threading
from collections import Counter
from collections.abc import Callable, Iterator

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.stack.fake_upstream import Sending, Upstream, call, fake_upstream
from tidewater.core.errors import EnvironmentProblemError
from tidewater.meter.null import NullMeter
from tidewater.stack import forward
from tidewater.stack.catalog_proxy import CatalogProxy, FaultKind
from tidewater.stack.proxy import Hold, HoldEnd, S3Proxy, under

MAINTAINERS = ("engine0", "engine1", "engine2")
COMMIT = "/catalog/v1/p/namespaces/db/tables/t"
DATA_PUT = under("data/", method="PUT")


@contextlib.contextmanager
def store_proxy(upstream: Upstream) -> Iterator[S3Proxy]:
    running = S3Proxy(("127.0.0.1", upstream.port), NullMeter())
    for client in MAINTAINERS:
        running.add_listener(client)
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def s3(upstream: Upstream) -> Iterator[S3Proxy]:
    with store_proxy(upstream) as running:
        yield running


@pytest.fixture
def catalog(upstream: Upstream) -> Iterator[CatalogProxy]:
    running = CatalogProxy(("127.0.0.1", upstream.port))
    for client in MAINTAINERS:
        running.add_listener(client)
    try:
        yield running
    finally:
        running.stop()


def test_a_process_is_known_by_the_port_it_sends_to_whatever_its_connection_did_before(s3: S3Proxy) -> None:
    """Many connections, one used again and again, and one opened to the port of the other."""
    hold = s3.hold("engine1", DATA_PUT)
    reused = http.client.HTTPConnection("127.0.0.1", s3.ports["engine0"], timeout=10)
    for index in range(20):
        reused.request("PUT", f"/b/wh/data/{index}.parquet", b"rows")
        assert reused.getresponse().read()
    reused.close()
    many = [Sending(s3.ports["engine0"], "PUT", f"/b/wh/data/many-{index}.parquet") for index in range(20)]
    assert [sending.status() for sending in many] == [200] * 20
    assert hold.request is None

    strayed = Sending(s3.ports["engine1"], "PUT", "/b/wh/data/0.parquet")
    assert hold.wait_reached(10)
    hold.release()
    assert strayed.status() == 200
    assert s3.settle()
    assert Counter(record.client for record in s3.records()) == {"engine0": 40, "engine1": 1}


def test_a_hold_that_is_set_again_parks_only_what_comes_after_it(s3: S3Proxy, upstream: Upstream) -> None:
    for turn in range(10):
        target = f"/b/wh/data/{turn % 2}.parquet"
        first = s3.hold("engine0", DATA_PUT)
        dropped = Sending(s3.ports["engine0"], "PUT", target)
        assert first.wait_reached(10)
        first.discard()
        assert dropped.status() is None
        second = s3.hold("engine0", DATA_PUT)
        assert second.request is None
        kept = Sending(s3.ports["engine0"], "PUT", target)
        assert second.wait_reached(10)
        assert len(upstream.targets()) == turn
        second.release()
        assert kept.status() == 200
        assert (first.ended, second.ended) == (HoldEnd.DISCARDED, HoldEnd.RELEASED)


def test_a_commit_fault_waits_for_its_own_maintainer_while_that_one_is_held(
    s3: S3Proxy, catalog: CatalogProxy, upstream: Upstream
) -> None:
    hold = s3.hold("engine0", DATA_PUT)
    fault = catalog.arm("engine0", FaultKind.DEFINITE_CONFLICT)
    held = Sending(s3.ports["engine0"], "PUT", "/b/wh/data/a.parquet")
    assert hold.wait_reached(10)
    for other in ("engine1", "engine2"):
        assert call(s3.ports[other], "PUT", "/b/wh/data/a.parquet", b"rows").status == 200
        assert call(catalog.ports[other], "POST", COMMIT, b"{}").status == 200
        s3.hang_up(other)
        catalog.hang_up(other)
    assert fault.fired == 0
    assert held.waiting
    hold.release()
    assert held.status() == 200
    assert call(catalog.ports["engine0"], "POST", COMMIT, b"{}").status == 409
    assert fault.wait_fired(10)
    assert upstream.targets().count(f"POST {COMMIT}") == 2


def test_a_run_is_launched_and_held_while_another_is_being_cut_off(s3: S3Proxy, upstream: Upstream) -> None:
    """The end of one run waits for the store. The start of the other does not wait with it."""
    upstream.may_answer.clear()
    ending = Sending(s3.ports["engine0"], "PUT", "/b/wh/data/last.parquet")
    assert upstream.arrived.acquire(timeout=10)
    cutting = threading.Thread(target=s3.hang_up, args=("engine0",), daemon=True)
    cutting.start()
    assert ending.status() is None
    hold = s3.hold("engine1", DATA_PUT)
    starting = Sending(s3.ports["engine1"], "PUT", "/b/wh/data/last.parquet")
    assert hold.wait_reached(10)
    assert cutting.is_alive()
    upstream.may_answer.set()
    cutting.join(10)
    assert not cutting.is_alive()
    assert starting.waiting
    assert hold.ended is None
    hold.release()
    assert starting.status() == 200


def test_closing_a_listener_drops_what_is_parked_there_and_no_other_hold(s3: S3Proxy, upstream: Upstream) -> None:
    mine, other = (s3.hold(client, DATA_PUT) for client in ("engine0", "engine1"))
    parked = [Sending(s3.ports[client], "PUT", "/b/wh/data/a.parquet") for client in ("engine0", "engine1")]
    assert mine.wait_reached(10)
    assert other.wait_reached(10)
    s3.remove_listener("engine0")
    assert parked[0].status() is None
    assert (mine.ended, other.ended) == (HoldEnd.DISCARDED, None)
    assert upstream.targets() == []
    other.release()
    assert parked[1].status() == 200


def test_a_store_that_never_answers_is_reported_and_the_port_is_still_given_back(
    s3: S3Proxy, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next run must not start while a request of the last one may still take effect."""
    monkeypatch.setattr(forward, "HANG_UP_LIMIT_S", 0.05)
    upstream.may_answer.clear()
    stuck = Sending(s3.ports["engine0"], "PUT", "/b/wh/data/last.parquet")
    assert upstream.arrived.acquire(timeout=10)
    with pytest.raises(EnvironmentProblemError, match="still being served"):
        s3.hang_up("engine0")
    assert stuck.status() is None
    port = s3.ports["engine0"]
    s3.remove_listener("engine0")
    with pytest.raises(ConnectionRefusedError):
        call(port, "GET", "/b/wh/data/last.parquet")
    upstream.may_answer.set()
    assert s3.settle(10)


EVENTS = st.lists(
    st.tuples(st.sampled_from(["hold", "send", "send", "release", "discard", "hang_up"]), st.sampled_from(MAINTAINERS)),
    max_size=25,
)


class Model:
    """What each maintainer's requests must have become, kept beside a real proxy."""

    def __init__(self, s3: S3Proxy) -> None:
        self.s3 = s3
        self.standing: dict[str, Hold] = {}
        self.parked: dict[str, tuple[Sending, str]] = {}
        self.stored: list[tuple[str, str]] = []
        self.sent = 0

    def hold(self, client: str) -> None:
        if client not in self.standing:
            self.standing[client] = self.s3.hold(client, DATA_PUT)

    def send(self, client: str) -> None:
        self.sent += 1
        key = f"wh/data/{self.sent}.parquet"
        sending = Sending(self.s3.ports[client], "PUT", f"/b/{key}")
        if client in self.standing and client not in self.parked:
            assert self.standing[client].wait_reached(10)
            self.parked[client] = (sending, key)
            return
        assert sending.status() == 200
        self.stored.append((client, key))

    def release(self, client: str) -> None:
        self._end(client, Hold.release, 200)

    def discard(self, client: str) -> None:
        self._end(client, Hold.discard, None)

    def hang_up(self, client: str) -> None:
        self._end(client, lambda _hold: self.s3.hang_up(client), None)
        self.s3.hang_up(client)

    def _end(self, client: str, end: Callable[[Hold], None], status: int | None) -> None:
        if client not in self.standing:
            return
        end(self.standing.pop(client))
        if client in self.parked:
            sending, key = self.parked.pop(client)
            assert sending.status() == status
            if status is not None:
                self.stored.append((client, key))


@given(events=EVENTS)
@settings(max_examples=30, deadline=None)
def test_every_request_is_stored_once_for_its_sender_or_dropped_with_its_hold(events: list[tuple[str, str]]) -> None:
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        model = Model(s3)
        for event, client in events:
            getattr(model, event)(client)
            assert all(sending.waiting for sending, _key in model.parked.values())
        assert s3.settle()
        assert sorted((record.client, record.key) for record in s3.records()) == sorted(model.stored)
        assert sorted(upstream.targets()) == sorted(f"PUT /b/{key}" for _client, key in model.stored)


def cut_off_while_the_store_works(
    upstream: Upstream, proxy: S3Proxy | CatalogProxy, request: tuple[str, str, bytes]
) -> None:
    """Send ``request`` as engine0, and end its run after the store has it and before the store answers."""
    method, target, body = request
    upstream.may_answer.clear()
    with socket.create_connection(("127.0.0.1", proxy.ports["engine0"]), timeout=10) as engine:
        engine.sendall(f"{method} {target} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        assert upstream.arrived.acquire(timeout=10)
        ending = threading.Thread(target=proxy.hang_up, args=("engine0",), daemon=True)
        ending.start()
        with contextlib.suppress(ConnectionError):
            assert engine.recv(1) == b""
        upstream.may_answer.set()
        ending.join(10)
        assert not ending.is_alive()
    assert upstream.targets() == [f"{method} {target}"]


@pytest.mark.parametrize(
    ("request_sent", "api"),
    [
        (("PUT", "/b/wh/data/a.parquet", b"rows"), "PutObject"),
        (("DELETE", "/b/wh/data/a.parquet", b""), "DeleteObject"),
        (("POST", "/b?delete", b"<Delete><Object><Key>wh/data/a.parquet</Key></Object></Delete>"), "DeleteObjects"),
    ],
)
def test_a_request_the_store_carried_out_is_recorded_when_its_run_ends_before_the_answer(
    s3: S3Proxy, upstream: Upstream, request_sent: tuple[str, str, bytes], api: str
) -> None:
    """A late write or delete that took effect must be in the evidence: the proxy is all the
    harness knows of a black box."""
    cut_off_while_the_store_works(upstream, s3, request_sent)
    (record,) = s3.records()
    assert (record.client, record.api, record.status, record.client_status) == ("engine0", api, 200, 0)
    assert record.bytes_in == len(request_sent[2])


def test_settling_waits_for_the_requests_under_way_and_not_for_those_that_follow(
    s3: S3Proxy, upstream: Upstream
) -> None:
    """A parked engine goes on sending. A wait for a moment without any request might not end."""
    upstream.may_answer.clear()
    asked = Sending(s3.ports["engine0"], "PUT", "/b/wh/data/asked.parquet")
    assert upstream.arrived.acquire(timeout=10)
    assert not s3.settle(0.05)
    settled: list[bool] = []
    waiting = threading.Thread(target=lambda: settled.append(s3.settle(10)), daemon=True)
    waiting.start()
    upstream.may_answer.set()
    assert asked.status() == 200
    waiting.join(10)
    assert settled == [True]


def test_a_commit_the_catalog_applied_is_recorded_as_applied_when_its_run_ends_before_the_answer(
    catalog: CatalogProxy, upstream: Upstream
) -> None:
    cut_off_while_the_store_works(upstream, catalog, ("POST", COMMIT, b"{}"))
    (record,) = catalog.records()
    assert (record.client, record.status, record.upstream_status) == ("engine0", 0, 200)
