from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from bench.costdoc import OperationEntry, combined_payback, predicted_requests, prediction_errors
from bench.evidence import benchmarks_document, cost_document, merge_operations, merge_results, write_evidence
from bench.suite import SuiteOutput, bench_result

from tidewater.core.plan import Action, CostEstimate
from tidewater.core.types import OpKind
from tidewater.meter.meter import Requests
from tidewater.report.validate import validate_document

MACHINE = {"cpu": "c", "cores": 2, "memory_gb": 1.0, "disk": "d", "os": "o"}


def action(dollars: float, payback: float | None, **counts: int) -> Action:
    cost = CostEstimate(
        class_a=counts.get("class_a", 0),
        class_b=counts.get("class_b", 0),
        free_ops=counts.get("free_ops", 0),
        bytes_read=counts.get("bytes_read", 0),
        bytes_written=counts.get("bytes_written", 0),
        dollars={"r2": dollars},
        payback_reads=payback,
    )
    return Action(id="a", op=OpKind.COMPACT, partition_path=None, inputs=(), cost=cost)


def entry(tier: str, name: str, predicted: Requests, measured: Requests) -> dict[str, Any]:
    return OperationEntry(
        id=f"{tier}.{name}",
        label=name,
        op=name,
        scenario="s",
        tier=tier,
        predicted=predicted,
        measured=measured,
        minimum=None,
        payback_reads=None,
    ).to_dict()


def test_predicted_requests_sum_over_actions() -> None:
    actions = [
        action(1.0, 2.0, class_a=1, class_b=10, bytes_read=100, bytes_written=50),
        action(1.0, None, class_a=2, class_b=5, free_ops=3, bytes_read=1, bytes_written=2),
    ]
    assert predicted_requests(actions) == Requests(3, 15, 3, 101, 52)
    assert predicted_requests([]) == Requests()


def test_combined_payback_is_total_cost_over_total_saving() -> None:
    assert combined_payback([action(4.0, 2.0), action(6.0, 3.0)], "r2") == pytest.approx(10.0 / 4.0)
    assert combined_payback([action(4.0, 2.0), action(4.0, None)], "r2") == pytest.approx(4.0)
    assert combined_payback([action(4.0, None)], "r2") is None
    assert combined_payback([], "r2") is None
    assert combined_payback([action(4.0, 2.0)], "other") is None


def test_prediction_errors_are_medians_of_absolute_percent_errors() -> None:
    operations = [
        entry("model", "a", Requests(8, 50, 0, 0, 90), Requests(10, 100, 0, 0, 100)),
        entry("model", "b", Requests(13, 100, 0, 0, 100), Requests(10, 100, 0, 0, 100)),
        entry("model", "c", Requests(1, 100, 0, 0, 5), Requests(0, 100, 0, 0, 0)),
    ]
    errors = prediction_errors(operations)
    assert errors == {
        "class_a_median_abs_pct": pytest.approx(25.0),
        "class_b_median_abs_pct": pytest.approx(0.0),
        "bytes_written_median_abs_pct": pytest.approx(5.0),
    }
    assert prediction_errors([]) == {}
    undefined = prediction_errors([entry("model", "c", Requests(1, 1, 0, 0, 1), Requests(0, 1, 0, 0, 0))])
    assert undefined == {"class_b_median_abs_pct": 0.0}


def test_merge_results_replaces_only_the_suites_that_ran() -> None:
    old = [bench_result("plan.time", "old plan", "s", [1.0]), bench_result("rewrite.a", "old rewrite", "s", [1.0])]
    new = [bench_result("rewrite.b", "new rewrite", "s", [2.0]), bench_result("memory.x", "memory", "MiB", [2.0])]
    merged = merge_results(old, new)
    assert [result["id"] for result in merged] == ["rewrite.b", "plan.time", "memory.x"]
    assert [result["id"] for result in merge_results(old, [])] == ["rewrite.a", "plan.time"]
    unknown = merge_results([], [bench_result("extra.x", "x", "s", [1.0]), bench_result("plan.time", "p", "s", [1.0])])
    assert [result["id"] for result in unknown] == ["plan.time", "extra.x"]


