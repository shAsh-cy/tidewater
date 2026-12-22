"""A parked request that its client gives up, at each point and against every way a hold ends."""

from __future__ import annotations

import socket
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

import pytest

from tests.stack.fake_upstream import Sending, Upstream, call, fake_upstream
from tests.stack.test_own_listeners import DATA_PUT, store_proxy
from tidewater.core.deterministic import ManualClock
from tidewater.meter.null import NullMeter
from tidewater.stack import proxy
from tidewater.stack.proxy import Hold, HoldEnd, S3Proxy

TARGET = "/b/wh/data/a.parquet"
WHOLE = b"PUT /b/wh/data/a.parquet HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\nrows"
HEAD_ONLY = WHOLE[:-4]
HALF_A_BODY = WHOLE[:-2]
MAINTAINERS = ("engine0", "engine1")


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def s3(upstream: Upstream) -> Iterator[S3Proxy]:
    with store_proxy(upstream) as running:
        yield running


@pytest.fixture
def _gives_up_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proxy, "REPEAT_WAIT_S", 0.02)


def parked(s3: S3Proxy, client: str, hold: Hold, sent: bytes = WHOLE) -> socket.socket:
    connection = socket.create_connection(("127.0.0.1", s3.ports[client]), timeout=10)
    connection.sendall(sent)
    assert hold.wait_reached(10)
    return connection


