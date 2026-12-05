"""The reference engine in the model tier, the directed search and reader sampling."""

from __future__ import annotations

import pytest

from tests.harness.conftest import Runner, WorldMaker
from tests.harness.engines import flawed
from tests.harness.test_invariants import _Fixed, rows
from tidewater.core.errors import UsageError
from tidewater.core.types import OpKind
from tidewater.harness import ops
from tidewater.harness.directed import MOTIFS, Search, directed_script
from tidewater.harness.faults import FaultKind
from tidewater.harness.readers import ReaderPanel
from tidewater.harness.reference import REFERENCE_SPEC, reference_engine
from tidewater.harness.rng import SeededRng
from tidewater.harness.run import load_factory
from tidewater.harness.scenarios import DEFAULT_SCALE, PUBLISHED_SIZING, SCENARIOS, Driver, Sizing, scenario_named
from tidewater.harness.workloads import MS_PER_DAY
from tidewater.harness.world import WorldConfig

REFERENCE = (reference_engine, reference_engine)


class TestReferenceEngine:
    def test_the_spec_names_the_factory(self) -> None:
        assert load_factory(REFERENCE_SPEC) is reference_engine

    @pytest.mark.parametrize("name", [scenario.name for scenario in SCENARIOS])
    def test_curated_scenarios_pass(self, run: Runner, name: str) -> None:
        result = run(scenario_named(name).script(1), REFERENCE)
        assert result.violations == ()
        assert result.engine == "tidewater"

    @pytest.mark.parametrize("name", [scenario.name for scenario in SCENARIOS])
    def test_every_scenario_exercises_its_subject(self, run: Runner, name: str) -> None:
        """A scenario whose subject does not occur on the reference engine proves nothing."""
        scenario = scenario_named(name)
        result = run(scenario.script(DEFAULT_SCALE), REFERENCE)
        assert result.violations == ()
        assert scenario.missing(result.facts) == []

    def test_a_scenario_can_be_run_with_more_rows_and_its_own_target(self, run: Runner) -> None:
        scenario = scenario_named("fragment-and-heal")
        sizing = Sizing(scale=2, row_factor=40, target_file_size_bytes=48 * 1024)
        result = run(scenario.script(sizing), REFERENCE, config=WorldConfig(seed=1, record_frames=True))
        assert result.violations == ()
        assert scenario.missing(result.facts) == []
        appended = [op.args["rows"] for op in result.ops if op.kind == "append"]
        assert appended == [160, 200, 160, 200]
        (compaction,) = [op for op in result.ops if op.kind == "start" and op.args["op"] == "compact"]
        assert compaction.args["options"] == {"target_file_size_bytes": 48 * 1024}
        sizes = [size for part in result.frames[-1]["partitions"] for _id, size, *_rest in part["files"]]
        assert len(sizes) == 2
        assert all(size > 2_000 for size in sizes)
        assert PUBLISHED_SIZING.compact_options == {"target_file_size_bytes": 192 * 1024}
        assert Sizing().compact_options == {}

    def test_expiry_removes_snapshots_and_deletes_files(self, make_world: WorldMaker) -> None:
        world = make_world(REFERENCE)
        for first_key in (1, 5, 9):
            world.apply(ops.append(first_key, 4, days=[0], files=2))
        world.apply(ops.start(1, OpKind.COMPACT))
        world.apply(ops.finish(1))
        before = len(world.state().metadata.snapshots)
        world.apply(ops.advance(MS_PER_DAY))
        world.apply(
            ops.start(2, OpKind.EXPIRE, options={"older_than_age_ms": 0, "retain_last": 1, "allow_delete": True})
        )
        step = world.apply(ops.finish(2)).step
        assert step["outcome"] == "committed"
        assert step["deleted_objects"] > 0
        assert len(world.state().metadata.snapshots) == 1 < before
        assert world.violations == []

    def test_every_operation_commits_work_in_some_scenario(self, run: Runner) -> None:
        """Non-vacuity: the scenarios make the reference engine do each kind of maintenance."""
        committed: dict[str, int] = {}
        deleted: dict[str, int] = {}
        for name in ("fragment-and-heal", "merge-pressure", "crash-mid-rewrite"):
            result = run(scenario_named(name).script(2), REFERENCE)
            assert result.violations == ()
            for step in result.steps:
                if step["lane"] == "maintainer" and step["outcome"] == "committed":
                    committed[step["op"]] = committed.get(step["op"], 0) + 1
                    deleted[step["op"]] = deleted.get(step["op"], 0) + step["deleted_objects"]
        assert set(committed) == {"compact", "expire", "orphans", "dangling"}
        assert deleted["expire"] > 0
        assert deleted["orphans"] > 0

    def test_dangling_pass_commits_after_another_engine_left_deletes(self, make_world: WorldMaker) -> None:
        """The reference compaction drops the deletes it applied. A second engine that rewrites
        data files and keeps the delete files leaves them dangling; the reference engine's
        pass must then remove them. (In merge-pressure a writer leaves them.)"""
        world = make_world((flawed(keep_deletes=True), reference_engine))
        world.apply(ops.append(1, 8, days=[0], files=3))
        world.apply(ops.append(9, 4, days=[0], files=2))
        world.apply(ops.delete([2, 3]))
        world.apply(ops.start(1, OpKind.COMPACT, engine=0))
        assert world.apply(ops.finish(1)).step["outcome"] == "committed"
        world.apply(ops.start(2, OpKind.DANGLING, engine=1))
        step = world.apply(ops.finish(2)).step
        assert (step["by"], step["outcome"]) == ("tidewater", "committed")
        assert step["removed_delete_files"] > 0
        world.apply(ops.read())
        assert world.violations == []

    def test_directed_search_is_clean_and_repeats(self, run: Runner) -> None:
        first = run(directed_script(3, 30), REFERENCE, WorldConfig(seed=3))
        second = run(directed_script(3, 30), REFERENCE, WorldConfig(seed=3))
        assert first.violations == ()
        assert len(first.steps) >= 30
        assert [op.to_json() for op in first.ops] == [op.to_json() for op in second.ops]
        assert [step["outcome"] for step in first.steps] == [step["outcome"] for step in second.steps]

    def test_every_motif_runs_and_the_reference_engine_stays_clean(self, make_world: WorldMaker) -> None:
        world = make_world([reference_engine, reference_engine])
        search = Search(Driver(world), SeededRng(5))
        for motif, _weight in MOTIFS:
            motif(search)
        assert world.violations == []
        assert {"compact", "expire", "orphans", "dangling"} <= {step["op"] for step in world.steps}

    def test_every_motif_has_a_weight(self) -> None:
        assert all(weight > 0 for _motif, weight in MOTIFS)
        assert len({motif.__name__ for motif, _weight in MOTIFS}) == len(MOTIFS)


