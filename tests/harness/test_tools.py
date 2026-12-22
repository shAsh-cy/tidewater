"""Scheduler, determinism, shrinking, reproduction, retention, check, soak and the machine."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from tests.harness.conftest import Runner, run_seed
from tests.harness.engines import correct_engine, flawed, second_engine, skip_validation_engine
from tidewater.core.errors import UsageError
from tidewater.core.types import OpKind
from tidewater.harness import documents, ops
from tidewater.harness.check import SEEDED_SCENARIO, CheckOptions, run_check
from tidewater.harness.machine import MachineConfig, run_machine
from tidewater.harness.minimize import ddmin, minimize
from tidewater.harness.ops import Op
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.repro import ReproSpec, emit_repro, load_spec, main, repro_id, rerun
from tidewater.harness.retention import Retention
from tidewater.harness.run import RunResult, invariants_of, replay
from tidewater.harness.scheduler import SchedulerConfig
from tidewater.harness.soak import SeedRecord, SoakConfig, read_progress, run_soak
from tidewater.harness.world import WorldConfig
from tidewater.report.disclosure import FINDING_PENDING
from tidewater.report.validate import validate_document

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINES = (correct_engine, second_engine)
CORRECT_SPECS = ("tests.harness.engines:correct_engine", "tests.harness.engines:second_engine")
WRONG_SPECS = ("tests.harness.engines:skip_validation_engine", "tests.harness.engines:second_engine")


def race_ops() -> list[Op]:
    """A compaction races a delete, with operations around it that do not matter."""
    return [
        ops.append(1, 8, days=[0], files=2),
        ops.append(9, 4, days=[1], files=1),
        ops.advance(60_000),
        ops.start(1, OpKind.COMPACT),
        ops.step(1),
        ops.step(1),
        ops.step(1),
        ops.tag("noise"),
        ops.delete([1, 2]),
        ops.finish(1),
    ]


def relative_files(root: Path, suffixes: Sequence[str]) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.suffix in suffixes)


def stable(result: RunResult) -> tuple[object, ...]:
    return (
        [op.to_json() for op in result.ops],
        [json.dumps(step, sort_keys=True).replace(str(result.root), "") for step in result.steps],
        [(v.invariant, v.step, v.reader) for v in result.violations],
    )


class TestSchedulerAndDeterminism:
    @pytest.mark.parametrize("profile", ["cdc", "microbatch", "mixed"])
    def test_seeded_run_passes_on_the_correct_engine(
        self, tmp_path: Path, duckdb_reader: DuckDBReader, profile: str
    ) -> None:
        config = SchedulerConfig(profile=profile, steps=14, faults=True, pyiceberg_append_percent=30)
        result = run_seed(tmp_path / "w", ENGINES, 11, config, duckdb_reader=duckdb_reader)
        assert result.violations == ()
        assert len(result.steps) >= 15
        assert result.steps[-1]["op"] == "read"

    def test_same_seed_same_run_in_fresh_directories(self, tmp_path: Path, duckdb_reader: DuckDBReader) -> None:
        config = SchedulerConfig(profile="mixed", steps=16, faults=True)
        first = run_seed(tmp_path / "a", ENGINES, 5, config, duckdb_reader=duckdb_reader)
        second = run_seed(tmp_path / "b", ENGINES, 5, config, duckdb_reader=duckdb_reader)
        assert stable(first) == stable(second)
        names = relative_files(first.root, (".parquet", ".avro"))
        assert names
        assert names == relative_files(second.root, (".parquet", ".avro"))
        assert first.passed
        assert second.passed

    def test_different_seeds_give_different_interleavings(self, tmp_path: Path, duckdb_reader: DuckDBReader) -> None:
        config = SchedulerConfig(profile="mixed", steps=10, faults=False)
        first = run_seed(tmp_path / "a", ENGINES, 5, config, duckdb_reader=duckdb_reader)
        second = run_seed(tmp_path / "b", ENGINES, 6, config, duckdb_reader=duckdb_reader)
        assert [op.to_json() for op in first.ops] != [op.to_json() for op in second.ops]

    def test_wrong_engine_gives_the_same_verdict_twice(self, run: Runner) -> None:
        engines = (skip_validation_engine, second_engine)
        first = run(race_ops(), engines=engines)
        second = run(race_ops(), engines=engines)
        assert invariants_of(first.violations)[0] == "I5"
        assert stable(first) == stable(second)
        assert relative_files(first.root, (".parquet", ".avro")) == relative_files(second.root, (".parquet", ".avro"))

    def test_scheduler_finds_a_dishonest_engine(self, tmp_path: Path, duckdb_reader: DuckDBReader) -> None:
        engines = (flawed(deny_commit=True), flawed(deny_commit=True))
        config = SchedulerConfig(profile="microbatch", steps=40, faults=False)
        result = run_seed(tmp_path / "w", engines, 3, config, duckdb_reader=duckdb_reader)
        assert invariants_of(result.violations) == ["I8"]


class TestMinimize:
    def test_ddmin_finds_the_needed_pair(self) -> None:
        calls: list[int] = []

        def fails(candidate: Sequence[int]) -> bool:
            calls.append(len(candidate))
            return 3 in candidate and 7 in candidate

        assert ddmin(list(range(10)), fails) == [3, 7]
        assert ddmin([3, 7], fails) == [3, 7]
        assert ddmin([5], lambda candidate: True) == [5]

    def test_ddmin_respects_the_budget(self) -> None:
        calls: list[int] = []

        def fails(candidate: Sequence[int]) -> bool:
            calls.append(1)
            return 0 in candidate and 19 in candidate

        result = ddmin(list(range(20)), fails, max_tests=4)
        assert len(calls) <= 4
        assert 0 in result
        assert 19 in result

    def test_minimize_drops_what_does_not_matter(self, tmp_path: Path, duckdb_reader: DuckDBReader) -> None:
        engines = (skip_validation_engine, second_engine)
        config = WorldConfig(seed=1)
        smallest = minimize(
            tmp_path / "min", engines, config, race_ops(), "I5", duckdb_reader=duckdb_reader, max_tests=40
        )
        kinds = [op.kind for op in smallest.ops]
        assert len(smallest.ops) < len(race_ops())
        assert "tag" not in kinds
        assert "advance" not in kinds
        assert {"append", "start", "delete"} <= set(kinds)
        assert "I5" in invariants_of(smallest.result.violations)
        assert smallest.replays >= 2
        assert smallest.result.root.is_dir()
        leftovers = [path for path in (tmp_path / "min").iterdir() if path != smallest.result.root]
        assert leftovers == []


class TestRepro:
    def test_emitted_script_reproduces_the_failure(self, tmp_path: Path, duckdb_reader: DuckDBReader) -> None:
        config = WorldConfig(seed=1)
        failing = replay(
            tmp_path / "w", (skip_validation_engine, second_engine), config, race_ops(), duckdb_reader=duckdb_reader
        )
        spec = ReproSpec(WRONG_SPECS, config, "I5", failing.ops)
        directory = emit_repro(tmp_path / "out" / "repro", spec, failing)
        assert directory.name == repro_id(spec, failing.engine)
        assert directory.name.startswith("I5-")
        for name in ("repro.py", "repro.json", "violation.json", "timeline.json", "expected.json", "actual.json"):
            assert (directory / name).is_file()
        assert json.loads((directory / "violation.json").read_text())["invariant"] == "I5"
        expected = json.loads((directory / "expected.json").read_text())
        actual = json.loads((directory / "actual.json").read_text())
        assert len(actual) > len(expected)
        assert load_spec(directory) == spec
        environment = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        completed = subprocess.run(
            [sys.executable, str(directory / "repro.py")],
            capture_output=True,
            text=True,
            env=environment,
            cwd=tmp_path,
            check=False,
            timeout=300,
        )
        assert completed.returncode == 10, completed.stdout + completed.stderr
        assert "reproduced: I5" in completed.stdout

    def test_a_fixed_engine_no_longer_reproduces(
        self, tmp_path: Path, duckdb_reader: DuckDBReader, capsys: pytest.CaptureFixture[str]
    ) -> None:
        config = WorldConfig(seed=1)
        failing = replay(
            tmp_path / "w", (skip_validation_engine, second_engine), config, race_ops(), duckdb_reader=duckdb_reader
        )
        spec = ReproSpec(CORRECT_SPECS, config, "I5", failing.ops)
        directory = emit_repro(tmp_path / "repro", spec, failing)
        again = rerun(directory, tmp_path / "again")
        assert not [violation for violation in again.violations if violation.invariant == "I5"]
        assert main(directory, ["--keep"]) == 0
        output = capsys.readouterr().out
        assert "not reproduced" in output
        assert "warehouse kept at" in output

    def test_misuse(self, tmp_path: Path, run: Runner) -> None:
        passing = run([ops.append(1, 2)])
        spec = ReproSpec(CORRECT_SPECS, WorldConfig(seed=1), "I1", passing.ops)
        with pytest.raises(UsageError):
            emit_repro(tmp_path / "repro", spec, passing)
        with pytest.raises(UsageError):
            load_spec(tmp_path / "missing")


class TestRetention:
    def test_passing_warehouses_go_and_failures_are_capped(self, tmp_path: Path) -> None:
        retention = Retention(tmp_path / "failures", cap=3)
        assert retention.kept() == []
        passing = tmp_path / "pass"
        passing.mkdir()
        retention.passed(passing)
        assert not passing.exists()
        for index in range(5):
            warehouse = tmp_path / f"w{index}"
            warehouse.mkdir()
            (warehouse / "marker").write_text(str(index))
            kept = retention.failed(warehouse, f"engine/seed {index}")
            assert kept.is_dir()
            assert not warehouse.exists()
        names = [path.name for path in retention.kept()]
        assert names == ["000003-engine-seed-2", "000004-engine-seed-3", "000005-engine-seed-4"]
        assert (retention.kept()[-1] / "marker").read_text() == "4"


@pytest.mark.model
class TestCheck:
    def test_passing_check(self, tmp_path: Path) -> None:
        options = CheckOptions(
            CORRECT_SPECS,
            out_dir=tmp_path / "out",
            work_dir=tmp_path / "work",
            scale=2,
            steps_per_seed=8,
            target_file_size_bytes=4096,
            faults=True,
        )
        result = run_check(None, ["fragment-and-heal"], 2, options=options)
        (shown,) = result.scenario_documents().values()
        assert shown["target_file_size_bytes"] == 4096
        assert result.exit_code == 0
        assert result.failures == []
        assert [cell["status"] for cell in result.cells()] == ["pass", "pass"]
        assert result.cells()[1]["scenario"] == SEEDED_SCENARIO
        assert result.cells()[1]["seeds"] == 2
        matrix = result.matrix_document()
        assert [scenario["name"] for scenario in matrix["scenarios"]] == ["fragment-and-heal", SEEDED_SCENARIO]
        assert list(result.playbacks()) == [f"{result.engine}-fragment-and-heal"]
        assert result.scenario_documents()[f"{result.engine}-fragment-and-heal"]["frames"]
        assert list((tmp_path / "work").iterdir()) == []
        assert not (tmp_path / "out" / "failures").exists()

    def test_a_clean_scenario_that_missed_its_subject_is_not_a_pass(self, tmp_path: Path) -> None:
        options = CheckOptions(CORRECT_SPECS, out_dir=tmp_path / "out", work_dir=tmp_path / "work", scale=2)
        result = run_check(None, ["race-the-merge"], 0, options=options)
        (checked,) = result.scenarios
        scenario = checked.scenario
        assert scenario is not None
        assert checked.missing == []
        assert result.cells()[0]["subject"] == scenario.subject
        wanting = dataclasses.replace(scenario, needs=("compact:raced", "expire:removed-snapshot>=2"))
        result.scenarios = [dataclasses.replace(checked, scenario=wanting)]
        assert result.not_exercised == result.scenarios
        assert result.exit_code == 1
        (cell,) = result.cells()
        assert cell["status"] == "not_exercised"
        assert cell["missing"] == ["expire:removed-snapshot>=2"]
        assert "did not occur" in cell["reason"]
        validate_document(result.matrix_document(generated_at="2026-01-01T00:00:00Z"))

    def test_failing_check_keeps_evidence(self, tmp_path: Path) -> None:
        options = CheckOptions(
            WRONG_SPECS, out_dir=tmp_path / "out", work_dir=tmp_path / "work", scale=2, minimize_tests=10
        )
        result = run_check(None, ["race-the-merge"], 0, options=options)
        assert result.exit_code == 10
        (failure,) = result.failures
        assert failure.repro_dir is not None
        assert failure.repro_dir.parent == tmp_path / "out" / "repro"
        assert load_spec(failure.repro_dir).invariant == "I5"
        assert failure.kept_warehouse is not None
        assert failure.kept_warehouse.is_dir()
        (cell,) = result.cells()
        assert cell["status"] == "finding"
        assert cell["invariant"] == "I5"
        assert cell["finding_status"] == FINDING_PENDING
        assert cell["playback"] in result.playbacks()
        validate_document(result.matrix_document(generated_at="2026-01-01T00:00:00Z"))

    def test_engine_factory_argument_and_engine_tier(self, tmp_path: Path) -> None:
        options = CheckOptions(CORRECT_SPECS, out_dir=tmp_path / "out", scale=2)
        result = run_check(correct_engine, ["branch-and-tag"], 0, documents.Tier.ENGINE, options=options)
        assert result.exit_code == 0
        (cell,) = result.cells()
        assert cell["status"] == "not_run"
        assert cell["tier"] == "engine"
        validate_document(result.matrix_document())

    def test_misuse(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="'cloud' is not a valid Tier"):
            documents.Tier("cloud")
        with pytest.raises(UsageError):
            run_check(None, None, 0, options=CheckOptions((), out_dir=tmp_path))
        with pytest.raises(UsageError):
            run_check(None, ["nope"], 0, options=CheckOptions(CORRECT_SPECS, out_dir=tmp_path))

    def test_seeds_only(self, tmp_path: Path) -> None:
        options = CheckOptions(CORRECT_SPECS, out_dir=tmp_path / "out", steps_per_seed=5, profiles=("cdc",))
        result = run_check(None, [], 1, options=options)
        assert result.exit_code == 0
        assert [cell["scenario"] for cell in result.cells()] == [SEEDED_SCENARIO]
        empty = run_check(None, [], 0, options=options)
        assert empty.cells() == []
        assert empty.engine == result.engine


@pytest.mark.model
class TestSoak:
    def test_bounded_by_steps_and_resumable(self, tmp_path: Path) -> None:
        progress = tmp_path / "soak" / "progress.jsonl"
        config = SoakConfig(max_steps=20, max_seconds=600.0, steps_per_seed=8, workloads=("cdc", "mixed"))
        first = run_soak(ENGINES, config, tmp_path / "work", progress)
        assert first.stopped_by == "steps"
        assert first.violations == 0
        assert first.steps >= 20
        done = [record.seed for record in first.records]
        assert read_progress(progress) == list(first.records)
        with progress.open("a") as handle:
            handle.write('{"seed": 99, "torn')
        longer = SoakConfig(max_steps=first.steps + 5, max_seconds=600.0, steps_per_seed=8, workloads=("cdc", "mixed"))
        second = run_soak(ENGINES, longer, tmp_path / "work", progress)
        assert [record.seed for record in second.records][: len(done)] == done
        assert len(second.records) == len(done) + 1
        document = second.document(generated_at="2026-01-01T00:00:00Z")
        assert document["steps"] == second.steps
        assert document["seeds"] == len(second.records)
        assert document["workloads"] == ["cdc", "mixed"]
        assert document["steps_per_second"] > 0
        assert not (tmp_path / "work" / "seed-1").exists()

    def test_a_relative_work_directory_is_made_absolute(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The command's default is ``out/soak``; the store refuses a relative location."""
        monkeypatch.chdir(tmp_path)
        config = SoakConfig(max_steps=5, max_seconds=600.0, steps_per_seed=6, workloads=("cdc",))
        result = run_soak(ENGINES, config, Path("out") / "work", Path("out") / "progress.jsonl")
        assert result.violations == 0
        assert result.steps >= 5

    def test_bounded_by_time(self, tmp_path: Path) -> None:
        result = run_soak(ENGINES, SoakConfig(max_seconds=0.0), tmp_path / "work", tmp_path / "progress.jsonl")
        assert result.stopped_by == "time"
        assert result.records == ()
        assert result.document()["steps"] == 0

    def test_violation_stops_the_soak_and_keeps_the_warehouse(self, tmp_path: Path) -> None:
        engines = (flawed(deny_commit=True), flawed(deny_commit=True))
        config = SoakConfig(
            max_steps=400, steps_per_seed=40, workloads=("microbatch",), faults=False, stop_at_violation=True
        )
        result = run_soak(
            engines, config, tmp_path / "work", tmp_path / "progress.jsonl", failures_dir=tmp_path / "failures"
        )
        assert result.stopped_by == "interrupted"
        assert result.violations == 1
        assert result.records[-1].invariants == ("I8",)
        assert len(Retention(tmp_path / "failures").kept()) == 1
        assert SeedRecord.from_json(result.records[-1].to_json()) == result.records[-1]

    def test_a_soak_needs_a_workload(self, tmp_path: Path) -> None:
        with pytest.raises(UsageError):
            run_soak(ENGINES, SoakConfig(workloads=()), tmp_path, tmp_path / "p.jsonl")


