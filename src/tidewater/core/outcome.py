"""Classified results of maintenance calls and their exit codes."""

from __future__ import annotations

from collections.abc import Sequence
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

    ``kind`` is committed only when no part of the call failed. A call with several groups
    of which some committed and some did not has the kind of the most severe failure
    (``summary_kind``); ``groups``, ``snapshot_ids`` and the file lists still report what
    was committed.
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


_BY_SEVERITY: tuple[OutcomeKind, ...] = (
    OutcomeKind.SAFETY_ABORT,
    OutcomeKind.VALIDATION,
    OutcomeKind.REFUSED,
    OutcomeKind.UNSUPPORTED,
    OutcomeKind.CONFLICT,
    OutcomeKind.FAILED,
)
"""Kinds that are not a success, most severe first. A safety abort outranks everything: it
is the one an operator must look at. ``failed`` is last because it makes the weakest claim."""


def summary_kind(kinds: Sequence[OutcomeKind]) -> OutcomeKind:
    """The kind of a call from the kinds of its parts (groups, and an abort if there was one).

    Any part that is neither committed nor nothing-to-do decides the result: the most severe
    of them by ``_BY_SEVERITY``, so the call exits non-zero although other parts committed.
    The committed parts are still reported, one by one, in ``Outcome.groups``. Without such
    a part the result is committed when any part committed, else nothing-to-do.
    """
    for kind in _BY_SEVERITY:
        if kind in kinds:
            return kind
    return OutcomeKind.COMMITTED if OutcomeKind.COMMITTED in kinds else OutcomeKind.NOTHING_TO_DO


def most_favourable_kind(kinds: Sequence[OutcomeKind]) -> OutcomeKind:
    """Any commit wins, otherwise the first kind that is not nothing-to-do.

    This reports a call as committed (exit code 0) when one part committed and the others
    failed. The reference engine uses ``summary_kind`` instead.
    """
    if not kinds:
        return OutcomeKind.NOTHING_TO_DO
    if OutcomeKind.COMMITTED in kinds:
        return OutcomeKind.COMMITTED
    for kind in kinds:
        if kind is not OutcomeKind.NOTHING_TO_DO:
            return kind
    return OutcomeKind.NOTHING_TO_DO


def worst(kinds: list[OutcomeKind]) -> OutcomeKind:
    """Deprecated name of ``most_favourable_kind``: it returns the best kind, not the worst.

    Kept so that existing callers keep their behaviour. New code calls ``summary_kind``.
    """
    return most_favourable_kind(kinds)
