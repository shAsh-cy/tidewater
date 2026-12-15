"""The world: writers, maintenance runs, faults, the journal and the recorded timeline."""

from __future__ import annotations

from typing import Any, cast

import pytest

from tests.harness.conftest import Runner, WorldMaker
from tests.harness.engines import correct_engine, flawed, second_engine
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import PermanentStoreError, TransientStoreError, UsageError
from tidewater.core.plan import Requests
from tidewater.core.protocols import DeleteMode, StoreOp, TableState
from tidewater.core.types import ObjectInfo, OpKind
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.harness import ops
from tidewater.harness.faults import ArmedFault, FaultInjector, FaultKind, SimulatedCrash, SkewedClock
from tidewater.harness.journal import JournalStore, RequestTally, StorageJournal
from tidewater.harness.manifests import CONTENT_EQUALITY_DELETES, CONTENT_POSITION_DELETES, ManifestStore
from tidewater.harness.ops import Op
from tidewater.harness.placement import VIRTUAL_ROOT, Placement
from tidewater.harness.run import InvariantViolatedError, invariants_of, load_factory, primary
from tidewater.harness.world import World, WorldConfig
from tidewater.report.validate import validate_document
from tidewater.store.decorators import VirtualClockStore
from tidewater.store.local import LocalStore

CLEAN = {"max_delete_fraction": 1.0, "allow_delete": True}


def outcomes(world: World, lane: str = "maintainer") -> list[str]:
    return [step["outcome"] for step in world.steps if step["lane"] == lane and step["reason"] != "started"]


def maintain(world: World, run: int, kind: OpKind, **options: Any) -> dict[str, Any]:
    world.apply(ops.start(run, kind, options=options))
    return dict(world.apply(ops.finish(run)).step)


def seeded(world: World) -> None:
    world.apply(ops.append(world.next_key, 12, days=[0, 1], files=2))
    world.apply(ops.append(world.next_key, 8, days=[0, 1], files=2))


class TestOps:
    def test_round_trip_through_json(self) -> None:
        recorded = [
            ops.append(1, 3, days=[0, 2], files=2, writer=1, via=ops.VIA_PYICEBERG),
            ops.stage(1, 4, 2),
            ops.commit_staged(1),
            ops.delete([1, 2], mode=DeleteMode.EQUALITY),
            ops.upsert([3]),
            ops.start(1, OpKind.COMPACT, engine=1, partitions=["ts_day=2025-12-01"], options={"min_input_files": 2}),
            ops.step(1),
            ops.finish(1),
            ops.advance(60_000),
            ops.tag("release", back=1),
            ops.branch("audit"),
            ops.arm(FaultKind.STORE_TRANSIENT, store_op=StoreOp.GET, count=2, path_part="data/"),
            ops.read(),
        ]
        assert [Op.from_json(op.to_json()) for op in recorded] == recorded


class TestWriters:
    def test_every_write_path_agrees_with_the_model(self, make_world: WorldMaker) -> None:
        world = make_world()
        world.apply(ops.append(world.next_key, 10, days=[0, 1], files=2))
        world.apply(ops.append(world.next_key, 4, via=ops.VIA_PYICEBERG))
        world.apply(ops.delete(world.model.live_keys()[:2]))
        world.apply(ops.upsert(world.model.live_keys()[:2]))
        world.apply(ops.delete(world.model.live_keys()[-2:], mode=DeleteMode.EQUALITY))
        world.apply(ops.upsert(world.model.live_keys()[2:4], mode=DeleteMode.EQUALITY))
        result = world.apply(ops.read())
        assert world.violations == []
        assert not result.skipped
        assert len(world.model.live_keys()) == 10
        assert world.state().metadata.snapshot_by_name("main") is not None
        files = ManifestStore(world.store).snapshot(world.state().metadata.snapshots[-1])
        contents = {entry.content for entry in files.delete_files}
        assert contents == {CONTENT_POSITION_DELETES, CONTENT_EQUALITY_DELETES}
        assert world.config.readers == ("pyiceberg", "duckdb", "reference")
        for step in world.steps:
            assert step["lane"] in {"writer", "storage"}

    def test_stage_then_commit(self, make_world: WorldMaker) -> None:
        world = make_world()
        world.apply(ops.append(world.next_key, 3))
        world.apply(ops.stage(1, world.next_key, 4))
        assert world.staged_ids() == [1]
        assert len(world.model.live_keys()) == 3
        world.apply(ops.commit_staged(1))
        assert world.staged_ids() == []
        assert len(world.model.live_keys()) == 7
        assert world.violations == []

    def test_operations_without_a_target_are_skipped(self, make_world: WorldMaker) -> None:
        world = make_world()
        assert world.apply(ops.delete([5])).skipped
        assert world.apply(ops.upsert([5])).skipped
        assert world.apply(ops.commit_staged(9)).skipped
        assert world.apply(ops.step(4)).skipped
        assert world.apply(ops.finish(4)).skipped
        assert world.apply(ops.tag("early")).skipped
        world.apply(ops.append(1, 2))
        assert world.apply(ops.append(1, 2)).skipped
        world.apply(ops.tag("t"))
        assert world.apply(ops.branch("t")).skipped
        world.apply(ops.start(1, OpKind.COMPACT))
        assert world.apply(ops.start(1, OpKind.COMPACT)).skipped
        assert world.violations == []
        assert len(world.steps) == len(world.ops)

    def test_unknown_operation_is_a_usage_error(self, make_world: WorldMaker) -> None:
        with pytest.raises(UsageError):
            make_world().apply(Op("teleport", {}))

    def test_refs_point_back_in_history(self, make_world: WorldMaker) -> None:
        world = make_world()
        seeded(world)
        world.apply(ops.tag("first", back=5))
        world.apply(ops.branch("second"))
        state = world.state()
        snapshots = state.metadata.snapshots
        assert state.metadata.refs["first"].snapshot_id == snapshots[0].snapshot_id
        assert state.metadata.refs["second"].snapshot_id == snapshots[-1].snapshot_id


