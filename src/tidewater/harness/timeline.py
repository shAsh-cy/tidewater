"""Steps and frames in the shape of the report schema (``Step``, ``Frame``, ``Totals``)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypedDict, Unpack

from tidewater.harness.invariants import Violation
from tidewater.harness.journal import RequestTally
from tidewater.harness.manifests import SnapshotFiles
from tidewater.harness.publictext import public_text
from tidewater.harness.readers import FileScan


class Lane(StrEnum):
    """Who acted in a step of the timeline."""

    WRITER = "writer"
    MAINTAINER = "maintainer"
    STORAGE = "storage"


OUTCOME_OK = "ok"
OUTCOME_CRASHED = "crashed"
OUTCOME_FAILED = "failed"
OUTCOME_COMMITTED = "committed"


@dataclass(slots=True)
class Effect:
    """What one operation did, filled in while it runs and turned into a ``Step`` afterwards."""

    lane: Lane
    op: str
    by: str
    outcome: str = OUTCOME_OK
    reason: str = ""
    phase: str | None = None
    partition: str | None = None
    snapshot_id: int | None = None
    deleted_objects: int = 0
    amount_ms: int | None = None
    skipped: bool = False
    force_check: bool = False
    violations: list[Violation] = field(default_factory=list)

    def skip(self, reason: str) -> Effect:
        self.skipped = True
        self.reason = f"skipped: {reason}"
        return self


@dataclass(frozen=True, slots=True)
class SnapshotCounts:
    added_data_files: int = 0
    added_delete_files: int = 0
    removed_data_files: int = 0
    removed_delete_files: int = 0


class StepFacts(TypedDict):
    """What the world knows about a step beside its effect."""

    sim_time_ms: int
    snapshot_seq: int | None
    counts: SnapshotCounts
    violation: bool


def step_document(index: int, effect: Effect, **facts: Unpack[StepFacts]) -> dict[str, Any]:
    """One ``Step`` of the report schema."""
    counts = facts["counts"]
    document: dict[str, Any] = {
        "index": index,
        "lane": effect.lane,
        "op": effect.op,
        "by": effect.by,
        "phase": effect.phase,
        "outcome": effect.outcome,
        "reason": public_text(effect.reason),
        "partition": effect.partition,
        "snapshot_id": str(effect.snapshot_id) if effect.snapshot_id is not None else None,
        "snapshot_seq": facts["snapshot_seq"],
        "sim_time_ms": facts["sim_time_ms"],
        "added_data_files": counts.added_data_files,
        "added_delete_files": counts.added_delete_files,
        "removed_data_files": counts.removed_data_files,
        "removed_delete_files": counts.removed_delete_files,
        "deleted_objects": effect.deleted_objects,
        "violation": facts["violation"],
    }
    if effect.amount_ms is not None:
        document["amount_ms"] = effect.amount_ms
    return document


class FrameBuilder:
    """Builds ``Frame`` documents; data files keep one small integer id for the whole scenario."""

    def __init__(self) -> None:
        self._file_ids: dict[str, int] = {}

    def _file_id(self, path: str) -> int:
        return self._file_ids.setdefault(path, len(self._file_ids) + 1)

    def frame(
        self,
        step: dict[str, Any],
        files: SnapshotFiles | None,
        scans: Sequence[FileScan],
        tallies: Sequence[RequestTally],
    ) -> dict[str, Any]:
        partitions: dict[str, list[list[int]]] = {}
        for scanned in scans:
            entry = scanned.entry
            box = [
                self._file_id(entry.path),
                entry.size_bytes,
                entry.record_count,
                scanned.deleted_rows,
                scanned.delete_files,
            ]
            partitions.setdefault(entry.partition_path, []).append(box)
        live = files.live_entries if files is not None else ()
        totals = {
            "data_files": sum(1 for entry in live if entry.is_data),
            "delete_files": sum(1 for entry in live if not entry.is_data),
            "manifests": len(files.manifests) if files is not None else 0,
            "bytes": sum(entry.size_bytes for entry in live),
            "class_a": sum(tally.requests.class_a for tally in tallies),
            "class_b": sum(tally.requests.class_b for tally in tallies),
            "free_ops": sum(tally.requests.free_ops for tally in tallies),
        }
        return {
            "step": step,
            "partitions": [{"partition": name, "files": partitions[name]} for name in sorted(partitions)],
            "totals": totals,
        }
