"""What a published document may say about a violation in an engine that is not ours.

The details of such a violation are withheld until its report is public (docs/adr/0125).
``public_findings.json`` beside this file is the one switch: a violation of a third-party
engine is ``public`` when the file names its engine, version and scenario, and ``pending``
otherwise. The writer asks this module for every document, so what a caller says about the
disclosure of its own document does not count.
"""

from __future__ import annotations

import json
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

Finding = tuple[str, str, str]
"""Engine, version and scenario."""

_VIOLATED = ("finding", "observed")
"""Cell statuses that rest on a violation. The same defect can be either from run to run."""
_KEPT = ("engine", "scenario", "tier", "status")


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


def withhold(
    document: Mapping[str, Any], public: Collection[Finding]
) -> tuple[dict[str, Any] | None, tuple[Withheld, ...]]:
    """``document`` as it may be published, or None, and the full records of what was left out."""
    kind = document["kind"]
    if kind == "matrix":
        return _matrix(document, public)
    if kind == "bundle":
        return _bundle(document, public)
    if kind in ("playback", "scenario"):
        return _run(document, public)
    return dict(document), ()


def _matrix(matrix: Mapping[str, Any], public: Collection[Finding]) -> tuple[dict[str, Any], tuple[Withheld, ...]]:
    versions = {engine["name"]: engine["version"] for engine in matrix["engines"]}
    cells: list[Mapping[str, Any]] = []
    withheld: list[Withheld] = []
    for cell in matrix["cells"]:
        if cell["status"] not in _VIOLATED:
            cells.append(cell)
            continue
        bare = {**{key: cell[key] for key in _KEPT}, "reason": PENDING_REASON, "disclosure": PENDING}
        if cell == bare:  # read back from evidence: the details are not here, whatever is public now
            cells.append(cell)
            continue
        engine, scenario = cell["engine"], cell["scenario"]
        version = versions.get(engine, "")
        decided = disclosure((engine, version, scenario), public)
        if decided == PUBLIC:
            cells.append({**cell, "disclosure": PUBLIC})
            continue
        cells.append(bare)
        withheld.append(Withheld(engine, scenario, "cell", {"engine_version": version, "cells": [cell]}))
    return {**matrix, "cells": cells}, tuple(withheld)


def _violates(run: Mapping[str, Any]) -> bool:
    steps = run["steps"] if run["kind"] == "playback" else [frame["step"] for frame in run["frames"]]
    return run.get("violation") is not None or any(step.get("violation") for step in steps)


def _run(run: Mapping[str, Any], public: Collection[Finding]) -> tuple[dict[str, Any] | None, tuple[Withheld, ...]]:
    if not _violates(run):
        return dict(run), ()
    scenario = run["scenario"] if run["kind"] == "playback" else run["name"]
    if disclosure((run["engine"], run.get("engine_version", ""), scenario), public) == PENDING:
        return None, (Withheld(run["engine"], scenario, run["kind"], run),)
    return ({**run, "disclosure": PUBLIC} if run["kind"] == "playback" else dict(run)), ()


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
