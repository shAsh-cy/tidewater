"""Classified results of maintenance calls and their exit codes."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from tidewater.core.types import OpKind


class OutcomeKind(StrEnum):
    COMMITTED = "committed"
    NOTHING_TO_DO = "nothing-to-do"
    CONFLICT = "conflict"
    VALIDATION = "validation"
    REFUSED = "refused"
    SAFETY_ABORT = "safety-abort"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


EXIT_OK = 0
EXIT_USAGE = 2
EXIT_CONFLICT = 3
EXIT_VALIDATION = 4
EXIT_SAFETY_ABORT = 5
EXIT_ENVIRONMENT = 6
EXIT_INVARIANT_VIOLATION = 10

_EXIT_CODES: dict[OutcomeKind, int] = {
    OutcomeKind.COMMITTED: EXIT_OK,
    OutcomeKind.NOTHING_TO_DO: EXIT_OK,
    OutcomeKind.CONFLICT: EXIT_CONFLICT,
    OutcomeKind.VALIDATION: EXIT_VALIDATION,
    OutcomeKind.REFUSED: EXIT_VALIDATION,
    OutcomeKind.SAFETY_ABORT: EXIT_SAFETY_ABORT,
    OutcomeKind.UNSUPPORTED: EXIT_VALIDATION,
    OutcomeKind.FAILED: EXIT_ENVIRONMENT,
}


@dataclass(frozen=True, slots=True)
class GroupOutcome:
    """Result for one action (one partition group, section 3.3 commit granularity)."""

    action_id: str
    kind: OutcomeKind
    reason: str = ""
    snapshot_id: int | None = None
    attempts: int = 0
    files_added: tuple[str, ...] = ()
    files_removed: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Outcome:
    """Result of one maintenance call.

    ``files_removed`` are paths dropped from table metadata. ``files_deleted`` are
    objects deleted from storage. ``planned_actions`` is how many actions the call
    intended to perform; invariant I8 compares it with the committed work.
    """

    op: OpKind
    kind: OutcomeKind
    reason: str = ""
    planned_actions: int = 0
    groups: tuple[GroupOutcome, ...] = ()
    snapshot_ids: tuple[int, ...] = ()
    files_added: tuple[str, ...] = ()
    files_removed: tuple[str, ...] = ()
    files_deleted: tuple[str, ...] = ()
    bytes_deleted: int = 0

    @property
    def exit_code(self) -> int:
        return _EXIT_CODES[self.kind]


def worst(kinds: list[OutcomeKind]) -> OutcomeKind:
    """Summarize per-group kinds: any commit wins, otherwise the first non-trivial kind."""
    if not kinds:
        return OutcomeKind.NOTHING_TO_DO
    if OutcomeKind.COMMITTED in kinds:
        return OutcomeKind.COMMITTED
    for kind in kinds:
        if kind is not OutcomeKind.NOTHING_TO_DO:
            return kind
    return OutcomeKind.NOTHING_TO_DO
