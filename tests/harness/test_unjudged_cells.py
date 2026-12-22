"""A run that could not be judged makes its cell ``not_run``. It is never a pass."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from tests.harness.test_engine_parts import result_with, step
from tidewater.core.errors import EnvironmentProblemError
from tidewater.harness import documents, engine_check
from tidewater.harness.engine_check import EngineCell, EngineCheckOptions, EngineCheckResult, run_engine_check
from tidewater.harness.invariants import Violation
from tidewater.harness.run import RunResult
from tidewater.stack.stack import Stack

NOT_HELD = "engine0 did not stay parked until its release: its process ended"
LOST = Violation("I1", 3, "rows were lost")
Run = RunResult | str


def checked(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scenarios: tuple[str, ...],
    runs: list[Run],
    engine: str = "tidewater",
) -> EngineCheckResult:
    """A check whose runs end one after the other as ``runs`` says; a text is an environment problem."""
    left = iter(runs)

    def run(_world: object, _script: Callable[..., None]) -> RunResult:
        ended = next(left)
        if isinstance(ended, str):
            raise EnvironmentProblemError(ended)
        return ended

    monkeypatch.setattr(engine_check, "EngineWorld", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(engine_check, "run_engine_script", run)
    options = EngineCheckOptions(engines=(engine,), scenarios=scenarios, work_dir=tmp_path)
    return run_engine_check(options, stack=cast(Stack, object()))


def cells(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scenarios: tuple[str, ...], runs: list[Run]
) -> list[EngineCell]:
    return checked(monkeypatch, tmp_path, scenarios, runs).cells


def clean(**facts: int) -> RunResult:
    steps: list[dict[str, Any]] = [step("maintainer", "compact", "committed")]
    return result_with(steps, facts=facts)


def test_a_run_that_was_not_held_is_not_run_and_the_next_cell_is_judged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    good = clean(**{"maintainers:overlapped": 2, "expire:removed-snapshot": 1, "compact:committed": 1})
    first, second = cells(monkeypatch, tmp_path, ("two-maintainers", "branch-and-tag"), [NOT_HELD, good])
    assert (first.status, second.status) == (documents.CellStatus.NOT_RUN, documents.CellStatus.PASS)
    assert NOT_HELD in first.reason
    assert first.result is None


def test_a_run_whose_maintainers_did_not_overlap_is_not_a_pass(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (cell,) = cells(monkeypatch, tmp_path, ("two-maintainers",), [clean(**{"expire:removed-snapshot": 1})])
    assert cell.status == documents.CellStatus.NOT_EXERCISED


@pytest.mark.parametrize("unjudged", [0, 1, 2])
def test_no_run_of_a_repeated_violation_that_was_not_held_leads_to_a_pass_or_a_finding(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unjudged: int
) -> None:
    runs: list[Run] = [result_with([], (LOST,)) for _ in range(3)]
    runs[unjudged] = NOT_HELD
    (cell,) = cells(monkeypatch, tmp_path, ("two-maintainers",), runs)
    assert cell.status not in (documents.CellStatus.PASS, documents.CellStatus.FINDING)
    assert NOT_HELD in cell.reason
