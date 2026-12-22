"""A held run of the engine tier: parked on its own listener, by its own process, until its release."""

from __future__ import annotations

import ast
import inspect
import signal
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
from tidewater.stack.proxy import Hold, S3Proxy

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


def held(s3: S3Proxy, client: str, timeout_s: float = 30.0) -> Hold:
    return s3.hold(client, first_write(OpKind.COMPACT), timeout_s=timeout_s)


def launch(execute: Callable[[], Outcome], hold: Hold) -> GatedRun:
    run = GatedRun(execute, hold, Phase.WRITE, frozenset({7}))
    run.wait_parked()
    return run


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
        "proxy.settle()": "the answered requests are on record",
    },
    engine_check: {},
    stack: {
        "wait_until(self._clock, self.config.startup_timeout_s, lambda: healthy() or not service.running())": (
            "a service answers"
        )
    },
    proxy: {
        "self._changed.wait_for(lambda: self._ended is not None, self.timeout_s)": "the hold ends",
        "self._changed.wait_for(lambda: self._request is not None or self._ended is not None, timeout)": (
            "the hold is reached or ends"
        ),
        "self._server.settle(timeout)": "the answered requests are on record",
        "stop.wait()": "the command is stopped",
    },
    catalog_proxy: {
        "self._changed.wait_for(lambda: self._fired >= times, timeout)": "the fault has fired",
        "self._server.settle(timeout)": "the answered requests are on record",
    },
    forward: {
        "self._changed.wait_for(lambda: self._count == 0, timeout)": "no request is in flight",
        "self._in_flight.wait_idle(timeout)": "no request is in flight",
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
        if (last in ("join", "settle", "select") and not joins_text) or last.startswith("wait") or "sleep" in last:
            waiting.add(ast.unparse(node))
    assert waiting == set(WAITS[module])
