"""Request options shared by the black-box adapters: the expiry cutoff and ignored keys.

The expiry cutoff has two core keys (``core.protocols.MaintenanceRequest``): an age and an
absolute timestamp. The deprecated ``older_than_ms`` is an absolute timestamp for every
adapter in this package, as it always was (docs/adr/0077).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Mapping
from typing import Any

from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import (
    OPTION_OLDER_THAN_AGE_MS,
    OPTION_OLDER_THAN_MS,
    OPTION_OLDER_THAN_TIMESTAMP_MS,
)
from tidewater.core.types import OpKind

ALWAYS_ACCEPTED = ("allow_delete", "dry_run")
"""Permissions, not settings: every CLI adapter maps them to its dry-run or confirm switch,
and they change nothing for an operation that deletes no file."""
EXPIRY_CUTOFF_KEYS = (OPTION_OLDER_THAN_AGE_MS, OPTION_OLDER_THAN_TIMESTAMP_MS, OPTION_OLDER_THAN_MS)


def cutoff_conflict(options: Mapping[str, Any]) -> str | None:
    """Why the expiry cutoff of a request cannot be honoured, or None when it is unambiguous."""
    given = [key for key in EXPIRY_CUTOFF_KEYS if key in options]
    if len(given) > 1:
        return f"the request gives the expiry cutoff more than once ({', '.join(given)}); give one"
    return None


def expiry_age_ms(options: Mapping[str, Any], now_ms: int) -> int | None:
    """The cutoff as an age at ``now_ms``, for engines whose setting is an age. None: not given."""
    if OPTION_OLDER_THAN_AGE_MS in options:
        return int(options[OPTION_OLDER_THAN_AGE_MS])
    for key in (OPTION_OLDER_THAN_TIMESTAMP_MS, OPTION_OLDER_THAN_MS):
        if key in options:
            return now_ms - int(options[key])
    return None


def refused(op: OpKind, reason: str) -> Outcome:
    return Outcome(op, OutcomeKind.REFUSED, reason=reason)


def ignored_keys(options: Mapping[str, Any], honoured: Collection[str]) -> list[str]:
    """Option keys of a request that the engine has no setting for, sorted."""
    return sorted(set(options) - set(honoured))


def with_ignored(outcome: Outcome, ignored: Collection[str]) -> Outcome:
    """``outcome`` with the ignored option keys named at the end of its reason."""
    if not ignored:
        return outcome
    note = f"ignored option(s) this engine has no setting for: {', '.join(sorted(ignored))}"
    return dataclasses.replace(outcome, reason=f"{outcome.reason}; {note}" if outcome.reason else note)
