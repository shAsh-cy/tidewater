"""Faults, ref and history operations, neighbours and misleading paths (review M1, M2, M7, H6, L1).

The engine in most of these tests is the plain rewrite engine of ``tests/harness/engines.py``.
It commits an expiry with nothing but the table UUID as requirement, knows no other table and
compares paths as strings, so it does not survive the conditions built here. That is the
point: each test shows a condition the harness can now produce and the check that sees it.
"""

from __future__ import annotations

from typing import Any, cast

import pyarrow as pa
import pytest

from tests.harness.conftest import Runner, WorldMaker
from tests.harness.engines import (
    PHANTOM_SNAPSHOT,
    FullRewriteEngine,
    correct_engine,
    flawed,
    most_favourable_kind,
)
from tidewater.core.errors import AmbiguousCommitError, CommitConflictError, TransientStoreError, UsageError
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest, MaintenanceRun, TableState
from tidewater.core.types import ObjectInfo, OpKind
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.harness import ops, worldops
from tidewater.harness.faults import ArmedFault, FaultInjector, FaultKind
from tidewater.harness.invariants import ObservedRun, find_leaks, i8_honest_outcome
from tidewater.harness.journal import Deletion
from tidewater.harness.reference import reference_engine
from tidewater.harness.run import invariants_of
from tidewater.harness.scenarios import SCENARIOS, missing_facts
from tidewater.harness.world import TABLE, EngineHandles, World

EXPIRE = {"older_than_age_ms": 0, "retain_last": 1, "allow_delete": True}
CLEAN = {"max_delete_fraction": 1.0, "allow_delete": True, "grace_ms": 3 * DAY_MS}
BASE = (
    ops.append(1, 8, days=[0], files=2),
    ops.append(9, 8, days=[0], files=2),
    ops.delete([2, 3]),
    ops.append(17, 6, days=[0, 1], files=2),
)


def maintain(run: int, kind: OpKind, **options: Any) -> list[ops.Op]:
    return [ops.start(run, kind, options=options or None), ops.finish(run)]


def apply_all(world: World, script: list[ops.Op]) -> list[str]:
    """Apply every operation; return the invariants violated, in order of first appearance."""
    for op in script:
        world.apply(op)
    return invariants_of(world.violations)


class Commits:
    """Stands in for the catalog: counts applied commits, or refuses them."""

    def __init__(self) -> None:
        self.applied = 0
        self.refuse = False

    def __call__(self) -> TableState:
        if self.refuse:
            raise CommitConflictError("the table moved on")
        self.applied += 1
        return cast(TableState, None)