class TestSampling:
    def test_panel_needs_two_readers_that_always_read(self) -> None:
        readers = [_Fixed("a", rows([1])), _Fixed("b", rows([1]))]
        with pytest.raises(UsageError):
            ReaderPanel(readers, sampled=frozenset({"a"}))

    def test_sampled_reader_reads_only_thorough_checks(self) -> None:
        readers = [_Fixed("a", rows([1])), _Fixed("b", rows([1])), _Fixed("c", rows([1]))]
        panel = ReaderPanel(readers, sampled=frozenset({"c"}))
        state = object()
        assert sorted(panel.read(state, 1, thorough=False).tables) == ["a", "b"]  # type: ignore[arg-type]  # the fixed readers ignore the state
        assert sorted(panel.read(state, 1).tables) == ["a", "b", "c"]  # type: ignore[arg-type]  # the fixed readers ignore the state

    def test_world_reads_everything_after_maintenance_and_on_read(self, make_world: WorldMaker) -> None:
        world = make_world(config=WorldConfig(seed=1, sample_every=1000))
        world.apply(ops.append(1, 6, days=[0], files=2))
        world.apply(ops.append(7, 6, days=[0], files=2))
        assert world.checker.thorough_reads == 0
        world.apply(ops.start(1, OpKind.COMPACT))
        world.apply(ops.finish(1))
        after_maintenance = world.checker.thorough_reads
        assert after_maintenance >= 1
        world.apply(ops.read())
        assert world.checker.thorough_reads > after_maintenance
        assert world.violations == []

    def test_sample_every_one_reads_everything_always(self, make_world: WorldMaker) -> None:
        world = make_world(config=WorldConfig(seed=1, sample_every=1))
        world.apply(ops.append(1, 6, days=[0], files=2))
        assert world.checker.thorough_reads >= 1


class TestNewOperations:
    def test_conflict_interloper_can_delete_rows(self, make_world: WorldMaker) -> None:
        world = make_world(REFERENCE)
        world.apply(ops.append(1, 8, days=[0], files=3))
        world.apply(ops.append(9, 4, days=[0], files=2))
        world.apply(ops.arm(FaultKind.CONFLICT, first_key=100, rows=1, delete_keys=[2, 3]))
        world.apply(ops.start(1, OpKind.COMPACT))
        world.apply(ops.finish(1))
        assert 2 not in world.model.live_keys()
        assert 3 not in world.model.live_keys()
        assert "conflict injected" in world.steps[-1]["reason"]
        assert world.violations == []

    def test_forced_advance_passes_the_in_flight_guard(self, make_world: WorldMaker) -> None:
        world = make_world()
        world.apply(ops.append(1, 4, days=[0]))
        world.apply(ops.stage(1, 5, 2))
        before = world.clock.now_ms()
        assert world.apply(ops.advance(4 * MS_PER_DAY)).skipped
        assert world.clock.now_ms() == before
        assert not world.apply(ops.advance(4 * MS_PER_DAY, force=True)).skipped
        assert world.clock.now_ms() == before + 4 * MS_PER_DAY
