import argparse
import contextlib
import json
import os
import select
import signal
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, NoReturn

import pytest

from tidewater.cli import check, mutants, soak
from tidewater.cli.main import main
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION
from tidewater.harness import documents, soak_workers
from tidewater.harness.check import CheckOptions
from tidewater.harness.engine_check import EngineCell, EngineCheckOptions, EngineCheckResult
from tidewater.harness.invariants import Violation
from tidewater.harness.machine import MachineFailure, MachineResult
from tidewater.harness.mutants import (
    QUICK_SEEDS,
    STATUS_RAN,
    MutantOptions,
    MutantOutcome,
    MutantsResult,
    chosen_mutants,
)
from tidewater.harness.run import RunResult
from tidewater.harness.scenarios import scenario_named
from tidewater.harness.soak import STOPPED_BY_STEPS, STOPPED_BY_TIME, Part, SeedRecord, SoakConfig, SoakResult
from tidewater.harness.soak_workers import SoakBounds, SoakDirectories
from tidewater.harness.workloads import PROFILES
from tidewater.harness.world import EngineHandles
from tidewater.report.documents import dump_json
from tidewater.report.validate import validate_document


def test_engine_names() -> None:
    assert check.engine_names("all")[0] == "tidewater"
    assert check.engine_names("zamboni, pyiceberg") == ("zamboni", "pyiceberg")
    with pytest.raises(UsageError):
        check.engine_names("spark")
    with pytest.raises(UsageError):
        check.engine_names(",")


def test_model_tier_refuses_other_engines() -> None:
    assert main(["check", "--engine", "zamboni", "--tier", "model"]) == 2


@pytest.mark.model
def test_check_runs_a_scenario_against_the_reference_engine_and_publishes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "evidence"
    arguments = ["check", "--scenario", "fragment-and-heal", "--out", str(tmp_path / "out")]
    assert main([*arguments, "--evidence", str(evidence), "--publish"]) == 0
    output = capsys.readouterr().out
    assert "fragment-and-heal" in output
    assert "0 of 1 runs violated an invariant" in output
    text = (evidence / "scenarios" / "tidewater-fragment-and-heal.json").read_text(encoding="utf-8")
    document = json.loads(text)
    validate_document(document)
    assert document["frames"]
    assert text == dump_json(document), "published documents have one byte layout (docs/adr/0110)"


SHORT_SEED = 10
"""Steps of a seed. One of the default 60 takes 50 s of CPU. The commands are the same with a short one."""

LOSING_ENGINE = "tests.harness.engines:skip_validation_engine"
OTHER_ENGINE = "tests.harness.engines:second_engine"