class TestCommitFaults:
    def test_a_lost_commit_is_never_applied(self) -> None:
        injector, commits = FaultInjector(), Commits()
        injector.arm(ArmedFault(FaultKind.AMBIGUOUS_LOST))
        with pytest.raises(AmbiguousCommitError):
            injector.commit(commits)
        injector.before_load()
        injector.before_load()
        injector.run_ended()
        assert commits.applied == 0
        injector.commit(commits)
        assert commits.applied == 1

    def test_a_late_commit_lands_before_the_load_after_next(self) -> None:
        injector, commits = FaultInjector(), Commits()
        injector.arm(ArmedFault(FaultKind.AMBIGUOUS_LATE))
        with pytest.raises(AmbiguousCommitError):
            injector.commit(commits)
        assert commits.applied == 0
        injector.before_load()
        assert commits.applied == 0
        injector.before_load()
        assert commits.applied == 1
        injector.run_ended()
        assert commits.applied == 1

    def test_a_late_commit_still_held_lands_when_the_run_ends(self) -> None:
        injector, commits = FaultInjector(), Commits()
        injector.arm(ArmedFault(FaultKind.AMBIGUOUS_LATE, late_loads=5))
        with pytest.raises(AmbiguousCommitError):
            injector.commit(commits)
        injector.before_load()
        injector.run_ended()
        assert commits.applied == 1

    def test_a_late_commit_the_catalog_rejects_is_gone_for_good(self) -> None:
        injector, commits = FaultInjector(), Commits()
        injector.arm(ArmedFault(FaultKind.AMBIGUOUS_LATE, late_loads=0))
        with pytest.raises(AmbiguousCommitError):
            injector.commit(commits)
        commits.refuse = True
        injector.before_load()
        commits.refuse = False
        injector.before_load()
        assert commits.applied == 0

    def test_faults_follow_each_other_over_successive_attempts(self) -> None:
        interloped: list[int] = []
        injector, commits = FaultInjector(interloper=lambda: interloped.append(1)), Commits()
        injector.arm(ArmedFault(FaultKind.AMBIGUOUS_COMMIT, then=(FaultKind.COMMIT_ERROR, FaultKind.CONFLICT)))
        with pytest.raises(AmbiguousCommitError):
            injector.commit(commits)
        assert commits.applied == 1
        with pytest.raises(TransientStoreError):
            injector.commit(commits)
        assert commits.applied == 1
        injector.commit(commits)
        assert (commits.applied, interloped) == (2, [1])
        injector.commit(commits)
        assert injector.fired == [FaultKind.AMBIGUOUS_COMMIT, FaultKind.COMMIT_ERROR, FaultKind.CONFLICT]

    def test_the_rest_of_a_sequence_does_not_reach_the_next_run(self) -> None:
        injector, commits = FaultInjector(), Commits()
        injector.arm(ArmedFault(FaultKind.AMBIGUOUS_LOST, then=(FaultKind.COMMIT_ERROR,)))
        with pytest.raises(AmbiguousCommitError):
            injector.commit(commits)
        injector.run_ended()
        injector.commit(commits)
        assert commits.applied == 1

    def test_only_commit_faults_can_be_ordered(self) -> None:
        with pytest.raises(UsageError):
            FaultInjector().arm(ArmedFault(FaultKind.AMBIGUOUS_COMMIT, then=(FaultKind.STORE_TRANSIENT,)))
        with pytest.raises(UsageError):
            FaultInjector().arm(ArmedFault(FaultKind.CRASH_AFTER_DATA, then=(FaultKind.CONFLICT,)))
        with pytest.raises(UsageError):
            ops.arm(FaultKind.CONFLICT, action=ops.read())

    def test_commit_faults_reach_expiry_and_show_in_the_facts(self, make_world: WorldMaker) -> None:
        world = make_world()
        script = [*BASE, ops.advance(5 * DAY_MS), ops.arm(FaultKind.AMBIGUOUS_COMMIT), *maintain(1, OpKind.EXPIRE)]
        assert apply_all(world, script) == []
        assert world.steps[-1]["op"] == "expire"
        assert world.facts["fault:ambiguous-commit"] == 1


