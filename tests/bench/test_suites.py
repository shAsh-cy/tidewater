"""The suites end to end: a quick model-tier pass in the normal run, the full sizes when asked."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bench.__main__ import ALL_SUITES, main
from bench.calibrate import LayoutPoint, coefficients, fit_points, scans_per_layout
from bench.metadata import PinnedCatalog
from bench.model import Layout, ModelEnv, day_of
from bench.rewrite import BenchmarkFailedError, floor_copy_seconds
from bench.runner import MODEL_SUITES, run_suites
from bench.suite import Options

from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import UsageError
from tidewater.report.budget import RAW_FILE_BUDGET_BYTES, measure_budget
from tidewater.report.documents import load_evidence
from tidewater.stack.config import BinariesMissingError, find_binaries

MODEL_RESULT_IDS = [
    "rewrite.no_deletes",
    "rewrite.requests_no_deletes",
    "rewrite.with_deletes",
    "rewrite.requests_with_deletes",
    "plan.time",
    "orphans.scan",
    "memory.rewrite_over_baseline",
    "memory.baseline_rss",
    "memory.rewrite_rss",
]
STAGES = {"plan", "read", "decode_delete_encode", "upload", "validate", "manifest_write", "commit", "cleanup"}


def check_model_evidence(evidence_dir: Path) -> None:
    evidence = load_evidence(evidence_dir)
    benchmarks, cost = evidence.get("benchmarks"), evidence.get("cost")
    assert benchmarks is not None
    assert cost is not None
    results = {result["id"]: result for result in benchmarks["results"]}
    assert list(results) == MODEL_RESULT_IDS
    for name in ("rewrite.no_deletes", "rewrite.with_deletes"):
        assert set(results[name]["stages"]) == STAGES
        assert results[name]["floor"]["median"] > 0
        assert results[name]["stat"]["median"] > 0
    assert results["rewrite.no_deletes"]["target_ratio"] == 1.3
    assert results["rewrite.with_deletes"]["target_ratio"] is None
    assert results["rewrite.with_deletes"]["met"] is None
    assert results["rewrite.requests_no_deletes"]["ratio_to_floor"] >= 1.0
    assert results["plan.time"]["target_ratio"] == 1.5
    assert results["orphans.scan"]["target_ratio"] == 1.3
    assert results["memory.baseline_rss"]["stat"]["median"] > 10
    assert results["memory.rewrite_rss"]["stat"]["median"] >= results["memory.baseline_rss"]["stat"]["min"] * 0.5
    assert [op["id"] for op in cost["operations"]] == [
        "model.compact",
        "model.dangling",
        "model.expire",
        "model.orphans",
    ]
    for operation in cost["operations"]:
        assert operation["tier"] == "model"
        measured, minimum = operation["measured"], operation["minimum"]
        assert measured["class_a"] + measured["class_b"] >= minimum["class_a"] + minimum["class_b"] > 0
    compact = cost["operations"][0]
    assert compact["payback_reads"] > 0
    assert compact["measured"]["bytes_written"] > 0
    assert cost["operations"][2]["measured"]["free_ops"] > 0
    assert "one thread" in cost["coefficients"]["note"]
    assert set(cost["prediction_error"]) == {
        "class_a_median_abs_pct",
        "class_b_median_abs_pct",
        "bytes_written_median_abs_pct",
    }
    assert sorted(header["suite"] for header in evidence.raw_headers) == sorted(MODEL_SUITES)
    assert all(len(header["load_average"]) == 3 for header in evidence.raw_headers)
    budget = measure_budget(evidence_dir)
    assert budget.ok
    raw_sizes = [size for name, size in budget.files if name.startswith("raw/")]
    assert len(raw_sizes) == len(MODEL_SUITES)
    assert max(raw_sizes) <= RAW_FILE_BUDGET_BYTES


@pytest.mark.model
def test_quick_model_suites_publish_valid_evidence(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    evidence_dir = tmp_path / "evidence"
    options = Options(runs=1, quick=True, work_dir=tmp_path / "work")
    done = run_suites(list(MODEL_SUITES), MODEL_SUITES, options, evidence_dir, ManualClock())
    assert [run.name for run in done] == list(MODEL_SUITES)
    assert list((tmp_path / "work").iterdir()) == []
    check_model_evidence(evidence_dir)

    assert main(["report", "--evidence", str(evidence_dir), "--no-docs"]) == 0
    printed = capsys.readouterr().out
    assert "not generated: matrix.json, mutants.json, soak.json" in printed
    assert "evidence size:" in printed
    summary = json.loads((evidence_dir / "summary.json").read_text())
    by_id = {metric["id"]: metric for metric in summary["metrics"]}
    assert by_id["compaction_vs_floor"]["value"] > 0
    assert by_id["seeds_explored"]["value"] is None
    bundle = json.loads((evidence_dir / "bundle.json").read_text())
    assert bundle["benchmarks"]["results"][0]["id"] == "rewrite.no_deletes"


@pytest.mark.model
def test_one_suite_through_the_command_line_and_docs_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    doc = tmp_path / "docs" / "COST_MODEL.md"
    doc.write_text("<!-- generated:cost-operations -->\n<!-- /generated:cost-operations -->\n")
    assert main(["cost", "--quick", "--work-dir", str(tmp_path / "work")]) == 0
    printed = capsys.readouterr().out
    assert "cost: " in printed
    assert "total: " in printed
    assert "refreshed docs/COST_MODEL.md" in printed
    assert "| `model.compact` | Compaction of every partition | model |" in doc.read_text()
    assert (tmp_path / "evidence" / "raw" / "cost.jsonl.gz").is_file()


def test_unknown_suites_and_failures_are_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    options = Options(runs=1, quick=True, work_dir=tmp_path / "work")
    with pytest.raises(UsageError, match="unknown suite"):
        run_suites(["nope"], MODEL_SUITES, options, tmp_path / "evidence", ManualClock())
    with pytest.raises(UsageError, match="unknown suite"):
        run_suites([], MODEL_SUITES, options, tmp_path / "evidence", ManualClock())
    (tmp_path / "evidence").mkdir()
    (tmp_path / "evidence" / "soak.json").write_text("{broken")
    assert main(["report", "--evidence", str(tmp_path / "evidence"), "--no-docs"]) == 1
    assert "bench failed: UsageError" in capsys.readouterr().err
    assert list(ALL_SUITES) == [*MODEL_SUITES, "engines"]


def test_model_tables_have_the_layout_asked_for(tmp_path: Path) -> None:
    layout = Layout(partitions=2, files_per_partition=5, rows_per_file=40, delete_every=4, files_per_commit=2)
    assert layout.data_files == 10
    with ModelEnv(tmp_path / "w") as env:
        identifier = env.build("t", layout)
        view = env.view(identifier)
        assert len(view.data_files) == 10
        assert len(view.delete_files) == 2
        assert sum(file.record_count for file in view.data_files) == 400
        assert sum(file.record_count for file in view.delete_files) == 100
        assert sorted({file.partition_path for file in view.data_files}) == ["ts_day=2026-11-01", "ts_day=2026-11-02"]
        assert len(view.manifests) == 8
        orphans = env.add_orphans(identifier, 2)
        assert all(env.virtual.exists(path) for path in orphans)
        seconds = floor_copy_seconds([file.path for file in view.data_files], tmp_path / "floor.parquet")
        assert seconds > 0
        assert (tmp_path / "floor.parquet").stat().st_size > 0
        pinned = PinnedCatalog(env.state(identifier), {"db.t": "x"})
        assert pinned.load("anything") is pinned.state
        assert pinned.table_locations() == {"db.t": "x"}
        with pytest.raises(UsageError, match="read-only"):
            pinned.commit(identifier, (), ())
    with ModelEnv(tmp_path / "w", create=False) as again:
        assert len(again.view(identifier).data_files) == 10


def test_rows_are_a_function_of_their_key(tmp_path: Path) -> None:
    with ModelEnv(tmp_path / "a") as one, ModelEnv(tmp_path / "b", seed=3) as two:
        assert one.rows(day_of(0), 10, 50).equals(two.rows(day_of(0), 10, 50))
        assert one.rows(day_of(0), 10, 50).column("k").to_pylist() == list(range(10, 60))


def test_calibration_fit_and_note() -> None:
    mib = 1024 * 1024
    points = [
        LayoutPoint(files, rows, megabytes * mib, 1.0 + 0.25 * files + 2.0 * megabytes)
        for files, rows, megabytes in [(1, 100, 1), (8, 100, 1), (1, 400, 4), (8, 400, 4), (4, 200, 2)]
    ]
    fit = fit_points(points)
    found = coefficients(points, fit, runs=5)
    assert found["per_file_open_ms"] == pytest.approx(0.25)
    assert found["per_mb_scan_ms"] == pytest.approx(2.0)
    assert found["fit_r2"] == pytest.approx(1.0)
    assert found["avg_row_bytes"] == pytest.approx(12 * mib / 1200)
    assert "median of 11 scans per layout" in str(found["note"])
    assert "fixed term 1.000 ms" in str(found["note"])
    assert scans_per_layout(1) == 3


def test_benchmark_failure_is_an_environment_problem() -> None:
    assert issubclass(BenchmarkFailedError, Exception)
    with pytest.raises(BenchmarkFailedError):
        raise BenchmarkFailedError("x")


@pytest.mark.slow
def test_full_model_suites_once(tmp_path: Path) -> None:
    evidence_dir = tmp_path / "evidence"
    assert main(["rewrite", "--runs", "1", "--evidence", str(evidence_dir), "--no-docs"]) == 0
    for suite in ("plan", "orphans", "memory", "calibrate", "cost"):
        assert main([suite, "--runs", "1", "--evidence", str(evidence_dir), "--no-docs"]) == 0
    check_model_evidence(evidence_dir)


@pytest.mark.engine
def test_full_engine_comparison_once(tmp_path: Path) -> None:
    try:
        find_binaries()
    except BinariesMissingError as exc:
        pytest.skip(f"stack binaries not installed: {', '.join(exc.missing)}")
    evidence_dir = tmp_path / "evidence"
    assert main(["engines", "--runs", "1", "--evidence", str(evidence_dir), "--no-docs"]) == 0
    benchmarks = load_evidence(evidence_dir).get("benchmarks")
    assert benchmarks is not None
    by_name = {row["engine"]: row for row in benchmarks["engines"]}
    assert by_name["tidewater"]["status"] == "ran"
    assert by_name["none"]["data_files_before"] >= 100