def together(*actions: Callable[[], object]) -> None:
    """Start every action at the same moment and wait for all of them."""
    start = threading.Barrier(len(actions))
    failed: list[BaseException] = []

    def act(action: Callable[[], object]) -> None:
        start.wait(10)
        try:
            action()
        except BaseException as err:  # noqa: BLE001 - raised below, on the thread of the test
            failed.append(err)

    threads = [threading.Thread(target=act, args=(action,), daemon=True) for action in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
        assert not thread.is_alive(), "an end of the hold did not return"
    assert failed == []


def stored_as_recorded(s3: S3Proxy, upstream: Upstream) -> Counter[str]:
    assert s3.settle(10)
    recorded = Counter(f"PUT /b/{record.key}" for record in s3.records())
    assert recorded == Counter(upstream.targets())
    return recorded


@pytest.mark.usefixtures("_gives_up_at_once")
@pytest.mark.parametrize("sent", [HEAD_ONLY, HALF_A_BODY, WHOLE])
def test_a_request_given_up_while_parked_is_dropped_however_much_of_it_had_arrived(
    s3: S3Proxy, upstream: Upstream, sent: bytes
) -> None:
    hold = s3.hold("engine0", DATA_PUT)
    parked(s3, "engine0", hold, sent).close()
    together(hold.stands)
    assert hold.ended is HoldEnd.ABANDONED
    hold.release()
    assert hold.ended is HoldEnd.ABANDONED
    assert stored_as_recorded(s3, upstream) == {}
    assert call(s3.ports["engine0"], "PUT", TARGET, b"rows").status == 200


@pytest.mark.usefixtures("_gives_up_at_once")
@pytest.mark.parametrize("end", ["release", "discard"])
def test_both_maintainers_give_up_at_the_moment_their_holds_end(s3: S3Proxy, upstream: Upstream, end: str) -> None:
    """Whichever comes first: the hold ends once, and the store has what is on record."""
    expected = {"release": {HoldEnd.RELEASED, HoldEnd.ABANDONED}, "discard": {HoldEnd.DISCARDED, HoldEnd.ABANDONED}}
    for turn in range(20):
        holds = [s3.hold(client, DATA_PUT) for client in MAINTAINERS]
        connections = [parked(s3, client, hold) for client, hold in zip(MAINTAINERS, holds, strict=True)]
        leaving = [connection.close for connection in connections]
        ending = [getattr(hold, end) for hold in holds]
        together(*(leaving + ending if turn % 2 else ending + leaving))
        assert {hold.ended for hold in holds} <= expected[end]
        for client in MAINTAINERS:
            s3.hang_up(client)
        stored = stored_as_recorded(s3, upstream)
        assert stored.total() <= 2 * (turn + 1)
        if end == "discard":
            assert stored == {}


@pytest.mark.usefixtures("_gives_up_at_once")
def test_a_run_ended_at_the_moment_its_client_leaves_leaves_no_thread_and_no_descriptor(
    s3: S3Proxy, upstream: Upstream
) -> None:
    descriptors = Path("/proc/self/fd")
    counted = []
    for _turn in range(16):
        for client in MAINTAINERS:
            hold = s3.hold(client, DATA_PUT)
            together(parked(s3, client, hold).close, partial(s3.hang_up, client), hold.release)
            assert hold.ended is not None
            s3.hang_up(client)
        assert not [thread.name for thread in threading.enumerate() if thread.name.endswith("-connection")]
        stored_as_recorded(s3, upstream)
        counted.append(len(list(descriptors.iterdir())))
    assert max(counted[8:]) <= max(counted[:8])


def test_a_release_between_a_leaving_and_the_repeat_waits_and_forwards_the_repeat(
    s3: S3Proxy, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxy, "REPEAT_WAIT_S", 10.0)
    for _turn in range(10):
        hold = s3.hold("engine0", DATA_PUT)
        parked(s3, "engine0", hold).close()
        releasing = threading.Thread(target=hold.release, daemon=True)
        releasing.start()
        releasing.join(0.05)
        assert releasing.is_alive(), "a client that had left was taken for one that waits"
        repeated = Sending(s3.ports["engine0"], "PUT", TARGET)
        releasing.join(10)
        assert not releasing.is_alive()
        assert repeated.status() == 200
        assert hold.ended is HoldEnd.RELEASED
    assert stored_as_recorded(s3, upstream) == {f"PUT {TARGET}": 10}


@pytest.mark.usefixtures("_gives_up_at_once")
def test_a_hold_stands_while_one_of_several_repeats_is_still_waiting(s3: S3Proxy, upstream: Upstream) -> None:
    hold = s3.hold("engine0", DATA_PUT)
    waiting = Sending(s3.ports["engine0"], "PUT", TARGET)
    assert hold.wait_reached(10)
    for _repeat in range(3):
        with parked(s3, "engine0", hold) as leaving:
            leaving.shutdown(socket.SHUT_WR)
            assert leaving.recv(1) == b""  # the proxy has dropped this one
    assert hold.stands()
    assert waiting.waiting
    hold.release()
    assert waiting.status() == 200
    assert stored_as_recorded(s3, upstream) == {f"PUT {TARGET}": 1}


def test_a_repeat_does_not_start_the_time_of_its_hold_again(upstream: Upstream) -> None:
    """The repeat comes when the time is up, so it goes on at once. With a limit of its own it would wait."""
    clock = ManualClock()
    s3 = S3Proxy(("127.0.0.1", upstream.port), NullMeter(), clock=clock)
    s3.add_listener("engine0")
    try:
        hold = s3.hold("engine0", DATA_PUT, timeout_s=60)
        with parked(s3, "engine0", hold):
            clock.advance(60_000)
        assert call(s3.ports["engine0"], "PUT", TARGET, b"rows").status == 200
        assert hold.ended is HoldEnd.EXPIRED
    finally:
        s3.stop()


def test_a_client_that_gives_up_does_not_end_the_hold_of_the_other_maintainer(
    s3: S3Proxy, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxy, "REPEAT_WAIT_S", 0.02)
    mine, other = (s3.hold(client, DATA_PUT) for client in MAINTAINERS)
    kept = Sending(s3.ports["engine1"], "PUT", TARGET)
    assert other.wait_reached(10)
    parked(s3, "engine0", mine).close()
    together(mine.stands)
    assert mine.ended is HoldEnd.ABANDONED
    assert other.stands()
    assert kept.waiting
    other.release()
    assert kept.status() == 200
    assert stored_as_recorded(s3, upstream) == {f"PUT {TARGET}": 1}