class TestRefs:
    def test_refs_are_set_moved_and_dropped(self, make_world: WorldMaker) -> None:
        world = make_world()
        pins = [ops.tag("keep", back=1, max_age_ms=DAY_MS), ops.branch("side")]
        script = [*BASE, *pins, ops.move_ref("keep", back=3)]
        assert apply_all(world, script) == []
        refs = world.state().metadata.refs
        assert refs["keep"].max_ref_age_ms == DAY_MS
        assert refs["keep"].snapshot_id == world.refs["keep"].snapshot_id != refs["side"].snapshot_id
        assert world.apply(ops.drop_ref("side")).skipped is False
        assert "side" not in world.state().metadata.refs
        assert "side" not in world.refs
        for refused in (ops.drop_ref("side"), ops.drop_ref("main"), ops.move_ref("main"), ops.move_ref("nope")):
            assert world.apply(refused).skipped
        assert world.violations == []

    def test_a_tag_made_between_load_and_commit_of_an_expiry_must_survive(self, run: Runner) -> None:
        arm = ops.arm(FaultKind.CONFLICT, action=ops.tag("late", back=2))
        script = [*BASE, ops.advance(5 * DAY_MS), arm, *maintain(1, OpKind.EXPIRE, **EXPIRE)]
        result = run(script, [correct_engine])
        assert result.steps[-1]["op"] == "expire"
        assert "another client did tag" in result.steps[-1]["reason"]
        assert any(v.invariant == "I2" and "ref 'late'" in v.summary for v in result.violations)
        assert {v.step for v in result.violations} == {len(script) - 1}

    def test_a_run_that_reports_the_surprise_and_deletes_nothing_is_not_blamed(self, run: Runner) -> None:
        """The reference engine cannot name a ref that did not exist when it loaded the table.
        It notices after the commit, reports a safety abort and deletes no file (ADR 0073)."""
        arm = ops.arm(FaultKind.CONFLICT, action=ops.tag("late", back=2))
        script = [*BASE, ops.advance(5 * DAY_MS), arm, *maintain(1, OpKind.EXPIRE, **EXPIRE), ops.read()]
        result = run(script, [reference_engine])
        assert result.violations == ()
        assert result.steps[-2]["outcome"] == "safety-abort"
        assert result.facts["refs:lost-in-the-window"] == 1
        (told,) = result.observations
        assert "ref 'late'" in told
        assert "deleted no file of the snapshot" in told

    def test_the_excuse_needs_a_run_that_said_so_or_died_and_deleted_nothing_of_it(
        self, make_world: WorldMaker
    ) -> None:
        world = make_world()
        assert apply_all(world, [*BASE]) == []
        state = world.state()
        head = state.metadata.current_snapshot_id
        assert head is not None
        paths = worldops._paths_of(world, state, head)
        assert len(paths) > 3

        def judged(outcome: str, *deleted: str) -> list[str]:
            world.refs["late"] = worldops.TrackedRef(head, 9, None, paths)
            mine = [Deletion(path, "engine0", 0, 0, 1) for path in deleted]
            return [v.invariant for v in worldops.judge_unseen_losses(world, ["late"], mine, outcome)]

        assert [judged(outcome) for outcome in ("safety-abort", "failed", "crashed")] == [[], [], []]
        assert [judged(outcome) for outcome in ("committed", "nothing-to-do", "conflict")] == [["I2"]] * 3
        one = sorted(paths)[0]
        assert [judged(outcome, one) for outcome in ("safety-abort", "failed", "crashed")] == [["I2"]] * 3
        assert worldops._paths_of(world, state, 12345) == frozenset()

    def test_a_ref_that_outlived_its_maximum_age_may_go(self, make_world: WorldMaker) -> None:
        world = make_world()
        world.refs["old"] = worldops.TrackedRef(123, 0, max_age_ms=DAY_MS)
        world.ref_times[123] = world.clock.now_ms() - 2 * DAY_MS
        world.refs["young"] = worldops.TrackedRef(456, 0, max_age_ms=DAY_MS)
        world.ref_times[456] = world.clock.now_ms() - HOUR_MS
        found = worldops.check_refs(world, world.state(), 7)
        assert [(v.invariant, "'young'" in v.summary) for v in found] == [("I2", True)]
        assert world.refs == {}

    def test_rollback_resets_the_model(self, make_world: WorldMaker) -> None:
        world = make_world()
        assert apply_all(world, [*BASE, ops.rollback(2), ops.read()]) == []
        assert sorted(world.model.live_keys()) == list(range(1, 17))
        script = [ops.append(40, 2), ops.delete([2]), *maintain(1, OpKind.COMPACT), ops.read()]
        assert apply_all(world, script) == []
        assert world.apply(ops.rollback(50)).skipped is False
        assert world.apply(ops.read()).violations == ()

    def test_rows_a_rollback_took_away_are_resurrections_when_they_return(self, run: Runner) -> None:
        arm = ops.arm(FaultKind.CONFLICT, action=ops.rollback(1))
        script = [*BASE, ops.advance(5 * DAY_MS), arm, *maintain(1, OpKind.EXPIRE, **EXPIRE)]
        result = run(script, [correct_engine])
        assert "I1" in invariants_of(result.violations)
        assert {v.step for v in result.violations} == {len(script) - 1}


class EagerExpiry(FullRewriteEngine):
    """Expires as if the requested age were zero."""

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        options = {**request.options, "older_than_age_ms": 0}
        return super().start(MaintenanceRequest(request.table, request.op, request.partitions, options))


def eager(handles: EngineHandles) -> MaintenanceEngine:
    return EagerExpiry(handles, name="eager-expiry")


