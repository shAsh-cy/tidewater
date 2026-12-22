"""What a published document may say about a violation in an engine that is not ours.

The details of such a violation are withheld until its report is public (docs/adr/0125).
``public_findings.json`` beside this file is the one switch: a violation of a third-party
engine is ``public`` when the file names its engine, version and scenario, and ``pending``
otherwise. The writer asks this module for every document, so what a caller says about the
disclosure of its own document does not count.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

REFERENCE_ENGINE = "tidewater"
"""The engine of this repository. Its findings are public."""
PUBLIC = "public"
PENDING = "pending"
PENDING_REASON = "report pending"
FINDING_PENDING = "pending report"
"""The ``finding_status`` of a finding nobody has reported. A public one is ``FINDING_REPORTED``."""
FINDING_REPORTED = "reported"

Finding = tuple[str, str, str]
"""Engine, version and scenario."""

_VIOLATED = ("finding", "observed")
"""Cell statuses that rest on a violation. The same defect can be either from run to run."""
_KEPT = ("engine", "scenario", "tier", "status")
_RUN_NAME = re.compile(r"(?<![a-z])cell\d{4,}")
"""The warehouse of one run of the engine matrix. Its number counts the runs of every cell before it."""
_TIMED_ID = re.compile(
    r"(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-([89ab])[0-9a-f]{3}-[0-9a-f]{12}(?![0-9a-f])"
)
"""A UUID of version 7 begins with the time it was made."""
_CLOCK_TIME = re.compile(r"\b20\d\d[-/]\d\d[-/]\d\d[ T]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?")
"""A time in the output of an engine. The times of a matrix tell how long the runs left out took."""


@dataclass(frozen=True, slots=True)
class Withheld:
    """The full record of something that was not published."""

    engine: str
    scenario: str
    kind: str
    record: Mapping[str, Any]


@cache
def public_findings() -> frozenset[Finding]:
    text = resources.files("tidewater.report").joinpath("public_findings.json").read_text(encoding="utf-8")
    return frozenset((entry["engine"], entry["version"], entry["scenario"]) for entry in json.loads(text))


def disclosure(finding: Finding, public: Collection[Finding]) -> str:
    return PUBLIC if finding[0] == REFERENCE_ENGINE or finding in public else PENDING


def cell_violates(cell: Mapping[str, Any]) -> bool:
    """Whether a matrix cell tells of a violation, by its status or by what it carries."""
    return (
        cell["status"] in _VIOLATED
        or bool(cell.get("invariant"))
        or any(fault.get("invariant") or fault.get("violated") for fault in cell.get("faults", ()))
    )


def withhold(
    document: Mapping[str, Any], public: Collection[Finding]
) -> tuple[dict[str, Any] | None, tuple[Withheld, ...]]:
    """``document`` as it may be published, or None, and the full records of what was left out."""
    rule = {"matrix": _matrix, "bundle": _bundle, "playback": _run, "scenario": _run}.get(document["kind"])
    if rule is None:
        return dict(document), ()
    published, withheld = rule(document, public)
    return (None if published is None else _without_run_numbers(published)), withheld


def _without_run_numbers(document: Mapping[str, Any]) -> dict[str, Any]:
    text = _RUN_NAME.sub("cell", json.dumps(document))
    neutral: dict[str, Any] = json.loads(_TIMED_ID.sub(_untimed, text), object_hook=_without_clock_time)
    return neutral


def _without_clock_time(item: dict[str, Any]) -> dict[str, Any]:
    reason = item.get("reason")
    return item if not isinstance(reason, str) else {**item, "reason": _CLOCK_TIME.sub("<time>", reason)}


def _untimed(found: re.Match[str]) -> str:
    """An id of the same form without a time in it. The same id gives the same one in every document."""
    drawn = hashlib.sha256(found[0].encode()).hexdigest()
    return f"{drawn[:8]}-{drawn[8:12]}-8{drawn[12:15]}-{found[1]}{drawn[15:18]}-{drawn[18:30]}"


def _matrix(matrix: Mapping[str, Any], public: Collection[Finding]) -> tuple[dict[str, Any], tuple[Withheld, ...]]:
    versions = {engine["name"]: engine["version"] for engine in matrix["engines"]}
    cells: list[Mapping[str, Any]] = []
    withheld: list[Withheld] = []
    for cell in matrix["cells"]:
        if not cell_violates(cell):
            cells.append(cell)
            continue
        bare = {**{key: cell[key] for key in _KEPT}, "reason": PENDING_REASON, "disclosure": PENDING}
        if cell == bare:  # read back from evidence: the details are not here, whatever is public now
            cells.append(cell)
            continue
        engine, scenario = cell["engine"], cell["scenario"]
        version = versions.get(engine, "")
        finding = (engine, version, scenario)
        if disclosure(finding, public) == PUBLIC:
            reported = finding in public and cell.get("finding_status") == FINDING_PENDING
            cells.append({**cell, "disclosure": PUBLIC, **({"finding_status": FINDING_REPORTED} if reported else {})})
            continue
        cells.append(bare)
        record = {"generated_at": matrix.get("generated_at"), "engine_version": version, "cells": [cell]}
        withheld.append(Withheld(engine, scenario, "cell", record))
    return {**matrix, "cells": cells}, tuple(withheld)


def _violates(run: Mapping[str, Any]) -> bool:
    steps = run["steps"] if run["kind"] == "playback" else [frame["step"] for frame in run["frames"]]
    return run.get("violation") is not None or any(step.get("violation") for step in steps)


def _from_its_start(run: Mapping[str, Any]) -> dict[str, Any]:
    """A playback with times counted from its first step. The gap to the next one tells of the runs between."""
    if run["kind"] != "playback" or not run["steps"] or "sim_time_ms" not in run["steps"][0]:
        return dict(run)
    start = run["steps"][0]["sim_time_ms"]
    steps = [{**step, "sim_time_ms": step["sim_time_ms"] - start} for step in run["steps"]]
    return {**run, "steps": steps}


def _run(run: Mapping[str, Any], public: Collection[Finding]) -> tuple[dict[str, Any] | None, tuple[Withheld, ...]]:
    if not _violates(run):
        return _from_its_start(run), ()
    scenario = run["scenario"] if run["kind"] == "playback" else run["name"]
    if disclosure((run["engine"], run.get("engine_version", ""), scenario), public) == PENDING:
        return None, (Withheld(run["engine"], scenario, run["kind"], run),)
    return _from_its_start({**run, "disclosure": PUBLIC} if run["kind"] == "playback" else run), ()


def _bundle(bundle: Mapping[str, Any], public: Collection[Finding]) -> tuple[dict[str, Any], tuple[Withheld, ...]]:
    published = dict(bundle)
    withheld: list[Withheld] = []
    if "matrix" in bundle:
        published["matrix"], cells = _matrix(bundle["matrix"], public)
        withheld.extend(cells)
    for name in ("playbacks", "scenarios"):
        if name in bundle:
            runs = [_run(run, public) for run in bundle[name]]
            published[name] = [run for run, _records in runs if run is not None]
            withheld.extend(record for _run_document, records in runs for record in records)
    return published, tuple(withheld)
