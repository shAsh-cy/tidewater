"""A held run of the engine tier: parked on its own listener, by its own process, until its release."""

from __future__ import annotations

import ast
import inspect
import signal
import socket
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from types import ModuleType

import pytest

from tests.stack.fake_upstream import Upstream, call, fake_upstream
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.types import OpKind, Phase
from tidewater.harness import engine_check, engine_world
from tidewater.harness.engine_world import HELD_STEPS, GatedRun, first_write
from tidewater.meter.null import NullMeter
from tidewater.stack import catalog_proxy, forward, proxy, stack
from tidewater.stack.forward import ProxiedRequest
from tidewater.stack.proxy import Hold, HoldEnd, S3Proxy

DONE = Outcome(op=OpKind.COMPACT, kind=OutcomeKind.COMMITTED, reason="done")
UPLOAD = "/bucket/wh/t/data/a.parquet"
SENDER = """
import http.client, sys
connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]))
connection.request("PUT", sys.argv[2], body=b"rows")
connection.getresponse().read()
"""
"""An engine process that uploads one file and waits for the answer."""


@pytest.fixture
def upstream() -> Iterator[Upstream]:
    with fake_upstream() as up:
        yield up


@pytest.fixture
def s3(upstream: Upstream) -> Iterator[S3Proxy]:
    running = S3Proxy(("127.0.0.1", upstream.port), NullMeter())
    running.add_listener("engine0")
    running.add_listener("engine1")
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture(autouse=True)
def _short_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run that never parks fails its test in seconds."""
    monkeypatch.setattr(engine_world, "PARK_WAIT_S", 10.0)


@pytest.fixture
def _client_repeats_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proxy, "REPEAT_WAIT_S", 0.2)


def held(s3: S3Proxy, client: str, timeout_s: float = 30.0) -> Hold:
    return s3.hold(client, first_write(OpKind.COMPACT), timeout_s=timeout_s)


def launch(execute: Callable[[], Outcome], hold: Hold) -> GatedRun:
    run = GatedRun(execute, hold, Phase.WRITE, frozenset({7}))
    run.wait_parked()
    return run


def step_to_the_end(run: GatedRun) -> None:
    while run.step() is not None:
        pass


def uploading(s3: S3Proxy, client: str, target: str = UPLOAD) -> Callable[[], Outcome]:
    def execute() -> Outcome:
        call(s3.ports[client], "PUT", target, b"rows")
        return DONE

    return execute


def test_a_run_stays_parked_until_the_steps_run_out(s3: S3Proxy, upstream: Upstream) -> None:
    hold = held(s3, "engine0")
    run = launch(uploading(s3, "engine0"), hold)
    assert run.running
    assert run.snapshots_before == frozenset({7})
    with pytest.raises(EnvironmentProblemError):
        run.outcome()
    assert [run.step() for _ in range(HELD_STEPS)] == [Phase.WRITE] * HELD_STEPS
    assert run.running
    assert upstream.targets() == []
    assert run.step() is None
    assert not run.left_its_gate
    assert run.outcome() is DONE
    assert upstream.targets() == [f"PUT {UPLOAD}"]


def test_two_runs_that_send_the_same_request_are_released_one_by_one(s3: S3Proxy) -> None:
    first, second = (launch(uploading(s3, client), held(s3, client)) for client in ("engine0", "engine1"))
    for _ in range(HELD_STEPS + 1):
        second.step()
    assert second.outcome() is DONE
    assert first.running
    assert s3.settle()
    assert [record.client for record in s3.records()] == ["engine1"]
    for _ in range(HELD_STEPS + 1):
        first.step()
    assert first.outcome() is DONE


def test_a_launch_does_not_wait_for_a_parked_engine_that_goes_on_sending(s3: S3Proxy) -> None:
    """The other uploads of an engine may arrive whenever they like: they are on its own
    listener. A launch that waited for them to stop would not return while they go on."""
    stop = threading.Event()

    def busy() -> None:
        index = 0
        while not stop.is_set():
            index += 1
            call(s3.ports["engine0"], "PUT", f"/bucket/wh/t/data/other-{index}.parquet", b"rows")

    hold = held(s3, "engine0")
    launched: list[GatedRun] = []
    first = launch(uploading(s3, "engine0"), hold)
    others = threading.Thread(target=busy, daemon=True)
    others.start()
    try:
        launching = threading.Thread(
            target=lambda: launched.append(launch(uploading(s3, "engine1"), held(s3, "engine1"))), daemon=True
        )
        launching.start()
        launching.join(20)
        assert not launching.is_alive()
        assert others.is_alive()
        assert first.running
        assert launched[0].running
        assert not launched[0].left_its_gate
    finally:
        stop.set()
        others.join(10)
    first.give_up()
    launched[0].give_up()


def test_a_run_whose_process_is_killed_while_held_leaves_nothing_behind(s3: S3Proxy, upstream: Upstream) -> None:
    children: list[subprocess.Popen[bytes]] = []

    def execute() -> Outcome:
        child = subprocess.Popen(
            [sys.executable, "-I", "-c", SENDER, str(s3.ports["engine0"]), UPLOAD], stderr=subprocess.DEVNULL
        )
        children.append(child)
        assert child.wait(30) == -signal.SIGKILL
        return DONE

    run = launch(execute, held(s3, "engine0"))
    assert run.running
    children[0].kill()
    assert run.join(10)
    assert run.left_its_gate
    with pytest.raises(EnvironmentProblemError, match="did not stay parked"):
        run.step()
    s3.hang_up("engine0")
    assert s3.settle()
    assert s3.records() == ()
    assert upstream.targets() == []

    following = launch(uploading(s3, "engine0", "/bucket/wh/t/data/next.parquet"), held(s3, "engine0"))
    assert following.running
    for _ in range(HELD_STEPS + 1):
        following.step()
    assert not following.left_its_gate
    assert upstream.targets() == ["PUT /bucket/wh/t/data/next.parquet"]


def test_a_run_whose_hold_ran_out_was_not_held(s3: S3Proxy) -> None:
    run = launch(uploading(s3, "engine0"), held(s3, "engine0", timeout_s=0.1))
    assert run.join(10)
    with pytest.raises(EnvironmentProblemError, match="did not stay parked"):
        run.step()


@pytest.mark.usefixtures("_client_repeats_at_once")
def test_a_run_that_gave_up_its_parked_request_and_went_on_was_not_held(s3: S3Proxy, upstream: Upstream) -> None:
    """Seen in the engine tier: after three tries a client drops a parked delete, sends its other
    deletes and ends seconds later. A release in between comes too late to have held the run."""
    hold = held(s3, "engine0")
    went_on, may_end = threading.Event(), threading.Event()

    def execute() -> Outcome:
        with socket.create_connection(("127.0.0.1", s3.ports["engine0"]), timeout=10) as given_up:
            given_up.sendall(f"PUT {UPLOAD} HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n".encode())
            assert hold.wait_reached(10)
        call(s3.ports["engine0"], "PUT", "/bucket/wh/t/data/other.parquet", b"rows")
        went_on.set()
        assert may_end.wait(20)  # still at work when the release comes
        return DONE

    run = launch(execute, hold)
    assert went_on.wait(10)
    assert upstream.targets() == ["PUT /bucket/wh/t/data/other.parquet"]
    told = "engine0 did not stay parked until its release: its client gave the parked request up .*; it still ran"
    with pytest.raises(EnvironmentProblemError, match=told):
        step_to_the_end(run)
    assert hold.ended is HoldEnd.ABANDONED
    may_end.set()
    assert run.join(10)
    assert upstream.targets() == ["PUT /bucket/wh/t/data/other.parquet"]


def test_a_run_whose_client_repeats_its_parked_request_stays_held(
    s3: S3Proxy, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a client does that hears nothing. Only the last try is still waiting: it alone is forwarded."""

    def execute() -> Outcome:
        for _ in range(3):
            with socket.create_connection(("127.0.0.1", s3.ports["engine0"]), timeout=10) as given_up:
                given_up.sendall(f"PUT {UPLOAD} HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n".encode())
                # One that comes after the release would be a request like any other.
                assert parked.acquire(timeout=10)
        tried.set()
        call(s3.ports["engine0"], "PUT", UPLOAD, b"rows")
        return DONE

    def takes(request: ProxiedRequest) -> bool:
        taken = hold_takes(request)
        parked.release()
        return taken

    tried, parked = threading.Event(), threading.Semaphore(0)
    run_hold = held(s3, "engine0")
    hold_takes = run_hold.takes
    monkeypatch.setattr(run_hold, "takes", takes)
    run = launch(execute, run_hold)
    assert tried.wait(10)
    step_to_the_end(run)
    assert run.outcome() is DONE
    assert upstream.targets() == [f"PUT {UPLOAD}"]


