"""What the engine tier knows of a run is what its proxy recorded: up to the journal and the invariants."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests.stack.fake_upstream import Sending, fake_upstream
from tests.stack.test_own_listeners import cut_off_while_the_store_works, store_proxy
from tidewater.adapters.pyiceberg_engine import PyIcebergEngine
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.types import ObjectInfo, OpKind
from tidewater.harness.engine_world import EngineWorld, run_engine_script
from tidewater.harness.invariants import ObservedRun, i4_orphan_safety, i8_honest_outcome
from tidewater.harness.journal import RequestTally, StorageJournal
from tidewater.harness.timeline import Lane
from tidewater.stack import proxy
from tidewater.stack.proxy import S3Proxy

NOW = 1_800_000_000_000
LIVE = ObjectInfo("s3://b/wh/data/a.parquet", 4, NOW - 1000)


class SyncedWorld(EngineWorld):
    """An engine world on a proxy alone, with one live file and no table behind it."""

    def __init__(self, s3: S3Proxy) -> None:
        self.clock = ManualClock(NOW)
        self._real = cast(Any, ManualClock(NOW))
        self.journal = StorageJournal()
        self._maintainers = [cast(Any, SimpleNamespace(label="engine0", tally=RequestTally()))]
        self.store = cast(Any, SimpleNamespace(list=lambda _prefix: iter(())))
        links = SimpleNamespace(
            stack=SimpleNamespace(s3_proxy=s3),
            warehouse=SimpleNamespace(bucket="b"),
            records_seen=0,
            offset_ms=0,
            born={LIVE.path: LIVE},
        )
        self._opened = cast(Any, links)

    def state(self) -> Any:
        return SimpleNamespace(metadata=SimpleNamespace(location="s3://b/wh"))


@pytest.mark.parametrize(
    "request_sent",
    [
        ("DELETE", "/b/wh/data/a.parquet", b""),
        ("POST", "/b?delete", b"<Delete><Object><Key>wh/data/a.parquet</Key></Object></Delete>"),
    ],
)
def test_a_late_delete_whose_client_was_cut_off_reaches_the_journal_and_the_invariants(
    request_sent: tuple[str, str, bytes],
) -> None:
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        world = SyncedWorld(s3)
        cut_off_while_the_store_works(upstream, s3, request_sent)
        world._sync()
    (deletion,) = world.journal.deletions
    assert (deletion.path, deletion.by, deletion.created_ms) == (LIVE.path, "engine0", LIVE.created_ms)
    assert world._maintainers[0].tally.requests.free_ops == 1
    young = i4_orphan_safety(1, world.journal.deletions, orphan_run=True, grace_ms=5000, in_flight={})
    assert [violation.invariant for violation in young] == ["I4"]
    observed = ObservedRun(OpKind.ORPHANS, foreign_deletes=frozenset({deletion.path}))
    denied = i8_honest_outcome(1, Outcome(OpKind.ORPHANS, OutcomeKind.NOTHING_TO_DO), observed)
    assert [violation.invariant for violation in denied] == ["I8"]


def test_a_store_that_does_not_settle_is_an_environment_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proxy, "SETTLE_LIMIT_S", 0.05)
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        upstream.may_answer.clear()
        slow = Sending(s3.ports["engine0"], "DELETE", "/b/wh/data/a.parquet")
        assert upstream.arrived.acquire(timeout=10)
        with pytest.raises(EnvironmentProblemError, match="left a request unanswered"):
            SyncedWorld(s3)._sync()
        upstream.may_answer.set()
        assert slow.status() == 200


def test_a_listener_that_cannot_be_closed_does_not_keep_the_others_or_a_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[str] = []

    def close_client(client: str) -> None:
        closed.append(client)
        if client == "engine1":
            raise EnvironmentProblemError("engine1 is stuck")

    monkeypatch.setattr(PyIcebergEngine, "close", lambda _engine: closed.append("driver"))
    world = object.__new__(EngineWorld)
    world._stack = cast(Any, SimpleNamespace(close_client=close_client))
    world._opened = cast(Any, SimpleNamespace(launched={}, clients=["engine0", "engine1"]))
    world._maintainers = [cast(Any, SimpleNamespace(engine=object.__new__(PyIcebergEngine)))]
    with pytest.raises(EnvironmentProblemError, match="engine1 is stuck"):
        world._end_engines()
    assert closed == ["engine1", "engine0", "driver"]


def test_a_run_that_cannot_be_judged_is_reported_with_its_last_steps(tmp_path: Path) -> None:
    world = object.__new__(EngineWorld)
    world.steps = [
        {"lane": Lane.MAINTAINER, "op": f"op{index}", "outcome": "ok", "reason": "r" * 500} for index in range(5)
    ]
    world.steps.append({"lane": Lane.WRITER, "op": "append", "outcome": "committed", "reason": ""})
    ended: list[bool] = []
    monkeypatched = cast(Any, world)
    monkeypatched.close = lambda: ended.append(True)

    def script(_world: object) -> None:
        raise EnvironmentProblemError("engine0 did not stay parked")

    with pytest.raises(EnvironmentProblemError) as raised:
        run_engine_script(world, script)
    told = str(raised.value)
    # What an engine printed may tell of a pending finding, so no reason of a step is quoted (ADR 0125).
    assert told == "engine0 did not stay parked. Last maintenance steps: op2 ok; op3 ok; op4 ok"
    assert ended == [True]
