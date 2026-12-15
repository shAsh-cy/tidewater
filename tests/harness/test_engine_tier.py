"""The engine tier against the real local stack. Skipped when the stack binaries are missing."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.stack.live import live_stack
from tidewater.harness import documents
from tidewater.harness.engine_check import EngineCheckOptions, run_engine_check
from tidewater.report.validate import validate_document

pytestmark = pytest.mark.engine_tier


def test_tidewater_passes_a_race_and_a_refused_commit_on_the_stack(tmp_path: Path) -> None:
    options = EngineCheckOptions(
        engines=("tidewater",), scenarios=("race-the-merge", "crash-mid-rewrite"), work_dir=tmp_path / "work"
    )
    with live_stack(tmp_path) as live:
        result = run_engine_check(options, stack=live.stack)
    assert [(cell.scenario.name, cell.status) for cell in result.cells] == [
        ("race-the-merge", documents.CellStatus.PASS),
        ("crash-mid-rewrite", documents.CellStatus.PASS),
    ]
    race = result.cells[0].result
    assert race is not None
    reasons = [step["reason"] for step in race.steps]
    assert "parked at its first write" in reasons
    assert any(step["outcome"] == "validation" for step in race.steps)
    assert any(step["by"] == "duckdb" for step in race.steps)
    refused = result.cells[1].result
    assert refused is not None
    assert any("answered 409" in step["reason"] for step in refused.steps)
    assert "definite conflict" in result.cells[1].reason
    assert refused.facts["fault:crash-after-data"] == 1
    assert refused.facts["orphans:kept-planted"] == 1
    assert refused.facts["orphans:removed-planted"] == 1
    assert any(step["op"] == "plant" for step in refused.steps)
    assert [cell.missing for cell in result.cells] == [(), ()]
    assert all(cell.document()["subject"] for cell in result.cells)
    assert result.versions["tidewater"]
    validate_document(result.matrix_document())
    for playback in result.playbacks().values():
        validate_document(playback)
        assert playback["tier"] == documents.Tier.ENGINE


def test_each_commit_fault_fires_alone_and_tidewater_survives_them(tmp_path: Path) -> None:
    options = EngineCheckOptions(engines=("tidewater",), scenarios=("ambiguous-commit",), work_dir=tmp_path / "work")
    with live_stack(tmp_path) as live:
        result = run_engine_check(options, stack=live.stack)
    (cell,) = result.cells
    assert cell.status == documents.CellStatus.PASS, cell.reason
    assert [(runs.fault.name, runs.fired, runs.violated) for runs in cell.faults] == [
        ("applied-500", True, 0),
        ("applied-504", True, 0),
        ("applied-dropped", True, 0),
        ("applied-503", True, 0),
    ]
    assert cell.runs == 5
    document = result.matrix_document()
    validate_document(document)
    assert [entry["meaning"] for entry in document["cells"][0]["faults"]] == ["unknown"] * 3 + ["failure"]