class TestMaintenance:
    def test_compact_expire_orphans_and_dangling(self, make_world: WorldMaker) -> None:
        world = make_world(config=WorldConfig(seed=3, record_frames=True))
        seeded(world)
        world.apply(ops.delete(world.model.live_keys()[:3]))
        world.apply(ops.upsert(world.model.live_keys()[:2], mode=DeleteMode.EQUALITY))
        assert maintain(world, 1, OpKind.COMPACT)["outcome"] == "committed"
        assert maintain(world, 2, OpKind.DANGLING)["outcome"] == "committed"
        world.apply(ops.advance(HOUR_MS))
        assert maintain(world, 3, OpKind.EXPIRE, older_than_age_ms=0, retain_last=1)["outcome"] == "committed"
        world.apply(ops.advance(4 * DAY_MS))
        cleanup = maintain(world, 4, OpKind.ORPHANS, grace_ms=world.config.grace_ms, **CLEAN)
        assert cleanup["outcome"] in {"committed", "nothing-to-do"}
        world.apply(ops.read())
        assert world.violations == []
        assert world.runs_in_flight() == []
        assert len(world.state().metadata.snapshots) == 1
        assert world.partitions() == ["ts_day=2025-12-01", "ts_day=2025-12-02"]
        assert world.frames
        for frame in world.frames:
            assert frame["step"]["index"] < len(world.steps)
        totals = world.frames[-1]["totals"]
        assert totals["class_a"] > 0
        assert totals["class_b"] > 0

    def test_stepping_goes_through_the_phases(self, make_world: WorldMaker) -> None:
        world = make_world()
        seeded(world)
        world.apply(ops.start(1, OpKind.COMPACT))
        assert world.runs_in_flight() == [1]
        phases = []
        while world.runs_in_flight():
            phases.append(world.apply(ops.step(1)).step["phase"])
        assert phases == ["plan", "read", "write", "validate", "commit", "cleanup", None]
        assert world.steps[-1]["outcome"] == "committed"

    def test_second_engine_and_engine_identity(self, make_world: WorldMaker) -> None:
        world = make_world()
        seeded(world)
        assert world.engine_count == 2
        assert world.engine_name(0) != world.engine_name(1)
        assert world.engine_version(0)
        world.apply(ops.start(1, OpKind.COMPACT, engine=1))
        step = world.apply(ops.finish(1)).step
        assert step["by"] == world.engine_name(1)
        assert step["outcome"] == "committed"

    def test_unsupported_operation_is_recorded(self, make_world: WorldMaker) -> None:
        world = make_world(engines=(flawed(no_dangling=True),))
        seeded(world)
        step = world.apply(ops.start(1, OpKind.DANGLING)).step
        assert step["outcome"] == "unsupported"
        assert world.runs_in_flight() == []

    def test_clock_advance_is_clamped_while_work_is_in_flight(self, make_world: WorldMaker) -> None:
        world = make_world()
        seeded(world)
        world.apply(ops.stage(1, world.next_key, 2))
        before = world.clock.now_ms()
        assert world.apply(ops.advance(4 * DAY_MS)).skipped
        assert world.clock.now_ms() == before
        assert not world.apply(ops.advance(HOUR_MS)).skipped
        assert world.clock.now_ms() == before + HOUR_MS

    def test_steps_validate_against_the_report_schema(self, run: Runner) -> None:
        def script(world: World) -> None:
            seeded(world)
            maintain(world, 1, OpKind.COMPACT)

        result = run(script, config=WorldConfig(seed=2, record_frames=True))
        document = {
            "schema_version": "1.0",
            "kind": "playback",
            "engine": result.engine,
            "engine_version": result.engine_version,
            "scenario": "unit",
            "tier": "model",
            "seed": result.seed,
            "steps": list(result.steps),
            "violation": None,
        }
        validate_document(document)
        assert result.passed
        assert result.snapshots_read > 0


