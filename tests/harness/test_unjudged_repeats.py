"""What was seen before a run that could not be judged is still told, and the cells after it still run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.harness.test_engine_parts import result_with
from tests.harness.test_unjudged_cells import LOST, NOT_HELD, cells, checked, clean
from tidewater.cli.check import engine_lines
from tidewater.harness import documents
from tidewater.report.disclosure import PENDING_REASON


def test_a_commit_fault_run_that_was_not_held_does_not_take_the_other_cells_with_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    good = clean(**{"compact:committed": 1, "expire:removed-snapshot": 1})
    ambiguous, following = cells(monkeypatch, tmp_path, ("ambiguous-commit", "branch-and-tag"), [good, NOT_HELD, good])
    assert ambiguous.status != documents.CellStatus.PASS
    assert "the local stack is not available" not in ambiguous.reason
    assert following.status == documents.CellStatus.PASS, following.reason


def test_a_violation_seen_before_a_run_that_was_not_held_is_told(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (cell,) = cells(monkeypatch, tmp_path, ("two-maintainers",), [result_with([], (LOST,)), NOT_HELD])
    assert LOST.summary in cell.reason
    assert "1 of 1 judged run(s)" in cell.reason


def test_a_violation_seen_in_a_fault_run_is_told_when_its_repeat_was_not_held(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bad = result_with([], (LOST,))
    (cell,) = cells(monkeypatch, tmp_path, ("ambiguous-commit",), [clean(), bad, bad, NOT_HELD])
    assert cell.status == documents.CellStatus.NOT_RUN
    assert "2 of 3 judged run(s)" in cell.reason


@pytest.mark.parametrize("scenario", ["two-maintainers", "ambiguous-commit"])
def test_nothing_of_such_a_violation_in_another_engine_is_published(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scenario: str
) -> None:
    """Neither in the cell nor in the note of the engine, which repeats the reason of a cell not run."""
    result = checked(monkeypatch, tmp_path, (scenario,), [result_with([], (LOST,)), NOT_HELD], engine="zamboni")
    published = result.publish(tmp_path / "evidence", tmp_path / "local").read_text()
    printed = "\n".join(engine_lines(result))
    for text in (published, printed):
        assert LOST.summary not in text
        assert LOST.invariant not in text
        assert "judged run" not in text
    (cell,) = json.loads(published)["cells"]
    assert (cell["status"], cell["reason"]) == ("not_run", PENDING_REASON)
    (record,) = (tmp_path / "local").rglob("*.json")
    assert LOST.summary in record.read_text()
