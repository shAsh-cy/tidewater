"""Evidence documents the harness emits: scenario, playback, matrix and soak.

Every builder validates its result against ``report/schema.json`` before returning it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tidewater.harness.publictext import public_text
from tidewater.harness.run import RunResult
from tidewater.report.validate import validate_document

SCHEMA_VERSION = "1.0"
TIER_MODEL = "model"
TIER_ENGINE = "engine"
STATUS_PASS = "pass"  # noqa: S105 - a matrix cell status, not a credential
STATUS_FINDING = "finding"
STATUS_OBSERVED = "observed"
STATUS_NOT_EXERCISED = "not_exercised"
STATUS_UNSUPPORTED = "unsupported"
STATUS_NOT_RUN = "not_run"
FINDING_PENDING = "pending report"
DEFAULT_TARGET_FILE_SIZE_BYTES = 64 * 1024 * 1024


def _validated(document: dict[str, Any]) -> dict[str, Any]:
    validate_document(document)
    return document


def playback_document(result: RunResult, scenario: str, *, tier: str = TIER_MODEL) -> dict[str, Any]:
    """The step timeline of one run and the violation it ended with, if any."""
    violation = result.violation
    return _validated(
        {
            "schema_version": SCHEMA_VERSION,
            "kind": "playback",
            "engine": result.engine,
            "engine_version": result.engine_version,
            "scenario": scenario,
            "tier": tier,
            "seed": result.seed,
            "steps": list(result.steps),
            "violation": violation.to_document() if violation is not None else None,
        }
    )


def scenario_document(
    result: RunResult,
    *,
    name: str,
    title: str,
    description: str,
    focus_partition: str | None,
    tier: str = TIER_MODEL,
    target_file_size_bytes: int = DEFAULT_TARGET_FILE_SIZE_BYTES,
) -> dict[str, Any]:
    """The time-lapse of one scenario: one frame per step that changed the table."""
    return _validated(
        {
            "schema_version": SCHEMA_VERSION,
            "kind": "scenario",
            "name": name,
            "title": title,
            "description": description,
            "engine": result.engine,
            "tier": tier,
            "target_file_size_bytes": target_file_size_bytes,
            "focus_partition": focus_partition,
            "frames": list(result.frames),
        }
    )


def cell(
    engine: str,
    scenario: str,
    status: str,
    reason: str,
    *,
    tier: str = TIER_MODEL,
    invariant: str | None = None,
    seeds: int | None = None,
    playback: str | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "engine": engine,
        "scenario": scenario,
        "tier": tier,
        "status": status,
        "reason": public_text(reason),
        "invariant": invariant,
        "finding_status": FINDING_PENDING if status == STATUS_FINDING else None,
        "playback": playback,
    }
    if seeds is not None:
        document["seeds"] = seeds
    return document


def matrix_document(
    engines: Sequence[Mapping[str, str]],
    scenarios: Sequence[Mapping[str, str]],
    cells: Sequence[Mapping[str, Any]],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "matrix",
        "engines": [dict(engine) for engine in engines],
        "scenarios": [dict(scenario) for scenario in scenarios],
        "cells": [dict(one) for one in cells],
    }
    if generated_at is not None:
        document["generated_at"] = generated_at
    return _validated(document)


def soak_document(
    *,
    steps: int,
    seeds: int,
    violations: int,
    seconds: float,
    cores: int,
    workloads: Sequence[str],
    stopped_by: str,
    generated_at: str | None = None,
) -> dict[str, Any]:
    safe_seconds = seconds if seconds > 0 else 1e-9
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "soak",
        "steps": steps,
        "seeds": seeds,
        "violations": violations,
        "seconds": round(seconds, 3),
        "steps_per_second": round(steps / safe_seconds, 3),
        "scenarios_per_second_per_core": round(seeds / safe_seconds / max(cores, 1), 4),
        "workloads": list(workloads),
        "stopped_by": stopped_by,
    }
    if generated_at is not None:
        document["generated_at"] = generated_at
    return _validated(document)