class TestMachine:
    @pytest.mark.model
    def test_correct_engine_survives_the_machine(self) -> None:
        result = run_machine(ENGINES, MachineConfig(seed=7, max_examples=2, steps=10))
        assert result.failure is None
        assert result.examples >= 2

    @pytest.mark.slow
    def test_machine_finds_shrinks_and_repeats(self, run: Runner) -> None:
        engines = (flawed(deny_commit=True), flawed(deny_commit=True))
        config = MachineConfig(seed=7, max_examples=30, steps=20, faults=False)
        first = run_machine(engines, config)
        assert first.failure is not None
        assert "I8" in invariants_of(first.failure.violations)
        assert len(first.failure.ops) <= 6
        again = run(list(first.failure.ops), engines=engines)
        assert "I8" in invariants_of(again.violations)
        second = run_machine(engines, config)
        assert second.failure is not None
        assert [op.to_json() for op in first.failure.ops] == [op.to_json() for op in second.failure.ops]


class TestDocuments:
    def test_soak_document_validates(self) -> None:
        document = documents.soak_document(
            steps=120, seeds=4, violations=0, seconds=12.5, cores=2, workloads=["cdc"], stopped_by="steps"
        )
        assert document["steps_per_second"] == 9.6
        assert document["scenarios_per_second_per_core"] == 0.16
        assert "generated_at" not in document

    def test_cells(self) -> None:
        passing = documents.cell("e", "s", documents.CellStatus.PASS, "fine", seeds=3)
        assert passing["finding_status"] is None
        assert passing["seeds"] == 3
        finding = documents.cell("e", "s", documents.CellStatus.FINDING, "bad", invariant="I5", playback="e-s")
        assert finding["finding_status"] == FINDING_PENDING
        assert "seeds" not in finding
        matrix = documents.matrix_document(
            [{"name": "e", "version": "1"}], [{"name": "s", "title": "S"}], [passing, finding]
        )
        assert len(matrix["cells"]) == 2