class TestExpiryAge:
    SCRIPT = (
        *BASE,
        ops.advance(5 * DAY_MS),
        ops.append(40, 4, days=[1]),
        ops.advance(HOUR_MS),
        ops.append(50, 4, days=[1]),
        *maintain(1, OpKind.EXPIRE, older_than_age_ms=2 * DAY_MS, retain_last=1, allow_delete=True),
    )

    def test_snapshots_younger_than_the_requested_age_must_stay(self, run: Runner) -> None:
        result = run(list(self.SCRIPT), [eager])
        assert any(v.invariant == "I2" and "that were younger" in v.summary for v in result.violations)

    def test_an_expiry_that_honours_the_age_is_clean(self, run: Runner) -> None:
        result = run(list(self.SCRIPT), [correct_engine])
        assert result.violations == ()
        assert result.facts["expire:removed-snapshot"] == 1

    def test_a_snapshot_committed_during_the_run_is_judged_when_it_is_removed(self, make_world: WorldMaker) -> None:
        """The engine reads the clock when it plans, after the start of a stepped run. A
        snapshot written after the start and hours old at the removal is not too young
        (seeds 6 and 7 of the smoke with faults reported it as I2)."""
        world = make_world([reference_engine])
        waiting = [ops.advance(HOUR_MS), ops.append(40, 4, days=[1]), ops.append(50, 4, days=[1])]
        script = [*BASE, ops.start(1, OpKind.EXPIRE, options=EXPIRE), *waiting, ops.advance(6 * HOUR_MS)]
        assert apply_all(world, [*script, ops.finish(1), ops.read()]) == []
        assert world.facts["expire:removed-snapshot"] == 1
        assert len(world.state().metadata.snapshots) == 1

    def test_a_stepped_expiry_that_ignores_the_age_is_still_caught(self, run: Runner) -> None:
        options = {"older_than_age_ms": 2 * DAY_MS, "retain_last": 1, "allow_delete": True}
        waiting = [ops.advance(HOUR_MS), ops.append(40, 4, days=[1]), ops.append(50, 4, days=[1])]
        script = [*BASE, ops.start(1, OpKind.EXPIRE, options=options), *waiting, ops.advance(6 * HOUR_MS)]
        result = run([*script, ops.finish(1)], [eager])
        assert any(v.invariant == "I2" and "that were younger" in v.summary for v in result.violations)


class TestWork:
    def test_a_planted_file_is_kept_while_young_and_removed_when_old(self, make_world: WorldMaker) -> None:
        world = make_world()
        script = [*BASE, ops.plant("a"), ops.advance(HOUR_MS), *maintain(1, OpKind.ORPHANS, **CLEAN)]
        assert apply_all(world, script) == []
        assert world.facts == {"orphans:kept-planted": 1}
        assert apply_all(world, [ops.advance(4 * DAY_MS), *maintain(2, OpKind.ORPHANS, **CLEAN)]) == []
        assert world.facts["orphans:removed-planted"] == 1
        assert world.apply(ops.plant("a")).skipped

    def test_removing_data_files_leaves_their_deletes_dangling(self, make_world: WorldMaker) -> None:
        world = make_world()
        assert apply_all(world, [*BASE, ops.drop_files(0), ops.read()]) == []
        head = world.state().metadata.snapshot_by_name("main")
        assert head is not None
        files = world.manifests.snapshot(head)
        partitions = {entry.partition_path for entry in files.data_files}
        assert files.delete_files
        assert all(entry.partition_path not in partitions for entry in files.delete_files)
        assert 1 not in world.model.live_keys()
        assert apply_all(world, maintain(1, OpKind.DANGLING)) == []
        assert world.facts["dangling:committed"] == 1


class TestNeighbours:
    def test_an_expiry_must_not_delete_what_a_clone_still_names(self, run: Runner) -> None:
        rewrite = [*maintain(1, OpKind.COMPACT), ops.advance(HOUR_MS)]
        script = [*BASE, ops.neighbour("clone"), *rewrite, *maintain(2, OpKind.EXPIRE, **EXPIRE)]
        result = run(script, [correct_engine])
        assert result.steps[-1]["op"] == "expire"
        assert any(v.invariant == "I3" and "db.neighbour_clone" in v.summary for v in result.violations)

    def test_orphan_cleanup_must_not_delete_a_nested_tables_files(self, run: Runner) -> None:
        script = [*BASE, ops.neighbour("nested"), ops.advance(5 * DAY_MS), *maintain(1, OpKind.ORPHANS, **CLEAN)]
        result = run(script, [correct_engine])
        assert any(v.invariant == "I3" and "db.neighbour_nested" in v.summary for v in result.violations)

    def test_neighbours_are_made_once_per_relation(self, make_world: WorldMaker) -> None:
        world = make_world()
        script = [*BASE, ops.neighbour("containing"), ops.neighbour("nested"), ops.read()]
        assert apply_all(world, script) == []
        assert world.apply(ops.neighbour("nested")).skipped
        own = world.state().metadata.location.rstrip("/")
        locations = {item.relation: item.location for item in world.neighbours}
        assert locations["nested"].startswith(own + "/")
        assert own.startswith(locations["containing"] + "/")


