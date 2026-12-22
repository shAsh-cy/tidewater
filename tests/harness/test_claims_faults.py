"""Schedules in which I2, I8 and I9 once judged a run wrongly (docs/adr/0130)."""

from __future__ import annotations

import gzip
from collections.abc import Callable, Sequence

import pytest
from pyiceberg.table.update import SetPropertiesUpdate, SetSnapshotRefUpdate

from tests.harness.claim_engines import Judgement, Naming, ProvingEngine, proving
from tests.harness.conftest import WorldMaker
from tests.harness.engines import Phases
from tests.harness.test_claims import CLEAN, EXPIRE, appended, expire, fired, slow_commit
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceRequest
from tidewater.core.types import OpKind, Phase
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.engine import expiry
from tidewater.engine.config import EngineConfig
from tidewater.harness import history, ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.ops import Op
from tidewater.harness.reference import reference_engine
from tidewater.harness.world import World
from tidewater.iceberg.reachability import snapshot_reachable

Mistake = Callable[[pytest.MonkeyPatch], None]


@pytest.mark.parametrize(
    "between",
    [
        pytest.param([ops.rollback(1), ops.step(9), ops.append(50, 2)], id="rolled-back-while-it-plans"),
        pytest.param([ops.step(9), ops.rollback(1), ops.step(9), ops.append(50, 2)], id="rolled-back-at-its-commit"),
        pytest.param([ops.tag("held", back=1), ops.step(9), ops.drop_ref("held")], id="tagged-while-it-plans"),
    ],
)
def test_a_snapshot_in_use_while_the_expiry_chose_is_not_a_leak(make_world: WorldMaker, between: Sequence[Op]) -> None:
    """A snapshot is expirable when the run starts and when it ends, and is the head of main or
    held by a tag when the engine chooses or commits. Keeping it then is right."""
    world = appended(make_world((reference_engine, reference_engine)))
    world.apply(ops.start(9, OpKind.EXPIRE, options=EXPIRE))
    for op in between:
        assert world.apply(op).step["outcome"] != "skipped"
    world.apply(ops.finish(9))
    assert world.violations == []


def test_the_least_number_of_snapshots_the_table_asks_for_is_not_a_leak(make_world: WorldMaker) -> None:
    """The specification lets the table say how many snapshots an expiry keeps at least."""
    world = appended(make_world((reference_engine, reference_engine)))
    keep = SetPropertiesUpdate(updates={"history.expire.min-snapshots-to-keep": "3"})
    world.catalog.commit(world.table, (), (keep,))
    assert expire(world)["outcome"] == "nothing-to-do"
    assert world.violations == []


@pytest.mark.parametrize("retention", [{"min-snapshots-to-keep": 3}, {"max-snapshot-age-ms": 30 * DAY_MS}])
def test_what_main_itself_retains_is_not_a_leak(make_world: WorldMaker, retention: dict[str, int]) -> None:
    """The specification lets a branch say how much of its own history an expiry keeps."""
    world = appended(make_world((reference_engine, reference_engine)))
    head = world.state().metadata.current_snapshot_id
    fields = {"ref-name": "main", "type": "branch", "snapshot-id": head, **retention}
    world.catalog.commit(world.table, (), (SetSnapshotRefUpdate.model_validate(fields),))
    assert expire(world)["outcome"] == "nothing-to-do"
    assert world.violations == []


class GivesUp(ProvingEngine):
    """Plans an expiry once. When the table changed before its commit it ends with a conflict,
    removes nothing, and names the files it had planned to remove."""

    def _expire_and_name(self, request: MaintenanceRequest) -> Phases:
        store, catalog = self.handles.store, self.handles.catalog
        before = catalog.load(request.table)
        chosen = self._expirable(before, self.handles.clock.now_ms(), 1)
        rest = [s.snapshot_id for s in before.metadata.snapshots if s.snapshot_id not in chosen]
        used, still = (snapshot_reachable(before, store, ids).all_paths() for ids in (chosen, rest))
        yield Phase.PLAN
        if catalog.load(request.table).metadata_location == before.metadata_location:
            return (yield from super()._expire_and_name(request))
        group = GroupOutcome("files", OutcomeKind.CONFLICT, "the table changed", files_removed=tuple(used - still))
        return Outcome(OpKind.EXPIRE, group.kind, group.reason, planned_actions=1, groups=(group,))


def test_an_expiry_without_a_commit_is_not_judged_when_another_client_drops_a_ref(make_world: WorldMaker) -> None:
    """The metadata to judge by is what the run's own commit left. This run has none; the same
    outcome after an append of another client is not judged."""
    world = appended(make_world((GivesUp, reference_engine)))
    world.apply(ops.tag("t"))
    world.apply(ops.start(9, OpKind.EXPIRE, options=EXPIRE))
    world.apply(ops.step(9))
    world.apply(ops.drop_ref("t"))
    assert world.apply(ops.finish(9)).step["outcome"] == "conflict"
    assert world.violations == []