@pytest.mark.model
def test_a_check_in_several_processes_prints_and_publishes_what_one_does(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check, "CheckOptions", partial(CheckOptions, steps_per_seed=4))
    told: list[tuple[str, dict[str, bytes]]] = []
    for workers in ("1", "2"):
        root = tmp_path / workers
        arguments = ["check", "--scenario", "race-the-merge", "--scenario", "fragment-and-heal", "--scale", "2"]
        arguments += ["--seeds", "3", "--faults", "--publish", "--workers", workers, "--out", str(root / "out")]
        assert main([*arguments, "--evidence", str(root / "evidence"), "--summary", str(root / "counts.json")]) == 0
        written = {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*.json")}
        told.append((capsys.readouterr().out.replace(str(root), ""), written))
    assert told[0] == told[1]
    assert len(told[0][1]) == 3
    seeds = [f"seed-{seed}-{sorted(PROFILES)[(seed - 1) % len(PROFILES)]}" for seed in range(1, 4)]
    names = [line.split(":")[0].strip() for line in told[0][0].splitlines()[1:6]]
    assert names == ["race-the-merge", "fragment-and-heal", *seeds]


@pytest.mark.model
def test_a_violation_in_another_process_is_reported_as_in_one(tmp_path: Path) -> None:
    told = []
    for workers in (1, 2):
        out = tmp_path / str(workers)
        options = CheckOptions(engine_specs=(LOSING_ENGINE, OTHER_ENGINE), out_dir=out, scale=1, minimize_tests=2)
        result = check.check_in_processes(options, ["fragment-and-heal", "race-the-merge"], 0, workers)
        assert result.exit_code == EXIT_INVARIANT_VIOLATION
        lines = [line.replace(str(out), "") for line in check.model_lines(result)]
        assert any("reproduction: /repro/" in line for line in lines)
        told.append((lines, result.matrix_document("2026-01-01T00:00:00Z"), result.playbacks()))
    assert told[0] == told[1]


def endless_engine(handles: EngineHandles) -> NoReturn:
    """Says that a run began, one byte for each, and never comes to its end."""
    del handles
    with Path(os.environ["RUNS_BEGUN"]).open("wb") as begun:
        begun.write(b"r")
    while True:
        signal.pause()


def dying_engine(handles: EngineHandles) -> NoReturn:
    """Ends its process with the exit code of a success."""
    del handles
    os._exit(0)


@pytest.mark.model
def test_a_worker_that_dies_is_never_a_check_that_passed(tmp_path: Path) -> None:
    options = CheckOptions(engine_specs=(f"{__name__}:dying_engine",), out_dir=tmp_path)
    with pytest.raises(EnvironmentProblemError, match="a worker process ended before its run did"):
        check.check_in_processes(options, (), 2, 2)


ENDLESS_CHECK = f"""
import signal, sys
from pathlib import Path
from tidewater.cli.check import check_in_processes
from tidewater.harness.check import CheckOptions
if __name__ == "__main__":
    # A script that starts the tests in the background makes them ignore SIGINT, and children inherit that.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    options = CheckOptions(engine_specs=("{__name__}:endless_engine",), out_dir=Path(sys.argv[1]))
    check_in_processes(options, (), seeds=6, workers=2)
"""


@pytest.mark.model
@pytest.mark.parametrize(("send", "sent"), [(os.killpg, signal.SIGINT), (os.kill, signal.SIGTERM)])
def test_a_signal_ends_a_check_in_several_processes(
    tmp_path: Path, send: Callable[[int, int], None], sent: signal.Signals
) -> None:
    """A terminal sends Ctrl-C to every process of the check, and ``kill`` a signal to the first alone."""
    begun = tmp_path / "begun"
    os.mkfifo(begun)
    check_of_six = subprocess.Popen(
        [sys.executable, "-c", ENDLESS_CHECK, str(tmp_path / "out")],
        env={**os.environ, "RUNS_BEGUN": str(begun)},
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        with begun.open("r+b", buffering=0) as runs:
            for _ in range(2):
                assert select.select([runs], [], [], 120)[0], "no run began"
                runs.read(1)
            send(check_of_six.pid, sent)
            # Every process of the check holds the pipe, so this waits for the last one.
            check_of_six.communicate(timeout=60)
            assert check_of_six.returncode == -sent
            # Two runs were under way. Four were waiting, and none of them may begin.
            assert not select.select([runs], [], [], 0)[0], "a run began after the signal"
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(check_of_six.pid, signal.SIGKILL)
        check_of_six.wait()


@pytest.mark.parametrize(
    "arguments", [["--workers", "0"], ["--seeds", "-1"], ["--tier", "engine", "--workers", "2"]], ids=" ".join
)
def test_a_check_refuses_numbers_it_cannot_use(arguments: list[str]) -> None:
    assert main(["check", *arguments]) == 2


def test_mutants_only_needs_no_publish() -> None:
    arguments = argparse.Namespace(only="B01", no_publish=False, searches=1, steps=10, workers=1, quick=False)
    with pytest.raises(UsageError, match="--no-publish"):
        mutants.options_from(arguments)
    arguments.no_publish = True
    assert mutants.options_from(arguments).only == ("B01",)
    arguments.only = None
    assert mutants.options_from(arguments).only is None
    assert main(["mutants", "--only", "B01"]) == 2


def test_soak_worker_configs_split_steps_and_seed_ranges() -> None:
    configs = soak_workers.worker_configs(SoakBounds(100, 5.0, 3))
    assert [config.max_steps for config in configs] == [34, 34, 34]
    assert [config.first_seed for config in configs] == [1, 10_000_001, 20_000_001]
    assert [config.steps_per_seed for config in configs] == [60, 60, 60], "the length harness-smoke runs too"
    with pytest.raises(UsageError):
        soak_workers.worker_configs(SoakBounds(100, 5.0, 0))


def test_soak_merged_document_uses_wall_time_and_totals() -> None:
    clean = SeedRecord(1, "append-heavy", 10, 1.0, ())
    violated = SeedRecord(2, "append-heavy", 5, 1.0, ("I5",))
    results = [
        SoakResult((clean,), STOPPED_BY_STEPS, ("append-heavy",), 1),
        SoakResult((violated,), STOPPED_BY_TIME, ("append-heavy",), 1),
    ]
    document = soak_workers.merged_document(tuple(results), 4.0, "2026-01-01T00:00:00Z")
    validate_document(document)
    assert (document["steps"], document["seeds"], document["violations"]) == (15, 2, 1)
    assert document["stopped_by"] == STOPPED_BY_TIME
    assert document["steps_per_second"] == 3.75
    all_steps = soak_workers.merged_document(tuple(results[:1]), 2.0, "2026-01-01T00:00:00Z")
    assert all_steps["stopped_by"] == STOPPED_BY_STEPS


@pytest.mark.model
def test_soak_runs_and_publishes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(soak_workers, "SoakConfig", partial(SoakConfig, steps_per_seed=SHORT_SEED))
    evidence = tmp_path / "evidence"
    arguments = ["soak", "--max-steps", "20", "--max-seconds", "600", "--out", str(tmp_path / "soak")]
    assert main([*arguments, "--evidence", str(evidence), "--publish"]) == 0
    text = (evidence / "soak.json").read_text(encoding="utf-8")
    document = json.loads(text)
    validate_document(document)
    assert text == dump_json(document)
    assert document["steps"] >= 20
    assert document["violations"] == 0
    assert "stopped by" in capsys.readouterr().out


@pytest.mark.model
def test_soak_with_two_workers_uses_separate_processes(tmp_path: Path) -> None:
    configs = [
        replace(config, steps_per_seed=SHORT_SEED) for config in soak_workers.worker_configs(SoakBounds(20, 600.0, 2))
    ]
    results = soak_workers.run_workers(configs, SoakDirectories(tmp_path, tmp_path / "failures"))
    assert len(results) == 2
    assert all(result.steps >= 10 and result.violations == 0 for result in results)
    assert {record.seed for record in results[1].records}.isdisjoint({record.seed for record in results[0].records})


def test_mutants_quick_set_pins_seeds_and_holds_no_mutant_with_a_decision() -> None:
    arguments = argparse.Namespace(only=None, no_publish=False, searches=20, steps=90, workers=2, quick=True)
    options = mutants.options_from(arguments)
    assert options.only == tuple(name for name, _seeds in QUICK_SEEDS)
    assert options.pinned == QUICK_SEEDS
    assert all(seeds and not chosen_mutants([name])[0].decision for name, seeds in QUICK_SEEDS)
    assert all(chosen_mutants([name])[0].required >= 1 for name in options.only or ())
    arguments.only = "B01"
    with pytest.raises(UsageError, match="--quick"):
        mutants.options_from(arguments)


def test_mutants_summary_names_what_fails_the_run() -> None:
    clean: dict[str, Any] = {
        "seed": 1,
        "detected": False,
        "invariant": None,
        "invariants": [],
        "steps": 3,
        "seconds": 0.1,
    }
    outcome = MutantOutcome(chosen_mutants(["B01"])[0], STATUS_RAN, [dict(clean)])
    result = MutantsResult(MutantOptions(searches=1), [outcome], [dict(clean)], 2.0)
    line = mutants.summary_line(result)
    assert "below the required minimum (exit 1): B01" in line
    assert "control searches with a violation (exit 10): 0" in line
    assert result.exit_code == 1


def test_counts_say_what_ran_and_what_did_not() -> None:
    scenario = scenario_named("race-the-merge")
    cells = [
        EngineCell("a", scenario, documents.CellStatus.PASS, ""),
        EngineCell("b", scenario, documents.CellStatus.NOT_RUN, ""),
    ]
    result = EngineCheckResult(EngineCheckOptions(engines=("a", "b")), cells)
    assert check.engine_summary(result) == {"cells run": 1, "cells not run": 1}
    run, absent = chosen_mutants(["B01", "B13"])
    ran = MutantOutcome(run, STATUS_RAN, [{}, {}])
    counted = mutants.counts(MutantsResult(MutantOptions(), [ran, MutantOutcome(absent, "not_applicable")], [], 0.0))
    assert counted == {"searches": 2, "mutants run": 1, "mutants not run": 1}


def test_a_soak_counts_only_the_steps_that_are_new(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    counts, progress = tmp_path / "counts.json", tmp_path / "soak" / "worker-0" / "progress.jsonl"
    part = Part(soak_workers.code_version(), 1, 7)
    records = [SeedRecord(seed, "cdc", 40, 1.0, (), part, float(seed)) for seed in (1, 2)]
    lines = [json.dumps(record.to_json()) + "\n" for record in records]
    progress.parent.mkdir(parents=True)
    progress.write_text(lines[0], encoding="utf-8")
    bounds = ["--max-steps", "40", "--out", str(tmp_path / "soak"), "--summary", str(counts)]
    assert main(["soak", *bounds]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"new steps": 0}

    def another_seed(*_arguments: object) -> soak_workers.WorkersResult:
        progress.write_text("".join(lines), encoding="utf-8")
        return soak_workers.WorkersResult((SoakResult(tuple(records), STOPPED_BY_STEPS, ("cdc",), 1),), 1.0)

    monkeypatch.setattr(soak, "run_bounded", another_seed)
    assert main(["soak", *bounds]) == 0
    assert json.loads(counts.read_text(encoding="utf-8")) == {"new steps": 40}


def test_a_soak_without_a_new_step_leaves_the_published_result(tmp_path: Path) -> None:
    """The progress of an earlier soak already reaches the bound: its totals are no result of this run."""
    progress, published = tmp_path / "soak" / "worker-0" / "progress.jsonl", tmp_path / "evidence" / "soak.json"
    progress.parent.mkdir(parents=True)
    progress.write_text(json.dumps(SeedRecord(1, "cdc", 40, 1.0, ()).to_json()) + "\n", encoding="utf-8")
    published.parent.mkdir()
    published.write_text("the result of the earlier soak", encoding="utf-8")
    bounds = ["--max-steps", "40", "--out", str(tmp_path / "soak"), "--evidence", str(published.parent)]
    main(["soak", *bounds, "--publish"])
    assert published.read_text(encoding="utf-8") == "the result of the earlier soak"


def progress_of(out: Path, worker: int, *records: SeedRecord) -> Path:
    path = out / f"worker-{worker}" / "progress.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps(record.to_json()) + "\n" for record in records), encoding="utf-8")
    return path


def test_a_soak_says_why_it_publishes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    part = Part(soak_workers.code_version(), 1, 7)
    progress_of(tmp_path / "soak", 0, SeedRecord(1, "cdc", 40, 1.0, (), part, 1.5))
    arguments = ["--max-steps", "40", "--out", str(tmp_path / "soak"), "--evidence", str(tmp_path / "evidence")]
    assert main(["soak", *arguments, "--publish"]) == 0
    assert "published nothing: no new step" in capsys.readouterr().out
    assert not (tmp_path / "evidence").exists()


def test_a_resumed_soak_counts_the_time_of_a_part_that_was_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The killed part left no result, only its finished seeds and a torn line."""

    def one_seed(_engines: object, _config: SoakConfig, seed: int, *_where: object) -> SeedRecord:
        return SeedRecord(seed, "cdc", 40, 0.0, ())

    monkeypatch.setattr("tidewater.harness.soak._one_seed", one_seed)
    killed = Part(soak_workers.code_version(), 1, 7)
    finished = [SeedRecord(1, "cdc", 40, 30.0, (), killed, 31.0), SeedRecord(2, "cdc", 40, 60.0, (), killed, 92.0)]
    with progress_of(tmp_path / "soak", 0, *finished).open("a", encoding="utf-8") as handle:
        handle.write('{"seed": 3, "wor')
    counts = tmp_path / "counts.json"
    where = ["--out", str(tmp_path / "soak"), "--evidence", str(tmp_path), "--summary", str(counts), "--publish"]
    for steps in (120, 160):
        assert main(["soak", "--max-steps", str(steps), "--max-seconds", "600", *where]) == 0
        document = json.loads((tmp_path / "soak.json").read_text(encoding="utf-8"))
        assert (document["steps"], document["seeds"]) == (steps, steps // 40)
        assert 92.0 < document["seconds"] < 152.0
        assert document["steps_per_second"] < 2
        assert json.loads(counts.read_text(encoding="utf-8")) == {"new steps": 40}


def test_the_time_of_a_soak_is_no_sum_over_its_workers() -> None:
    first, second = Part("code", 2, 7), Part("code", 2, 8)
    results = [
        SoakResult(tuple(SeedRecord(1, "cdc", 40, 1.0, (), *at) for at in ends), STOPPED_BY_STEPS, ("cdc",), 1)
        for ends in ([(first, 50.0), (first, 100.0), (second, 20.0)], [(first, 90.0), (second, 30.0)])
    ]
    assert soak_workers.elapsed_seconds(results) == 130.0


@pytest.mark.parametrize(
    ("part", "reason"),
    [
        (None, "do not say on which code"),
        (Part("other", 1, 7), "another version of the code"),
        (Part("", 3, 7), "3 worker(s)"),
    ],
    ids=["written before the field", "other code", "other number of workers"],
)
def test_a_soak_does_not_go_on_from_progress_it_cannot_add_to(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], part: Part | None, reason: str
) -> None:
    if part and not part.code:
        part = Part(soak_workers.code_version(), part.workers, part.started_ns)
    good = SeedRecord(1, "cdc", 40, 1.0, (), Part(soak_workers.code_version(), 1, 7), 1.0)
    progress_of(tmp_path / "soak", 0, good)
    path = progress_of(tmp_path / "soak", 2, SeedRecord(2, "cdc", 40, 1.0, (), part, 1.0))
    before = path.read_text(encoding="utf-8")
    arguments = ["--max-steps", "400", "--out", str(tmp_path / "soak"), "--evidence", str(tmp_path / "evidence")]
    assert main(["soak", *arguments, "--publish"]) == 2
    printed = capsys.readouterr().err
    assert reason in printed
    assert "--out" in printed
    assert path.read_text(encoding="utf-8") == before
    assert not (tmp_path / "evidence").exists()


@pytest.mark.model
def test_check_runs_the_state_machine_when_asked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["check", "--scenario", "race-the-merge", "--scale", "2", "--machine", "1", "--out", str(tmp_path)]
    summary = tmp_path / "counts" / "smoke.json"
    assert main([*arguments, "--summary", str(summary)]) == 0
    assert json.loads(summary.read_text(encoding="utf-8")) == {
        "runs": 1,
        "scenarios": 1,
        "seeded schedules": 0,
        "runs with a violation": 0,
    }
    printed = capsys.readouterr().out
    assert "race-the-merge:" in printed
    assert "state machine: " in printed
    assert "pass" in printed.splitlines()[-1]


def test_check_lines_name_what_is_not_a_pass() -> None:
    scenario = scenario_named("ambiguous-commit")
    cells = [
        EngineCell("engine-x", scenario, documents.CellStatus.OBSERVED, "seen once"),
        EngineCell("engine-x", scenario, documents.CellStatus.NOT_EXERCISED, "nothing happened"),
        EngineCell("engine-x", scenario, documents.CellStatus.PASS, "fine"),
    ]
    lines = check.engine_lines(EngineCheckResult(EngineCheckOptions(engines=("engine-x",)), cells))
    assert lines[-3:] == [
        "0 of 3 cells are findings",
        "1 of 3 cells are observed, which is not a pass",
        "1 of 3 cells are not_exercised, which is not a pass",
    ]
    failure = MachineFailure((), (Violation("I1", 3, "rows differ"),))
    assert check.machine_lines(MachineResult(4, failure)) == [
        "  state machine: VIOLATION I1: rows differ",
        "    0 operation(s) after shrinking",
    ]


def test_a_finding_in_another_engine_fails_the_gate_only_without_the_flag() -> None:
    scenario = scenario_named("ambiguous-commit")
    other = EngineCheckResult(
        EngineCheckOptions(engines=("engine-x",)),
        [EngineCell("engine-x", scenario, documents.CellStatus.FINDING, "I1")],
    )
    own = EngineCheckResult(
        EngineCheckOptions(engines=("tidewater",)),
        [EngineCell("tidewater", scenario, documents.CellStatus.FINDING, "I1")],
    )
    assert other.gate_exit_code(reference_only=False) == 10
    assert other.gate_exit_code(reference_only=True) == 0
    assert own.gate_exit_code(reference_only=True) == 10


def test_check_lines_withhold_the_details_of_a_pending_violation() -> None:
    scenario = scenario_named("race-the-merge")
    told = ("step 3: I9 was not applied",)
    seen = RunResult(Path(), 1, "engine-x", "1", (), (), (), (), None, observations=told)
    cells = [
        EngineCell("engine-x", scenario, documents.CellStatus.FINDING, "rows came back", seen),
        EngineCell("tidewater", scenario, documents.CellStatus.FINDING, "our own defect", seen),
    ]
    lines = check.engine_lines(EngineCheckResult(EngineCheckOptions(engines=("engine-x", "tidewater")), cells))
    assert lines[:3] == [
        "  engine-x / race-the-merge: finding (report pending)",
        "  tidewater / race-the-merge: finding (our own defect)",
        "    note: step 3: I9 was not applied",
    ]


def test_an_engine_run_keeps_the_details_of_a_pending_violation_out_of_its_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scenario = scenario_named("race-the-merge")
    cell = EngineCell("zamboni", scenario, documents.CellStatus.FINDING, "invented details", invariant="I1")
    result = EngineCheckResult(EngineCheckOptions(engines=("zamboni",)), [cell])
    monkeypatch.setattr(check, "run_engine_check", lambda _options: result)
    records, evidence = tmp_path / "records", tmp_path / "evidence"
    arguments = ["check", "--engine", "zamboni", "--tier", "engine", "--disclosures", str(records)]
    for extra in ([], ["--publish", "--evidence", str(evidence)]):
        assert main([*arguments, *extra]) == 10
        printed = capsys.readouterr().out
        assert "invented details" not in printed
        assert f"details of pending violations are under {records}" in printed
    assert "invented details" not in (evidence / "matrix.json").read_text(encoding="utf-8")
    kept = [json.loads(path.read_text(encoding="utf-8")) for path in (records / "zamboni-race-the-merge").iterdir()]
    assert ["invented details" in record["cells"][0]["reason"] for record in kept] == [True, True]
    # Only the record of the published run says which matrix it belongs to.
    written = json.loads((evidence / "matrix.json").read_text(encoding="utf-8"))["generated_at"]
    assert {record["generated_at"] for record in kept} == {None, written}
