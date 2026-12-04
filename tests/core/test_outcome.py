from tidewater.core.invariants import INVARIANT_TITLES, InvariantId
from tidewater.core.outcome import (
    EXIT_CONFLICT,
    EXIT_OK,
    EXIT_SAFETY_ABORT,
    EXIT_VALIDATION,
    Outcome,
    OutcomeKind,
    worst,
)
from tidewater.core.types import FileContent, FileRef, OpKind, TableView


def test_exit_codes_follow_the_documented_table() -> None:
    assert Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED).exit_code == EXIT_OK
    assert Outcome(OpKind.COMPACT, OutcomeKind.NOTHING_TO_DO).exit_code == EXIT_OK
    assert Outcome(OpKind.COMPACT, OutcomeKind.CONFLICT).exit_code == EXIT_CONFLICT
    assert Outcome(OpKind.COMPACT, OutcomeKind.VALIDATION).exit_code == EXIT_VALIDATION
    assert Outcome(OpKind.ORPHANS, OutcomeKind.SAFETY_ABORT).exit_code == EXIT_SAFETY_ABORT


def test_worst_prefers_commit_then_first_problem() -> None:
    assert worst([]) is OutcomeKind.NOTHING_TO_DO
    assert worst([OutcomeKind.NOTHING_TO_DO]) is OutcomeKind.NOTHING_TO_DO
    assert worst([OutcomeKind.VALIDATION, OutcomeKind.COMMITTED]) is OutcomeKind.COMMITTED
    assert worst([OutcomeKind.NOTHING_TO_DO, OutcomeKind.VALIDATION, OutcomeKind.CONFLICT]) is OutcomeKind.VALIDATION


def test_every_invariant_has_a_title() -> None:
    assert set(INVARIANT_TITLES) == set(InvariantId)


def test_file_ref_and_view_helpers() -> None:
    data = FileRef("p", FileContent.DATA, 0, (1,), "d=1", 10, 100, 3)
    delete = FileRef("q", FileContent.POSITION_DELETES, 0, (1,), "d=1", 2, 10, 4)
    assert data.is_data
    assert not data.is_delete
    assert delete.is_delete
    view = TableView("ns.t", "loc", 2, 1, 4, None, (data,), (delete,))
    assert view.data_by_path() == {"p": data}