def test_a_file_that_left_the_table_and_came_back_was_named_rightly(make_world: WorldMaker) -> None:
    """In use when the listing ended, in no snapshot when the cleanup judged it, registered
    again under its own path before the proof. The table did not reference it all along."""
    world = appended(make_world((reference_engine, reference_engine)), 1)
    world.apply(ops.stage(1, 100, 3, days=[1]))
    staged = world._staged[1]
    world.apply(ops.commit_staged(1))
    world.apply(ops.append(200, 2))
    world.apply(ops.advance(4 * DAY_MS, force=True))
    world.apply(ops.start(9, OpKind.ORPHANS, options=CLEAN))
    world.apply(ops.step(9))
    world.apply(ops.delete([100, 101, 102]))
    keeps_files = {**EXPIRE, "allow_delete": False}
    for run, kind, options in ((5, OpKind.COMPACT, None), (6, OpKind.EXPIRE, keeps_files)):
        world.apply(ops.start(run, kind, engine=1, options=options))
        assert world.apply(ops.finish(run)).step["outcome"] == "committed"
        world.apply(ops.advance(HOUR_MS, force=True))
    world.apply(ops.step(9))
    world._staged[2] = staged
    world.apply(ops.commit_staged(2))
    assert world.apply(ops.finish(9)).step["outcome"] == "safety-abort"
    assert world.violations == []


@pytest.mark.parametrize("judgement", [Judgement.LOADED_AT_START, Judgement.OWN_MANIFESTS_ONLY])
def test_a_named_file_is_recognised_in_every_equal_spelling(make_world: WorldMaker, judgement: Judgement) -> None:
    """``file:/x`` and ``file:///x`` are one location (ADR 0071), so the claim is the same."""
    world = make_world((proving(judgement, Naming.ONE_SLASH), reference_engine))
    if judgement is Judgement.LOADED_AT_START:
        slow_commit(world, 0)
    else:
        expire(appended(world))
    assert fired(world) == ["I8"]


def test_a_ref_lost_in_the_window_of_a_run_that_then_crashed_is_not_a_loss(make_world: WorldMaker) -> None:
    """Directed search 1168 against the unpatched engine, minimized. A branch created between
    the load and the commit of an expiry is excused when the run says ``failed`` (ADR 0038). A
    process that dies right after that commit says nothing, and every file is still stored."""
    world = appended(make_world((reference_engine, reference_engine)), 4)
    world.apply(ops.arm(FaultKind.CRASH_AFTER_COMMIT))
    world.apply(ops.arm(FaultKind.CONFLICT, action=ops.branch("late", back=3)))
    step = expire(world, retain_last=2)
    assert (step["outcome"], step["deleted_objects"]) == ("crashed", 0)
    assert world.violations == []


def test_a_ref_lost_in_the_window_is_judged_when_the_run_has_spoken(make_world: WorldMaker) -> None:
    """Directed search 2042 against the unpatched engine, minimized. The same loss in an expiry
    driven phase by phase shows after the commit phase, before the run can say anything; the
    run then ends with the ``safety-abort`` that excuses it."""
    world = appended(make_world((reference_engine, reference_engine)), 4)
    world.apply(ops.arm(FaultKind.CONFLICT, action=ops.tag("late", back=3)))
    world.apply(ops.start(9, OpKind.EXPIRE, options={**EXPIRE, "retain_last": 2}))
    world.apply(ops.step(9))
    world.apply(ops.step(9))
    step = world.apply(ops.finish(9)).step
    assert (step["outcome"], step["deleted_objects"]) == ("safety-abort", 0)
    assert world.violations == []


def expiry_with_appends(world: World, log_length: int | None = None) -> World:
    """An expiry with two appends of another client before its first phase and two after its commit."""
    if log_length is not None:
        kept = {"write.metadata.previous-versions-max": str(log_length)}
        world.catalog.commit(world.table, (), (SetPropertiesUpdate(updates=kept),))
    appended(world, 4)
    world.apply(ops.start(9, OpKind.EXPIRE, options=EXPIRE))
    world.apply(ops.append(40, 2))
    world.apply(ops.append(50, 2))
    world.apply(ops.step(9))
    world.apply(ops.step(9))
    world.apply(ops.append(60, 2))
    world.apply(ops.append(70, 2))
    world.apply(ops.finish(9))
    return world


def names_shared_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(expiry, "newly_unreachable", lambda expired, _still: expired)


def keeps_every_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(EngineConfig, "snapshot_age_ms", lambda _config, now_ms: now_ms)


@pytest.mark.parametrize(("mistake", "invariant"), [(names_shared_files, "I8"), (keeps_every_snapshot, "I9")])
def test_a_run_whose_history_cannot_be_read_does_not_look_clean(
    make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch, mistake: Mistake, invariant: str
) -> None:
    """With a metadata log of one entry the versions since the start are gone. The run cannot
    be judged, and says so; with the whole log it is reported."""
    mistake(monkeypatch)
    short = expiry_with_appends(make_world((reference_engine,)), log_length=1)
    assert short.violations == []
    assert short.facts["runs:not-judged"] == 1
    assert any(invariant in told and "not judged" in told for told in short.observations)
    whole = expiry_with_appends(make_world((reference_engine,)))
    assert fired(whole) == [invariant]
    assert "runs:not-judged" not in whole.facts


def test_metadata_files_may_be_gzip(make_world: WorldMaker) -> None:
    world = appended(make_world((reference_engine,)))
    state = world.state()
    first = state.metadata.metadata_log[0].metadata_file
    plain = history.versions(world.store, state, first)
    for entry in state.metadata.metadata_log:
        data = world.store.get(entry.metadata_file)
        world.store.delete(entry.metadata_file)
        world.store.put(entry.metadata_file, gzip.compress(data))
    assert len(plain) > 3
    assert history.versions(world.store, state, first) == plain
    world.store.delete(first)
    world.store.put(first, gzip.compress(b"{}")[:-4])
    assert history.versions(world.store, state, first) == []