class TestFaults:
    @pytest.mark.parametrize(
        ("fault", "expected"),
        [
            (FaultKind.CRASH_AFTER_DATA, "crashed"),
            (FaultKind.CRASH_AFTER_MANIFESTS, "crashed"),
            (FaultKind.CRASH_AFTER_COMMIT, "crashed"),
            (FaultKind.AMBIGUOUS_COMMIT, "committed"),
            (FaultKind.AMBIGUOUS_THEN_OUTAGE, "failed"),
            (FaultKind.CONFLICT, "committed"),
        ],
    )
    def test_commit_faults_against_a_correct_engine(
        self, make_world: WorldMaker, fault: FaultKind, expected: str
    ) -> None:
        world = make_world()
        seeded(world)
        world.apply(ops.arm(fault, first_key=world.next_key, rows=2))
        step = maintain(world, 1, OpKind.COMPACT)
        assert step["outcome"] == expected
        world.apply(ops.read())
        assert world.violations == []
        if fault is FaultKind.CONFLICT:
            assert "conflict injected" in step["reason"]
            assert len(world.model.live_keys()) == 22

    @pytest.mark.parametrize("fault", [FaultKind.STORE_TRANSIENT, FaultKind.STORE_PERMANENT])
    @pytest.mark.parametrize("store_op", [StoreOp.GET, StoreOp.PUT, StoreOp.LIST])
    def test_store_faults_never_break_an_invariant(
        self, make_world: WorldMaker, fault: FaultKind, store_op: StoreOp
    ) -> None:
        world = make_world()
        seeded(world)
        world.apply(ops.arm(fault, store_op=store_op, count=2))
        compact = maintain(world, 1, OpKind.COMPACT)
        world.apply(ops.advance(4 * DAY_MS))
        maintain(world, 2, OpKind.ORPHANS, grace_ms=world.config.grace_ms, **CLEAN)
        world.apply(ops.read())
        assert world.violations == []
        assert compact["outcome"] in {"committed", "failed"}

    def test_clock_skew_within_bounds_is_tolerated(self, make_world: WorldMaker) -> None:
        world = make_world()
        seeded(world)
        world.apply(ops.arm(FaultKind.CRASH_AFTER_DATA))
        maintain(world, 1, OpKind.COMPACT)
        step = world.apply(ops.arm(FaultKind.CLOCK_SKEW, skew_ms=10 * world.config.max_skew_ms)).step
        assert str(world.config.max_skew_ms) in step["reason"]
        world.apply(ops.advance(world.config.grace_ms - world.config.max_skew_ms // 2))
        maintain(world, 2, OpKind.ORPHANS, grace_ms=world.config.grace_ms, **CLEAN)
        assert world.violations == []

    def test_engine_exception_is_recorded_as_failed(self, make_world: WorldMaker) -> None:
        world = make_world(engines=(flawed(raise_in_plan=True),))
        seeded(world)
        step = maintain(world, 1, OpKind.COMPACT)
        assert step["outcome"] == "failed"
        assert "RuntimeError" in step["reason"]
        assert world.runs_in_flight() == []
        assert world.violations == []

    def test_injector_units(self) -> None:
        interloped: list[int] = []
        injector = FaultInjector(lambda: interloped.append(1))
        with pytest.raises(UsageError):
            injector.arm(ArmedFault(FaultKind.CONFLICT, 0))
        with pytest.raises(UsageError):
            injector.arm(ArmedFault(FaultKind.CLOCK_SKEW, 1))
        injector.arm(ArmedFault(FaultKind.STORE_TRANSIENT, 1, StoreOp.GET, "/data/"))
        injector.before(StoreOp.GET, "s3://b/t/metadata/x")
        injector.before(StoreOp.HEAD, "s3://b/t/data/x")
        with pytest.raises(TransientStoreError):
            injector.before(StoreOp.GET, "s3://b/t/data/x")
        injector.before(StoreOp.GET, "s3://b/t/data/x")
        injector.arm(ArmedFault(FaultKind.STORE_PERMANENT, 1))
        assert len(injector.armed()) == 1
        with pytest.raises(PermanentStoreError):
            injector.before(StoreOp.LIST, "s3://b/")
        injector.arm(ArmedFault(FaultKind.CRASH_AFTER_COMMIT, 1))
        applied: list[int] = []

        def apply() -> TableState:
            applied.append(len(applied))
            return cast(TableState, None)

        with pytest.raises(SimulatedCrash):
            injector.commit(apply)
        injector.arm(ArmedFault(FaultKind.CONFLICT, 1))
        injector.commit(apply)
        assert interloped == [1]
        assert applied == [0, 1]
        assert injector.armed() == ()
        assert injector.fired == [
            FaultKind.STORE_TRANSIENT,
            FaultKind.STORE_PERMANENT,
            FaultKind.CRASH_AFTER_COMMIT,
            FaultKind.CONFLICT,
        ]

    def test_skewed_clock(self) -> None:
        inner = ManualClock(1_000)
        clock = SkewedClock(inner, 50)
        clock.set_skew(-20)
        assert clock.now_ms() == 980
        assert clock.skew_ms == -20
        assert clock.max_skew_ms == 50
        clock.sleep_ms(10)
        assert inner.now_ms() == 1_010
        with pytest.raises(UsageError):
            clock.set_skew(51)


class TestJournal:
    def test_journal_records_deletes_overwrites_and_requests(self, tmp_path: Any) -> None:
        clock = ManualClock(5_000)
        journal = StorageJournal()
        tally = RequestTally()
        store = JournalStore(VirtualClockStore(LocalStore(), clock), journal, "tester", clock)
        path = (tmp_path / "store" / "a.bin").as_uri()
        store.put(path, b"abc")
        assert journal.mutations == 0
        store.put(path, b"abcd")
        assert journal.mutations == 1
        assert store.get(path) == b"abcd"
        assert store.get_range(path, 1, 2) == b"bc"
        assert store.exists(path)
        assert store.head(path).size_bytes == 4
        assert [info.path for info in store.list(path.rsplit("/", 1)[0] + "/")] == [path]
        clock.advance(100)
        store.delete(path)
        store.delete(path)
        first, second = journal.deletions
        assert (first.by, first.size_bytes, first.created_ms, first.at_ms) == ("tester", 4, 5_000, 5_100)
        assert second.created_ms is None
        assert journal.mutations == 2
        for op, nbytes in (
            (StoreOp.PUT, 10),
            (StoreOp.LIST, 5),
            (StoreOp.GET, 7),
            (StoreOp.HEAD, 0),
            (StoreOp.DELETE, 0),
        ):
            tally.record(op, path, nbytes, 1)
        assert tally.requests == Requests(class_a=2, class_b=2, free_ops=1, bytes_read=12, bytes_written=10)


class TestRunHelpers:
    def test_primary_prefers_resurrection(self, run: Runner) -> None:
        def script(world: World) -> None:
            seeded(world)
            world.apply(ops.start(1, OpKind.COMPACT))
            for _ in range(3):
                world.apply(ops.step(1))
            world.apply(ops.delete(world.model.live_keys()[:2]))
            world.apply(ops.finish(1))

        result = run(script, engines=(flawed(skip_validation=True), second_engine))
        assert not result.passed
        assert invariants_of(result.violations)[0] == "I5"
        assert result.violation is not None
        assert result.violation.invariant == "I5"
        assert result.violation is primary(result.violations)
        assert result.evidence is not None
        assert result.evidence.actual.num_rows > result.evidence.expected.num_rows
        assert result.steps[-1]["violation"] is True
        error = InvariantViolatedError(result.violations)
        assert "I5" in str(error)
        assert primary([]) is None
        good = run(script)
        assert good.passed
        assert good.steps[-1]["outcome"] == "validation"

    def test_load_factory(self) -> None:
        assert load_factory("tests.harness.engines:correct_engine") is correct_engine
        for bad in (
            "no-colon",
            "tests.harness.engines:missing",
            "no.such.module:thing",
            "tests.harness.engines:Flaws.x",
        ):
            with pytest.raises(UsageError):
                load_factory(bad)


class TestLostCommits:
    """The head of main is judged against the writer operations, not against the table's own parents."""

    SCRIPT = (
        ops.append(1, 6, days=[0], files=2),
        ops.append(7, 6, days=[0], files=2),
        ops.delete([2, 3]),
        ops.start(1, OpKind.COMPACT),
        ops.finish(1),
    )

    def test_rollback_reported_as_nothing_to_do_is_caught_at_the_maintenance_step(self, run: Runner) -> None:
        result = run(list(self.SCRIPT), [flawed(roll_back_main=True)])
        assert result.steps[-1]["outcome"] == "nothing-to-do"
        assert len(result.steps) == len(self.SCRIPT)
        assert {violation.step for violation in result.violations} == {4}
        assert "I1" in invariants_of(result.violations)
        assert any("does not contain the last writer commit" in v.summary for v in result.violations)

    def test_rewrite_committed_on_a_stale_parent_is_caught_at_the_maintenance_step(self, run: Runner) -> None:
        result = run(list(self.SCRIPT), [flawed(stale_parent=True)])
        assert result.steps[-1]["outcome"] == "committed"
        assert {violation.step for violation in result.violations} == {4}
        fired = invariants_of(result.violations)
        assert "I1" in fired
        assert "I5" in fired

    def test_the_same_script_is_clean_for_the_correct_engine(self, run: Runner) -> None:
        assert run(list(self.SCRIPT), [correct_engine]).violations == ()


class TestTableLoadsPerStep:
    """The world loads the table a fixed number of times per step (docs/reviews/final-latency.md, M7)."""

    SCRIPT = (
        ops.append(1, 8, days=[0], files=2),
        ops.append(9, 8, days=[0], files=2),
        ops.delete([2, 3]),
        ops.start(1, OpKind.COMPACT, options={"min_input_files": 2}),
        ops.step(1),
        ops.finish(1),
        ops.tag("kept"),
        ops.advance(60_000),
        ops.read(),
    )

    def test_each_kind_of_step_has_its_budget_of_loads(
        self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = make_world([correct_engine])
        loads: list[int] = []
        state = World.state

        def counted(self: World) -> TableState:
            loads[-1] += 1
            return state(self)

        monkeypatch.setattr(World, "state", counted)
        for op in self.SCRIPT:
            loads.append(0)
            result = world.apply(op)
            assert not result.violations
        steps_of_the_run = [step for step in world.steps if step["op"] == "compact"]
        assert steps_of_the_run[-1]["outcome"] == "committed"
        # A writer step: one load to find its commit, one for the check, counts and frame.
        # start: one after the launch. step: one before the phase, one after, one for the check.
        # finish: one before the first phase and one after each, one for the check.
        # A ref step: its own load and the check's. advance and read: the check's.
        assert loads[:5] == [2, 2, 2, 2, 3]
        assert loads[6:] == [2, 1, 1]
        assert loads[5] == 8, "five phases left and the end of the run: six loads after, one before, the check"


class TestReferenceScanBudget:
    """The reference scan asks for the size of each object once per scan, however many pairs
    of data file and delete file the snapshot has (docs/reviews/final-latency.md, M7)."""

    def test_one_head_per_object_and_scan(self, make_world: WorldMaker, monkeypatch: pytest.MonkeyPatch) -> None:
        world = make_world([correct_engine])
        script = [
            ops.append(1, 12, days=[0, 1], files=3),
            ops.append(13, 12, days=[0, 1], files=3),
            ops.delete([2, 3, 14]),
            ops.delete([4, 15], mode=DeleteMode.EQUALITY),
            ops.upsert([5, 16]),
            ops.read(),
        ]
        for op in script:
            assert not world.apply(op).violations
        head = world.state().metadata.snapshot_by_name("main")
        assert head is not None
        files = world.manifests.snapshot(head)
        assert len(files.data_files) >= 6
        assert len(files.delete_files) >= 3
        asked: list[str] = []
        real_head = LocalStore.head

        def counted(self: LocalStore, path: str) -> ObjectInfo:
            asked.append(path)
            return real_head(self, path)

        monkeypatch.setattr(LocalStore, "head", counted)
        scanned = world.reference_scan.scan(files)
        objects = {entry.path for entry in (*files.data_files, *files.delete_files)}
        assert all(path.startswith(f"file://{VIRTUAL_ROOT}/") for path in objects)
        assert sorted(Placement.at(world.root).virtual(path) for path in asked) == sorted(objects)
        assert sum(one.deleted_rows for one in scanned) == 7
        assert sum(one.rows.num_rows for one in scanned) == len(world.model.live_keys()) == 19
        asked.clear()
        world.reference_scan.scan(files)
        assert sorted(Placement.at(world.root).virtual(path) for path in asked) == sorted(objects)
