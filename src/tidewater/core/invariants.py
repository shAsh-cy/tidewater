"""Invariant identifiers. Their titles are written where they are shown: ``docs/HARNESS.md``
and ``web/src/format/invariants.ts``, which is keyed by the generated type of these ids."""

from __future__ import annotations

from enum import StrEnum


class InvariantId(StrEnum):
    I1 = "I1"
    I2 = "I2"
    I3 = "I3"
    I4 = "I4"
    I5 = "I5"
    I6 = "I6"
    I7 = "I7"
    I8 = "I8"
    I9 = "I9"


READER_DISAGREEMENT = "reader-disagreement"
"""Report category for two readers returning different rows for one snapshot."""
