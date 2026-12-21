"""Evidence documents the harness emits: scenario, playback, matrix and soak.

Every builder validates its result against ``report/schema.json`` before returning it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, NotRequired, TypedDict, Unpack

from tidewater.core.units import MIB
from tidewater.harness.publictext import public_text
from tidewater.harness.run import RunResult
from tidewater.report import SCHEMA_VERSION
from tidewater.report.disclosure import FINDING_PENDING
from tidewater.report.validate import validate_document


class Tier(StrEnum):
    """Which harness ran: the model tier in one process, or the engine tier on the local stack."""

    MODEL = "model"
    ENGINE = "engine"


class CellStatus(StrEnum):
    """The status of one cell of the conformance matrix, as the report schema spells it."""

    PASS = "pass"  # noqa: S105 - a matrix cell status, not a credential
    FINDING = "finding"
    OBSERVED = "observed"
    NOT_EXERCISED = "not_exercised"
    UNSUPPORTED = "unsupported"
    NOT_RUN = "not_run"


DEFAULT_TARGET_FILE_SIZE_BYTES = 64 * MIB


def _validated(document: dict[str, Any]) -> dict[str, Any]:
    validate_document(document)
    return document


def playback_document(result: RunResult, scenario: str, *, tier: Tier = Tier.MODEL) -> dict[str, Any]:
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


class ScenarioFields(TypedDict):
    """What a time-lapse says about its scenario, beside the run."""

    name: str
    title: str
    description: str
    focus_partition: str | None
    tier: NotRequired[str]
    target_file_size_bytes: NotRequired[int]


def scenario_document(result: RunResult, **about: Unpack[ScenarioFields]) -> dict[str, Any]:
    """The time-lapse of one scenario: one frame per step that changed the table."""
    return _validated(
        {
            "schema_version": SCHEMA_VERSION,
            "kind": "scenario",
            "name": about["name"],
            "title": about["title"],
            "description": about["description"],
            "engine": result.engine,
            "tier": about.get("tier", Tier.MODEL),
            "target_file_size_bytes": about.get("target_file_size_bytes", DEFAULT_TARGET_FILE_SIZE_BYTES),
            "focus_partition": about["focus_partition"],
            "frames": list(result.frames),
        }
    )


class CellDetails(TypedDict, total=False):
    """What a matrix cell may say beside its status and reason."""

    tier: Tier
    invariant: str | None
    seeds: int | None
    playback: str | None


def cell(engine: str, scenario: str, status: CellStatus, reason: str, **details: Unpack[CellDetails]) -> dict[str, Any]:
    document: dict[str, Any] = {
        "engine": engine,
        "scenario": scenario,
        "tier": details.get("tier", Tier.MODEL),
        "status": status,
        "reason": public_text(reason),
        "invariant": details.get("invariant"),
        "finding_status": FINDING_PENDING if status == CellStatus.FINDING else None,
        "playback": details.get("playback"),
    }
    if details.get("seeds") is not None:
        document["seeds"] = details["seeds"]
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


class SoakTotals(TypedDict):
    """What a soak run measured."""

    steps: int
    seeds: int
    violations: int
    seconds: float
    cores: int
    workloads: Sequence[str]
    stopped_by: str
    generated_at: NotRequired[str | None]


def soak_document(**totals: Unpack[SoakTotals]) -> dict[str, Any]:
    seconds = totals["seconds"]
    safe_seconds = seconds if seconds > 0 else 1e-9
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "soak",
        "steps": totals["steps"],
        "seeds": totals["seeds"],
        "violations": totals["violations"],
        "seconds": round(seconds, 3),
        "steps_per_second": round(totals["steps"] / safe_seconds, 3),
        "scenarios_per_second_per_core": round(totals["seeds"] / safe_seconds / max(totals["cores"], 1), 4),
        "workloads": list(totals["workloads"]),
        "stopped_by": totals["stopped_by"],
    }
    if totals.get("generated_at") is not None:
        document["generated_at"] = totals["generated_at"]
    return _validated(document)