def test_a_run_that_ended_while_parked_is_reported_with_its_outcome(s3: S3Proxy) -> None:
    def execute() -> Outcome:
        with socket.create_connection(("127.0.0.1", s3.ports["engine1"]), timeout=10) as given_up:
            given_up.sendall(f"PUT {UPLOAD} HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n".encode())
            assert hold.wait_reached(10)
        return DONE

    hold = held(s3, "engine1")
    run = launch(execute, hold)
    assert run.join(10)
    with pytest.raises(
        EnvironmentProblemError, match=r"engine1 did not .* its process ended; it ended as committed\. "
    ) as told:
        run.step()
    assert DONE.reason not in str(told.value), "what an engine printed may tell of a pending finding"


def test_a_proxy_that_dies_ends_the_held_run_without_forwarding(s3: S3Proxy, upstream: Upstream) -> None:
    def execute() -> Outcome:
        with pytest.raises(OSError):
            call(s3.ports["engine0"], "PUT", UPLOAD, b"rows")
        return DONE

    run = launch(execute, held(s3, "engine0"))
    s3.stop()
    assert run.join(10)
    assert run.left_its_gate
    assert upstream.targets() == []


def test_a_hold_that_was_never_reached_ends_with_its_run(s3: S3Proxy) -> None:
    """Seen in the engine tier: a run ended without a write, and its hold later parked
    a request of another run."""
    run = launch(lambda: DONE, held(s3, "engine0"))
    assert not run.running
    assert run.step() is None
    assert not run.left_its_gate
    assert run.outcome() is DONE
    assert call(s3.ports["engine0"], "PUT", UPLOAD, b"rows").status == 200