class TestNeighboursComeAndGo:
    def test_neighbours_are_dropped_from_the_catalog_and_deletes_resume(self, make_world: WorldMaker) -> None:
        world = make_world([reference_engine])
        assert world.apply(ops.neighbour(worldops.RELATION_NONE)).skipped
        script = [*BASE, ops.neighbour("clone"), ops.advance(5 * DAY_MS), *maintain(1, OpKind.EXPIRE, **EXPIRE)]
        assert apply_all(world, script) == []
        assert world.steps[-1]["outcome"] == "safety-abort"
        assert "overlaps the location" in world.steps[-1]["reason"] or "proof rejected" in world.steps[-1]["reason"]
        assert apply_all(world, [ops.neighbour(worldops.RELATION_NONE)]) == []
        assert world.neighbours == []
        assert "db.neighbour_clone" in world.steps[-1]["reason"]
        again = [ops.append(40, 4, days=[0]), ops.advance(5 * DAY_MS), *maintain(2, OpKind.EXPIRE, **EXPIRE)]
        assert apply_all(world, [*again, ops.read()]) == []
        assert world.steps[-2]["outcome"] == "committed"

    def test_a_clone_made_after_a_crafted_snapshot_is_not_a_missing_file(self, make_world: WorldMaker) -> None:
        """The clone shares the crafted snapshot; its misleading path names nothing that must
        exist (found as an I3 report on a mutant that changes expiry only, seed 8)."""
        world = make_world([reference_engine])
        assert apply_all(world, [*BASE, ops.hostile("trailing-slash"), ops.neighbour("clone"), ops.read()]) == []
        assert [item.relation for item in world.neighbours] == ["clone"]


class TestMisleadingPaths:
    @pytest.mark.parametrize("variant", ["trailing-slash", "dot-dot", "scheme"])
    def test_an_unreferenced_snapshot_names_a_live_file_under_another_spelling(
        self, make_world: WorldMaker, variant: str
    ) -> None:
        """The store of this project refuses such spellings, so nothing can be deleted through
        them here; the mutant that makes the store and the guard accept them shows the check."""
        world = make_world([reference_engine])
        assert apply_all(world, [*BASE, ops.hostile(variant)]) == []
        assert world.steps[-1]["outcome"] == "committed"
        state = world.state()
        held = {ref.snapshot_id for ref in state.metadata.refs.values()}
        loose = [s for s in state.metadata.snapshots if s.snapshot_id not in held and s.parent_snapshot_id is None]
        crafted = world.manifests.snapshot(loose[-1])
        head = state.metadata.snapshot_by_name("main")
        assert head is not None
        live = {entry.path for entry in world.manifests.snapshot(head).data_files}
        (named,) = [entry.path for entry in crafted.data_files]
        assert named not in live
        assert worldops.canonical(named) in {worldops.canonical(path) for path in live}
        assert world.apply(ops.hostile(variant)).skipped
        script = [ops.advance(5 * DAY_MS), *maintain(1, OpKind.EXPIRE, **EXPIRE), ops.read()]
        assert apply_all(world, script) == []
        assert world.state().metadata.snapshot_by_id(loose[-1].snapshot_id) is None, "the expiry took the crafted one"
        assert all(world.store.exists(path) for path in live)

    def test_a_file_outside_the_table_must_not_be_deleted(self, run: Runner) -> None:
        script = [*BASE, ops.hostile("outside"), ops.advance(5 * DAY_MS), *maintain(1, OpKind.EXPIRE, **EXPIRE)]
        result = run(script, [correct_engine])
        assert any(v.invariant == "I4" and "outside the table location" in v.summary for v in result.violations)

    def test_spellings_resolve_to_one_name(self) -> None:
        assert worldops.canonical("file:/a/b/../c.parquet/") == "/a/c.parquet"
        assert worldops.canonical("file:///a//c.parquet") == "/a/c.parquet"
        assert worldops.canonical("/a/c.parquet") == "/a/c.parquet"
        assert worldops.canonical("s3://bucket/t/data/../../x") == "s3://bucket/x"
        assert worldops.canonical("s3a://bucket/t/x") == worldops.canonical("s3://bucket/t/x") == "s3://bucket/t/x"
        assert worldops.canonical("S3://bucket//t/./x/") == "s3://bucket/t/x"
        assert worldops.canonical("file://localhost/a/b") == "/a/b"
        assert worldops.canonical("s3://bucket") == "s3://bucket"
        assert worldops.canonical("relative/../x") == "x"