def test_merge_operations_replaces_by_tier() -> None:
    nothing = Requests()
    old = [entry("model", "compact", nothing, nothing), entry("engine", "compact", nothing, nothing)]
    new = [entry("model", "expire", nothing, nothing)]
    assert [op["id"] for op in merge_operations(old, new)] == ["model.expire", "engine.compact"]
    assert [op["id"] for op in merge_operations(old, [])] == ["model.compact", "engine.compact"]


def test_documents_validate_and_keep_what_did_not_run(tmp_path: Path) -> None:
    first = SuiteOutput(
        results=[bench_result("rewrite.no_deletes", "r", "s", [1.3], floor=[1.0], target_ratio=1.3)],
        operations=[entry("model", "compact", Requests(1, 2, 0, 3, 4), Requests(1, 4, 0, 3, 4))],
        coefficients={"per_file_open_ms": 0.5, "fit_r2": 0.9, "note": "fitted"},
    )
    paths = write_evidence(tmp_path / "evidence", [first], MACHINE, 5, "2026-12-04T10:00:00Z")
    assert [path.name for path in paths] == ["benchmarks.json", "cost.json"]
    benchmarks, cost = (json.loads(path.read_text()) for path in paths)
    validate_document(benchmarks)
    validate_document(cost)
    assert benchmarks["engines"] == []
    assert [table["id"] for table in cost["price_tables"]] == ["r2", "s3"]
    assert cost["coefficients"]["per_file_open_ms"] == 0.5
    assert cost["coefficients"]["requests_per_file_read"] == 1.0
    assert cost["prediction_error"] == {
        "class_a_median_abs_pct": 0.0,
        "class_b_median_abs_pct": 50.0,
        "bytes_written_median_abs_pct": 0.0,
    }

    second = SuiteOutput(
        engines=[{"engine": "spark", "status": "not_run", "reason": "absent"}],
        operations=[entry("engine", "compact", Requests(1, 2, 0, 0, 0), Requests(1, 2, 0, 0, 0))],
        coefficients={"requests_per_file_read": 2.0},
    )
    write_evidence(tmp_path / "evidence", [second], MACHINE, 1, "2026-12-04T11:00:00Z")
    benchmarks, cost = (json.loads(path.read_text()) for path in paths)
    assert [result["id"] for result in benchmarks["results"]] == ["rewrite.no_deletes"]
    assert benchmarks["engines"] == [{"engine": "spark", "status": "not_run", "reason": "absent"}]
    assert (benchmarks["runs"], benchmarks["generated_at"]) == (1, "2026-12-04T11:00:00Z")
    assert [op["id"] for op in cost["operations"]] == ["model.compact", "engine.compact"]
    assert cost["coefficients"]["requests_per_file_read"] == 2.0
    assert cost["coefficients"]["note"] == "fitted"
    assert cost["prediction_error"]["class_b_median_abs_pct"] == 25.0


def test_a_file_of_another_kind_is_not_merged(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    root.mkdir()
    (root / "benchmarks.json").write_text(json.dumps({"kind": "soak", "results": ["stale"]}))
    write_evidence(root, [SuiteOutput()], MACHINE, 1, "t")
    assert json.loads((root / "benchmarks.json").read_text())["results"] == []


def test_first_documents_start_from_the_default_coefficients() -> None:
    cost = cost_document(None, [SuiteOutput()], "t")
    validate_document(cost)
    assert cost["coefficients"]["note"] == "defaults; not calibrated"
    assert cost["operations"] == []
    benchmarks = benchmarks_document(None, [SuiteOutput()], MACHINE, 5, "t")
    validate_document(benchmarks)
    assert (benchmarks["results"], benchmarks["engines"]) == ([], [])
