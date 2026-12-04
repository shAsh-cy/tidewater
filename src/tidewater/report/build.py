"""The evidence bundle builder: ``summary.json`` and ``bundle.json`` from what exists.

Every metric names the generated file it was read from. When that file does not exist the
metric's value is null, which readers show as "not generated"; nothing is estimated.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tidewater
from tidewater.core.protocols import Clock
from tidewater.report import SCHEMA_VERSION
from tidewater.report.documents import (
    SINGLE_DOCUMENTS,
    SUMMARY_FILE,
    Document,
    Evidence,
    dump_json,
    load_evidence,
)
from tidewater.report.validate import validate_document

BUNDLE_FILE = "bundle.json"
HEADLINE_RESULT_ID = "rewrite.no_deletes"
"""The benchmark result whose ratio to the floor is the summary's compaction figure."""

Reading = tuple[float | None, float | None]
"""A metric's value and, for counts out of a total, the total."""


@dataclass(frozen=True, slots=True)
class BuildResult:
    """What ``build_bundle`` wrote. ``missing`` lists the optional inputs that were not found."""

    summary: Document
    bundle: Document
    summary_path: Path
    bundle_path: Path
    missing: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _MetricSpec:
    id: str
    label: str
    unit: str
    kind: str
    read: Callable[[Document], Reading]
    counted: bool = False


def _seeds(soak: Document) -> Reading:
    return soak["seeds"], None


def _scenarios(matrix: Document) -> Reading:
    return len(matrix["scenarios"]), None


def _engines(matrix: Document) -> Reading:
    return len(matrix["engines"]), None


def _mutants(mutants: Document) -> Reading:
    ran = [mutant for mutant in mutants["mutants"] if mutant["status"] == "ran"]
    return sum(1 for mutant in ran if mutant["detected"] > 0), len(ran)


def _compaction(benchmarks: Document) -> Reading:
    for result in benchmarks["results"]:
        if result["id"] == HEADLINE_RESULT_ID:
            return result.get("ratio_to_floor"), None
    return None, None


_METRICS: tuple[_MetricSpec, ...] = (
    _MetricSpec("seeds_explored", "Seeds explored", "seeds", "soak", _seeds),
    _MetricSpec("scenarios_run", "Scenarios run", "scenarios", "matrix", _scenarios),
    _MetricSpec("engines_tested", "Engines tested", "engines", "matrix", _engines),
    _MetricSpec("mutants_caught", "Injected mistakes caught", "mutants", "mutants", _mutants, counted=True),
    _MetricSpec("compaction_vs_floor", "Rewrite time over the measured floor", "x floor", "benchmarks", _compaction),
)


def _metric(spec: _MetricSpec, evidence: Evidence) -> dict[str, Any]:
    document = evidence.get(spec.kind)
    value, of = spec.read(document) if document is not None else (None, None)
    metric: dict[str, Any] = {
        "id": spec.id,
        "label": spec.label,
        "value": value,
        "unit": spec.unit,
        "source": SINGLE_DOCUMENTS[spec.kind],
    }
    if spec.counted:
        metric["of"] = of
    return metric


def timestamp(now_ms: int) -> str:
    """UTC time as ``2026-12-04T10:00:00Z``."""
    moment = dt.datetime.fromtimestamp(now_ms / 1000, tz=dt.UTC).replace(microsecond=0)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_summary(evidence: Evidence, generated_at: str) -> Document:
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "summary",
        "generated_at": generated_at,
        "tidewater_version": tidewater.__version__,
        "metrics": [_metric(spec, evidence) for spec in _METRICS],
    }


def assemble_bundle(evidence: Evidence, summary: Mapping[str, Any]) -> Document:
    bundle: Document = {"schema_version": SCHEMA_VERSION, "kind": "bundle", "summary": dict(summary)}
    bundle.update(evidence.documents)
    if evidence.scenarios:
        bundle["scenarios"] = list(evidence.scenarios)
    if evidence.playbacks:
        bundle["playbacks"] = list(evidence.playbacks)
    return bundle


def build_bundle(evidence_dir: Path, clock: Clock) -> BuildResult:
    """Read the evidence directory, write ``summary.json`` and ``bundle.json`` into it.

    Every input is validated on the way in and both outputs on the way out. The output is a
    function of the inputs, except ``generated_at``, which is ``clock.now_ms()``.
    Raises UsageError when an input exists but is not a valid document.
    """
    evidence = load_evidence(evidence_dir)
    summary = build_summary(evidence, timestamp(clock.now_ms()))
    bundle = assemble_bundle(evidence, summary)
    validate_document(summary)
    validate_document(bundle)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    summary_path = evidence_dir / SUMMARY_FILE
    bundle_path = evidence_dir / BUNDLE_FILE
    summary_path.write_text(dump_json(summary), encoding="utf-8")
    bundle_path.write_text(dump_json(bundle, compact=True), encoding="utf-8")
    return BuildResult(summary, bundle, summary_path, bundle_path, evidence.missing)