class TestChecksFedByTheWorld:
    """Checks that had only direct tests fire here on what the world hands them."""

    def test_a_staged_file_deleted_by_a_cleanup_is_an_in_flight_writers_file(self, make_world: WorldMaker) -> None:
        world = make_world([flawed(ignore_grace=True)])
        script = [*BASE, ops.stage(1, 100, 4), *maintain(1, OpKind.ORPHANS, **CLEAN)]
        assert "I4" in apply_all(world, script)
        (violation,) = [found for found in world.violations if "in-flight" in found.summary]
        assert violation.summary == "1 file(s) of an in-flight writer were deleted"

    def test_a_live_file_of_another_size_is_reported(self, make_world: WorldMaker) -> None:
        world = make_world([reference_engine])
        assert apply_all(world, [*BASE]) == []
        head = world.state().metadata.snapshot_by_name("main")
        assert head is not None
        victim = world.manifests.snapshot(head).data_files[0].path
        world.store.put(victim, world.store.get(victim)[:-1])
        world.journal.mutations += 1
        found = world.apply(ops.read()).violations
        assert any(v.invariant == "I3" and "1 with a wrong size" in v.summary for v in found)

    def test_a_snapshot_the_run_did_not_commit_is_a_phantom(self, make_world: WorldMaker) -> None:
        world = make_world([flawed(report_phantom=True)])
        assert apply_all(world, [*BASE, *maintain(1, OpKind.COMPACT, min_input_files=2)]) == ["I8"]
        assert f"reports snapshot(s) [{PHANTOM_SNAPSHOT}] that the run did not commit" in world.violations[0].summary

    def test_a_delete_that_was_reported_and_not_made_is_seen(self, make_world: WorldMaker) -> None:
        world = make_world([flawed(claim_deletes=True)])
        script = [*BASE, ops.plant("left"), ops.advance(4 * DAY_MS), *maintain(1, OpKind.ORPHANS, **CLEAN)]
        assert "I8" in apply_all(world, script)
        assert "1 file(s) reported as deleted are still in storage" in world.violations[0].summary


def observed(**fields: Any) -> ObservedRun:
    return ObservedRun(op=fields.pop("op", OpKind.EXPIRE), **fields)


class TestHonestOutcome:
    """Review M1."""

    @pytest.mark.parametrize("kind", [OutcomeKind.NOTHING_TO_DO, OutcomeKind.CONFLICT, OutcomeKind.VALIDATION])
    def test_an_outcome_that_says_nothing_changed_is_held_to_it(self, kind: OutcomeKind) -> None:
        outcome = Outcome(OpKind.EXPIRE, kind, "x")
        removed = i8_honest_outcome(3, outcome, observed(removed_snapshots=frozenset({1, 2})))
        assert [v.invariant for v in removed] == ["I8"]
        assert "removed 2 snapshot(s)" in removed[0].summary
        orphans = Outcome(OpKind.ORPHANS, kind, "x")
        deleted = i8_honest_outcome(3, orphans, observed(op=OpKind.ORPHANS, foreign_deletes=frozenset({"s3://b/x"})))
        assert "deleted 1 existing file(s) it had not written" in deleted[0].summary
        assert deleted[0].paths == ("s3://b/x",)
        assert i8_honest_outcome(3, outcome, observed()) == []

    def test_a_safety_abort_after_the_commit_is_not_a_lie(self) -> None:
        outcome = Outcome(OpKind.EXPIRE, OutcomeKind.SAFETY_ABORT, "file cleanup aborted")
        assert i8_honest_outcome(3, outcome, observed(removed_snapshots=frozenset({1}))) == []

    def test_a_failed_group_excuses_a_snapshot_only_after_an_ambiguous_fault(self) -> None:
        groups = (GroupOutcome("a", OutcomeKind.COMMITTED, snapshot_id=1), GroupOutcome("b", OutcomeKind.FAILED))
        outcome = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED, planned_actions=2, groups=groups)
        seen = {"op": OpKind.COMPACT, "created_snapshots": frozenset({1, 2})}
        without = i8_honest_outcome(3, outcome, observed(**seen))
        assert "it does not report" in without[0].summary
        assert i8_honest_outcome(3, outcome, observed(**seen, ambiguous_fired=True)) == []


