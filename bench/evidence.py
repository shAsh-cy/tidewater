"""Writing ``evidence/benchmarks.json`` and ``evidence/cost.json`` from suite outputs.

A suite replaces only its own part of a document. Results of suites that did not run this
time stay as they were, so one suite can be repeated without running the others.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from bench.costdoc import prediction_errors
from bench.suite import SuiteOutput
from tidewater.meter.cost import CostModel
from tidewater.meter.prices import load_price_tables
from tidewater.report import SCHEMA_VERSION
from tidewater.report.documents import dump_json
from tidewater.report.validate import validate_document

BENCHMARKS_FILE = "benchmarks.json"
COST_FILE = "cost.json"
RESULT_ORDER = ("rewrite", "plan", "orphans", "memory")


def _existing(path: Path, kind: str) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document if document.get("kind") == kind else None


def _suite_rank(result: Mapping[str, Any]) -> int:
    suite = str(result["suite"])
    return RESULT_ORDER.index(suite) if suite in RESULT_ORDER else len(RESULT_ORDER)


def merge_results(old: Sequence[Mapping[str, Any]], new: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Results of the suites in ``new`` replace the old results of those suites."""
    replaced = {str(result["suite"]) for result in new}
    kept = [dict(result) for result in old if str(result["suite"]) not in replaced]
    return sorted([*kept, *(dict(result) for result in new)], key=_suite_rank)


def merge_operations(old: Sequence[Mapping[str, Any]], new: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Operations of the tiers in ``new`` replace the old operations of those tiers."""
    replaced = {str(operation.get("tier")) for operation in new}
    kept = [dict(operation) for operation in old if str(operation.get("tier")) not in replaced]
    return sorted(
        [*kept, *(dict(operation) for operation in new)], key=lambda op: (op.get("tier") != "model", op["id"])
    )


def benchmarks_document(
    previous: Mapping[str, Any] | None,
    outputs: Sequence[SuiteOutput],
    machine: Mapping[str, Any],
    runs: int,
    generated_at: str,
) -> dict[str, Any]:
    results = [result for output in outputs for result in output.results]
    engines = next((output.engines for output in outputs if output.engines is not None), None)
    old = previous or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "benchmarks",
        "generated_at": generated_at,
        "machine": dict(machine),
        "runs": runs,
        "results": merge_results(old.get("results", []), results),
        "engines": engines if engines is not None else list(old.get("engines", [])),
    }


def cost_document(
    previous: Mapping[str, Any] | None, outputs: Sequence[SuiteOutput], generated_at: str
) -> dict[str, Any]:
    old = previous or {}
    coefficients: dict[str, Any] = dict(old.get("coefficients") or CostModel().to_coefficients())
    for output in outputs:
        coefficients.update(output.coefficients)
    operations = merge_operations(
        old.get("operations", []), [operation for output in outputs for operation in output.operations]
    )
    tables = load_price_tables()
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "cost",
        "generated_at": generated_at,
        "price_tables": [tables[name].to_report() for name in sorted(tables)],
        "operations": operations,
        "coefficients": coefficients,
        "prediction_error": prediction_errors(operations),
    }


def write_evidence(
    evidence_dir: Path,
    outputs: Sequence[SuiteOutput],
    machine: Mapping[str, Any],
    runs: int,
    generated_at: str,
) -> list[Path]:
    """Merge the outputs into both documents, validate them and write them. Returns the paths."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    benchmarks_path = evidence_dir / BENCHMARKS_FILE
    cost_path = evidence_dir / COST_FILE
    benchmarks = benchmarks_document(_existing(benchmarks_path, "benchmarks"), outputs, machine, runs, generated_at)
    cost = cost_document(_existing(cost_path, "cost"), outputs, generated_at)
    validate_document(benchmarks)
    validate_document(cost)
    benchmarks_path.write_text(dump_json(benchmarks), encoding="utf-8")
    cost_path.write_text(dump_json(cost), encoding="utf-8")
    return [benchmarks_path, cost_path]
