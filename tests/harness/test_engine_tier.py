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
        ("race-the-merge", documents.STATUS_PASS),
        ("crash-mid-rewrite", documents.STATUS_PASS),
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
    assert result.versions["tidewater"]
    validate_document(result.matrix_document())
    for playback in result.playbacks().values():
        validate_document(playback)
        assert playback["tier"] == documents.TIER_ENGINE
