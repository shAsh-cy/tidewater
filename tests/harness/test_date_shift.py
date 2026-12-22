"""The date of a run changes nothing: the model-tier smoke set, run with the system clock
frozen in 2001 and in 2041, gives the same verdicts, the same minimized counterexample and
byte-identical evidence (docs/adr/0091).

``make check`` runs this file by its marker; the fast gate leaves it out because it runs every
scenario four times.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import time_machine

from tests.harness.conftest import run_seed
from tidewater.harness import documents
from tidewater.harness.check import CheckOptions, CheckResult, run_check
from tidewater.harness.directed import directed_script
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.reference import reference_engine
from tidewater.harness.run import RunResult, run_script
from tidewater.harness.scenarios import SCENARIOS
from tidewater.harness.scheduler import SchedulerConfig
from tidewater.harness.world import WorldConfig

pytestmark = [pytest.mark.date_shift, pytest.mark.slow]

EARLY = datetime(2001, 1, 1, tzinfo=UTC)
LATE = datetime(2041, 6, 15, tzinfo=UTC)
GENERATED_AT = "2026-01-01T00:00:00Z"
SEEDS = 3

REFERENCE = ("tidewater.harness.reference:reference_engine", "tidewater.harness.reference:reference_engine")
WRONG = ("tests.harness.engines:skip_validation_engine", "tests.harness.engines:second_engine")


def canonical(document: object) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def evidence(result: CheckResult) -> dict[str, bytes]:
    """Everything a check publishes, as the bytes of its canonical JSON."""
    found = {
        "cells": canonical(result.cells()),
        "matrix": canonical(result.matrix_document(generated_at=GENERATED_AT)),
    }
    found.update({f"scenario {name}": canonical(document) for name, document in result.scenario_documents().items()})
    found.update({f"playback {name}": canonical(document) for name, document in result.playbacks().items()})
    return found


def files_under(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def smoke_set(root: Path, moment: datetime) -> dict[str, Any]:
    """The smoke set in a fresh directory at ``root`` with the system clock frozen at ``moment``."""
    shutil.rmtree(root, ignore_errors=True)
    with time_machine.travel(moment, tick=False):
        options = CheckOptions(REFERENCE, out_dir=root / "out", work_dir=root / "work", faults=True)
        clean = run_check(None, None, SEEDS, documents.Tier.MODEL, options=options)
        wrong_options = CheckOptions(WRONG, out_dir=root / "wrong", work_dir=root / "wrong-work", minimize_tests=10)
        wrong = run_check(None, ["race-the-merge"], 0, options=wrong_options)
    return {
        "verdicts": [(run.name, run.result.passed, run.missing) for run in (*clean.scenarios, *clean.seeded)],
        "exit codes": (clean.exit_code, wrong.exit_code),
        "evidence": evidence(clean),
        "evidence of the wrong engine": evidence(wrong),
        "counterexample": files_under(root / "wrong" / "repro"),
    }


def test_the_smoke_set_is_the_same_in_2001_and_in_2041(tmp_path: Path) -> None:
    early = smoke_set(tmp_path / "run", EARLY)
    late = smoke_set(tmp_path / "run", LATE)
    for part, value in early.items():
        assert late[part] == value, part
    assert early["exit codes"] == (0, 10)
    assert len(early["verdicts"]) == len(SCENARIOS) + SEEDS
    assert all(passed and not missing for _name, passed, missing in early["verdicts"])
    assert any(name.endswith("repro.json") for name in early["counterexample"])
    assert len(early["evidence"]) >= 2 + len(SCENARIOS)


# --- the paths the smoke set does not take -------------------------------------------------
#
# No curated scenario and no seeded schedule of the smoke set lets PyIceberg build a snapshot,
# which is where the wall clock once entered a table (docs/adr/0090). Directed searches (the
# `hostile` operation) and schedules with appends through PyIceberg do, so they are run at
# both dates too.

DIRECTED_SEEDS = (26, 20, 23)
DIRECTED_STEPS = 60
VIA_PYICEBERG = SchedulerConfig(profile="mixed", steps=30, faults=True, pyiceberg_append_percent=40)
ENGINES = [reference_engine, reference_engine]


def record(result: RunResult) -> dict[str, Any]:
    """What a run did and how it was judged, with the run's own directory cut out of paths."""
    return {
        "ops": [op.to_json() for op in result.ops],
        "steps": [json.dumps(step, sort_keys=True).replace(str(result.root), "") for step in result.steps],
        "frames": [json.dumps(frame, sort_keys=True).replace(str(result.root), "") for frame in result.frames],
        "violations": [(found.invariant, found.step, found.reader, found.summary) for found in result.violations],
        "facts": dict(result.facts),
        "observations": result.observations,
    }