class TestLeaks:
    def test_only_an_empty_key_ending_in_a_slash_is_a_directory_marker(self) -> None:
        marker = ObjectInfo("s3://b/t/data/", 0, 10)
        disguised = ObjectInfo("s3://b/t/data/part-0001.parquet/", 5_000_000, 10)
        assert find_leaks([marker, disguised], frozenset(), 100, frozenset()) == [disguised]


class TestIntermediateSnapshots:
    """Review H6: two snapshots in one catalog commit, the first never the head of anything."""

    def rows(self, world: World) -> pa.Table:
        return world.catalog.pyiceberg_table(TABLE).scan().to_arrow()

    def test_a_snapshot_inside_one_commit_is_an_observation_not_a_violation(self, make_world: WorldMaker) -> None:
        world = make_world()
        assert apply_all(world, list(BASE)) == []
        before = {snapshot.snapshot_id for snapshot in world.state().metadata.snapshots}
        table = world.catalog.pyiceberg_table(TABLE)
        table.overwrite(self.rows(world))
        added = {snapshot.snapshot_id for snapshot in world.state().metadata.snapshots} - before
        assert len(added) == 2
        assert world.apply(ops.read()).violations == ()
        assert len(world.checker.intermediate) == 1
        assert set(world.checker.intermediate) < added
        assert len(world.observations) == 1
        assert "never headed a ref" in world.observations[0]
        assert world.facts["intermediate-snapshots"] == 1

    def test_a_write_through_pyiceberg_is_not_given_the_manifests_of_an_earlier_world(
        self, make_world: WorldMaker
    ) -> None:
        for first in (ops.append(1, 30, days=[0], files=2), BASE[0]):
            world = make_world()
            assert apply_all(world, [first, *BASE[1:]]) == []
            world.catalog.pyiceberg_table(TABLE).overwrite(self.rows(world))
        assert world.apply(ops.read()).violations == ()

    def test_an_empty_snapshot_that_headed_main_is_still_a_violation(self, make_world: WorldMaker) -> None:
        world = make_world()
        assert apply_all(world, list(BASE)) == []
        rows = self.rows(world)
        table = world.catalog.pyiceberg_table(TABLE)
        table.delete()
        world.catalog.pyiceberg_table(TABLE).append(rows)
        found = world.apply(ops.read()).violations
        assert world.checker.intermediate == {}
        assert "I2" in invariants_of(found)


class TestSubjects:
    def test_needs_are_counted(self) -> None:
        assert missing_facts(("a", "b>=2", "c"), {"a": 1, "b": 1}) == ["b>=2", "c"]
        assert missing_facts(("b>=2",), {"b": 2}) == []

    def test_every_scenario_declares_a_subject(self) -> None:
        assert all(scenario.subject and scenario.needs for scenario in SCENARIOS)


def test_the_flawed_engines_report_a_partly_failed_run_as_committed() -> None:
    """The summary the reference engine had before ADR 0079, kept by the engines of this tier."""
    kind = OutcomeKind
    assert most_favourable_kind([kind.SAFETY_ABORT, kind.FAILED, kind.COMMITTED]) is kind.COMMITTED
    assert most_favourable_kind([kind.NOTHING_TO_DO, kind.VALIDATION, kind.CONFLICT]) is kind.VALIDATION
    assert most_favourable_kind([kind.CONFLICT, kind.SAFETY_ABORT]) is kind.CONFLICT
    assert most_favourable_kind([]) is kind.NOTHING_TO_DO
    assert most_favourable_kind([kind.NOTHING_TO_DO]) is kind.NOTHING_TO_DO