def test_an_engine_error_is_raised_from_step(s3: S3Proxy) -> None:
    def execute() -> Outcome:
        raise UsageError("bad option")

    with pytest.raises(UsageError, match="bad option"):
        launch(execute, held(s3, "engine0")).step()


@pytest.mark.parametrize("module", [engine_world, engine_check, stack, proxy, catalog_proxy, forward])
def test_no_timed_wait_in_the_code(module: ModuleType) -> None:
    """What keeps two maintainers apart is the listener, never a pause (docs/adr/0129).

    A wait here is for an event and ends with it; its timeout is only a limit. A call that
    sleeps, or that counts requests until they stop, is how the removed quiet wait worked.
    """
    called = {
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(ast.parse(inspect.getsource(module)))
        if isinstance(node, ast.Call)
    }
    assert not {name for name in called if "sleep" in name or "quiet" in name}
    if module in (engine_world, proxy, catalog_proxy):
        assert not hasattr(module, "time")


WAITS = {
    engine_world: {
        "self._hold.wait_reached(PARK_WAIT_S)": "the run parks or ends",
        "self._ended.wait(RUN_TIMEOUT_S)": "the engine returns",
        "self._thread.join(limit_s)": "the engine returns",
        "run.join(RUN_TIMEOUT_S)": "the engine returns",
        "gated.wait_parked()": "the run parks or ends",
    },
    engine_check: {},
    stack: {
        "wait_until(self._clock, self.config.startup_timeout_s, lambda: healthy() or not service.running())": (
            "a service answers"
        )
    },
    proxy: {
        "select.poll()": "nothing: it makes the object",
        "self._changed.wait_for(lambda: self._request is not None or self._ended is not None, timeout)": (
            "the hold is reached or ends"
        ),
        "self._changed.wait_for(lambda: self._parked or self._ended is not None, REPEAT_WAIT_S)": (
            "the client that left repeats its request"
        ),
        "self._changed.wait_for(self._decided)": "the client that left repeats its request or the hold ends",
        "poller.poll(timeout_ms)": "the hold ends or the client leaves",
        "self._server.settle(timeout)": "the answered requests are on record",
        "self.settle(SETTLE_LIMIT_S)": "the requests in flight are on record",
        "stop.wait()": "the command is stopped",
    },
    catalog_proxy: {
        "self._changed.wait_for(lambda: self._fired >= times, timeout)": "the fault has fired",
        "self._server.settle(timeout)": "the answered requests are on record",
    },
    forward: {
        "self._changed.wait_for(lambda: not waited_for & self._requests, timeout)": "the requests in flight are done",
        "self._in_flight.wait_settled(timeout)": "the requests in flight are done",
        "self._thread.join()": "the listener has stopped",
        "thread.join(max(0.0, deadline - time.monotonic()))": "a connection that was cut has ended",
        "select.select([sock], [], [], 0)": "nothing: it asks once, with a limit of 0",
    },
}
"""Every call that can wait in the modules of a held run, and the event that ends it."""


@pytest.mark.parametrize("module", list(WAITS))
def test_every_wait_in_the_code_is_for_a_known_event(module: ModuleType) -> None:
    """A pause can be written without a sleep: a wait for an event nobody sets, a join of a
    thread that goes on. A new wait has to say here what ends it."""
    waiting = set()
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        if not isinstance(node, ast.Call):
            continue
        name = ast.unparse(node.func)
        last = name.rpartition(".")[2]
        joins_text = isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Constant)
        if (
            (last in ("join", "settle", "select", "poll") and not joins_text)
            or last.startswith("wait")
            or "sleep" in last
        ):
            waiting.add(ast.unparse(node))
    assert waiting == set(WAITS[module])
