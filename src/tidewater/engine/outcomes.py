"""How errors become classified outcomes (invariant I8), and when written files may be deleted."""

from __future__ import annotations

from tidewater.core.errors import (
    AmbiguousCommitError,
    CommitConflictError,
    RefusedError,
    SafetyAbortError,
    TidewaterError,
    ValidationConflictError,
)
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.types import OpKind

_KIND_BY_ERROR: tuple[tuple[type[TidewaterError], OutcomeKind], ...] = (
    (ValidationConflictError, OutcomeKind.VALIDATION),
    (CommitConflictError, OutcomeKind.CONFLICT),
    (RefusedError, OutcomeKind.REFUSED),
    (SafetyAbortError, OutcomeKind.SAFETY_ABORT),
)


def failure_kind(error: TidewaterError) -> OutcomeKind:
    """The outcome kind an error is reported as. A failure is never reported as success."""
    for error_type, kind in _KIND_BY_ERROR:
        if isinstance(error, error_type):
            return kind
    return OutcomeKind.FAILED


def failure_reason(error: TidewaterError) -> str:
    if isinstance(error, AmbiguousCommitError):
        return f"commit outcome unknown, nothing was deleted: {error}"
    return f"{type(error).__name__}: {error}"


def may_delete_written_files(error: TidewaterError) -> bool:
    """Files written for a failed attempt may be deleted only when the failure is definite.

    After an ambiguous commit the snapshot may exist or may still land, and it would
    reference those files (plan section 3.4).
    """
    return not isinstance(error, AmbiguousCommitError)


def failed_outcome(op: OpKind, error: TidewaterError, *, planned_actions: int = 0) -> Outcome:
    return Outcome(op=op, kind=failure_kind(error), reason=failure_reason(error), planned_actions=planned_actions)


def failed_group(action_id: str, error: TidewaterError) -> GroupOutcome:
    return GroupOutcome(action_id=action_id, kind=failure_kind(error), reason=failure_reason(error))