def other_paths(root: Path, moment: datetime, duckdb_reader: DuckDBReader) -> dict[str, dict[str, Any]]:
    shutil.rmtree(root, ignore_errors=True)
    found: dict[str, dict[str, Any]] = {}
    with time_machine.travel(moment, tick=False):
        for seed in DIRECTED_SEEDS:
            script = directed_script(seed, DIRECTED_STEPS)
            run = run_script(root / f"d{seed}", ENGINES, WorldConfig(seed=seed), script, duckdb_reader=duckdb_reader)
            found[f"directed {seed}"] = record(run)
        scheduled = run_seed(root / "s", ENGINES, 5, VIA_PYICEBERG, duckdb_reader=duckdb_reader)
        found["through pyiceberg"] = record(scheduled)
    return found


def test_hostile_snapshots_and_pyiceberg_appends_are_the_same_in_2001_and_in_2041(
    tmp_path: Path, duckdb_reader: DuckDBReader
) -> None:
    early = other_paths(tmp_path / "run", EARLY, duckdb_reader)
    late = other_paths(tmp_path / "run", LATE, duckdb_reader)
    for name, value in early.items():
        for part, content in value.items():
            assert late[name][part] == content, f"{name}: {part}"
    every_op = [op for value in early.values() for op in value["ops"]]
    assert any('"hostile"' in json.dumps(op) for op in every_op)
    assert any('"during-listing"' in json.dumps(op) for op in every_op)
    assert any("pyiceberg" in json.dumps(op) for op in every_op)
    assert all(value["violations"] == [] for value in early.values())


# --- the directory of a run ------------------------------------------------------------------
#
# The two runs above share one directory. Here each run has its own, with paths of different
# lengths: a table location that carried the directory would change the size of every
# metadata file and manifest, and with it the published byte figures (docs/adr/0097).


def stored(root: Path) -> dict[str, tuple[int, str]]:
    """Every object under the warehouses below ``root``: its name from the run's directory on,
    its size, and a digest of its bytes where the bytes are a function of the run (the Avro
    files PyIceberg writes itself carry a random sync marker, docs/adr/0090)."""
    found: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("warehouse/**/*")):
        if path.is_file():
            data = path.read_bytes()
            digest = "" if path.suffix == ".avro" else hashlib.sha256(data).hexdigest()
            found[str(path.relative_to(root))] = (len(data), digest)
    return found


def unplaced(root: Path, duckdb_reader: DuckDBReader) -> dict[str, Any]:
    """Everything a run publishes and stores, with nothing cut out of it."""
    found = smoke_set(root / "check", EARLY)
    with time_machine.travel(EARLY, tick=False):
        for seed in DIRECTED_SEEDS[:2]:
            script = directed_script(seed, DIRECTED_STEPS)
            config = WorldConfig(seed=seed, record_frames=True)
            run = run_script(root / f"d{seed}", ENGINES, config, script, duckdb_reader=duckdb_reader)
            found[f"directed {seed}"] = canonical(
                {"steps": run.steps, "frames": run.frames, "violations": [v.to_document() for v in run.violations]}
            )
        scheduled = run_seed(root / "s", ENGINES, 5, VIA_PYICEBERG, duckdb_reader=duckdb_reader)
        found["through pyiceberg"] = canonical({"steps": scheduled.steps})
    found["stored"] = stored(root)
    return found


def test_the_directory_of_a_run_changes_nothing(tmp_path: Path, duckdb_reader: DuckDBReader) -> None:
    short = tmp_path / "a"
    long = tmp_path / "a-directory-with-a-much-longer-name" / "and-one-more-level-below-it"
    first = unplaced(short, duckdb_reader)
    second = unplaced(long, duckdb_reader)
    for part, value in first.items():
        assert second[part] == value, part
    assert len(first["stored"]) > 100
    published = b"".join(value for value in _flat(first) if isinstance(value, bytes))
    assert str(tmp_path).encode() not in published
    assert b"/tmp/" not in published


def _flat(found: dict[str, Any]) -> list[Any]:
    return [inner for value in found.values() for inner in (value.values() if isinstance(value, dict) else [value])]
