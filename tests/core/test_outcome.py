from tidewater.core.invariants import INVARIANT_TITLES, InvariantId
from tidewater.core.outcome import (
    EXIT_CONFLICT,
    EXIT_OK,
    EXIT_SAFETY_ABORT,
    EXIT_VALIDATION,
    Outcome,
    OutcomeKind,
    most_favourable_kind,
    summary_kind,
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


def test_summary_kind_lets_any_failed_part_decide_by_severity() -> None:
    """Quality review M2: one committed group made a partly failed run exit 0."""
    kind = OutcomeKind
    assert summary_kind([]) is kind.NOTHING_TO_DO
    assert summary_kind([kind.NOTHING_TO_DO]) is kind.NOTHING_TO_DO
    assert summary_kind([kind.NOTHING_TO_DO, kind.COMMITTED]) is kind.COMMITTED
    assert summary_kind([kind.SAFETY_ABORT, kind.FAILED, kind.COMMITTED]) is kind.SAFETY_ABORT
    assert summary_kind([kind.CONFLICT, kind.SAFETY_ABORT]) is kind.SAFETY_ABORT
    assert summary_kind([kind.COMMITTED, kind.VALIDATION]) is kind.VALIDATION
    assert summary_kind([kind.FAILED, kind.CONFLICT, kind.COMMITTED]) is kind.CONFLICT
    assert summary_kind([kind.CONFLICT, kind.VALIDATION]) is kind.VALIDATION
    assert summary_kind([kind.FAILED, kind.UNSUPPORTED, kind.REFUSED]) is kind.REFUSED
    assert summary_kind((kind.COMMITTED, kind.FAILED)) is kind.FAILED
    for failed in set(kind) - {kind.COMMITTED, kind.NOTHING_TO_DO}:
        outcome = Outcome(OpKind.COMPACT, summary_kind([kind.COMMITTED, failed, kind.NOTHING_TO_DO]))
        assert outcome.exit_code != 0


def test_the_old_name_keeps_its_old_behaviour() -> None:
    kind = OutcomeKind
    assert worst([kind.SAFETY_ABORT, kind.FAILED, kind.COMMITTED]) is kind.COMMITTED
    assert most_favourable_kind([kind.CONFLICT, kind.SAFETY_ABORT]) is kind.CONFLICT
    assert most_favourable_kind([]) is kind.NOTHING_TO_DO
    assert most_favourable_kind([kind.NOTHING_TO_DO]) is kind.NOTHING_TO_DO
