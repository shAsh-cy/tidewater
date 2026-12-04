"""Invariant identifiers used in reports, UI and injected-bug tables."""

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


INVARIANT_TITLES: dict[InvariantId, str] = {
    InvariantId.I1: "Logical content",
    InvariantId.I2: "Time travel",
    InvariantId.I3: "No live file is missing",
    InvariantId.I4: "Orphan safety",
    InvariantId.I5: "No resurrection",
    InvariantId.I6: "Row lineage (v3)",
    InvariantId.I7: "Metadata validity",
    InvariantId.I8: "Honest outcome",
    InvariantId.I9: "Reclamation accounting",
}

READER_DISAGREEMENT = "reader-disagreement"
"""Report category for two readers returning different rows for one snapshot."""
