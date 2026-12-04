"""Table health from metadata: file sizes, delete pressure, snapshots and manifests."""

from __future__ import annotations

import bisect
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from tidewater.core.protocols import Stage
from tidewater.core.types import FileContent, FileRef
from tidewater.engine.config import MIB
from tidewater.engine.context import EngineContext
from tidewater.engine.planner import Candidate, describe_files
from tidewater.iceberg.metadata import load_view

SIZE_EDGES_BYTES: tuple[int, ...] = (MIB, 8 * MIB, 32 * MIB, 64 * MIB, 128 * MIB, 512 * MIB)
SIZE_LABELS: tuple[str, ...] = (
    "under 1 MiB",
    "1 to 8 MiB",
    "8 to 32 MiB",
    "32 to 64 MiB",
    "64 to 128 MiB",
    "128 to 512 MiB",
    "512 MiB and over",
)


def size_bucket(size_bytes: int) -> str:
    return SIZE_LABELS[bisect.bisect_right(SIZE_EDGES_BYTES, size_bytes)]


@dataclass(frozen=True, slots=True)
class PartitionHealth:
    partition_path: str
    data_files: int
    data_bytes: int
    rows: int
    size_histogram: dict[str, int]
    delete_files: int
    position_delete_files: int
    equality_delete_files: int
    estimated_deleted_row_ratio: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "partition_path": self.partition_path,
            "data_files": self.data_files,
            "data_bytes": self.data_bytes,
            "rows": self.rows,
            "size_histogram": dict(self.size_histogram),
            "delete_files": self.delete_files,
            "position_delete_files": self.position_delete_files,
            "equality_delete_files": self.equality_delete_files,
            "estimated_deleted_row_ratio": self.estimated_deleted_row_ratio,
        }


@dataclass(frozen=True, slots=True)
class TableHealth:
    """``snapshot ages`` are measured against the context clock at inspection time."""

    table: str
    location: str
    format_version: int
    current_snapshot_id: int | None
    snapshot_count: int
    oldest_snapshot_age_ms: int | None
    newest_snapshot_age_ms: int | None
    manifest_count: int
    data_files: int
    data_bytes: int
    delete_files: int
    partitions: tuple[PartitionHealth, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "location": self.location,
            "format_version": self.format_version,
            "current_snapshot_id": self.current_snapshot_id,
            "snapshot_count": self.snapshot_count,
            "oldest_snapshot_age_ms": self.oldest_snapshot_age_ms,
            "newest_snapshot_age_ms": self.newest_snapshot_age_ms,
            "manifest_count": self.manifest_count,
            "data_files": self.data_files,
            "data_bytes": self.data_bytes,
            "delete_files": self.delete_files,
            "partitions": [partition.to_dict() for partition in self.partitions],
        }


def _partition_health(
    partition_path: str, described: list[Candidate], delete_files: dict[str, FileRef]
) -> PartitionHealth:
    rows = sum(candidate.file.record_count for candidate in described)
    deleted = sum(candidate.file.record_count * candidate.delete_ratio for candidate in described)
    kinds = Counter(delete.content for delete in delete_files.values())
    return PartitionHealth(
        partition_path=partition_path,
        data_files=len(described),
        data_bytes=sum(candidate.file.size_bytes for candidate in described),
        rows=rows,
        size_histogram=dict(Counter(size_bucket(candidate.file.size_bytes) for candidate in described)),
        delete_files=len(delete_files),
        position_delete_files=kinds[FileContent.POSITION_DELETES] + kinds[FileContent.DELETION_VECTOR],
        equality_delete_files=kinds[FileContent.EQUALITY_DELETES],
        estimated_deleted_row_ratio=deleted / rows if rows else 0.0,
    )


def inspect_table(ctx: EngineContext, identifier: str) -> TableHealth:
    """Read the current snapshot's manifests once and summarize them per partition.

    A partition's delete files are those that apply to at least one of its data files, so a
    global equality delete counts in every partition it reaches.
    """
    with ctx.meter.scope("inspect", Stage.PLAN):
        state = ctx.catalog.load(identifier)
        view = load_view(state, ctx.store)
    described: dict[str, list[Candidate]] = defaultdict(list)
    deletes: dict[str, dict[str, FileRef]] = defaultdict(dict)
    for candidate in describe_files(view, None):
        path = candidate.file.partition_path
        described[path].append(candidate)
        deletes[path].update({delete.path: delete for delete in candidate.deletes})
    now_ms = ctx.clock.now_ms()
    stamps = [snapshot.timestamp_ms for snapshot in state.metadata.snapshots]
    return TableHealth(
        table=identifier,
        location=state.metadata.location,
        format_version=state.metadata.format_version,
        current_snapshot_id=view.snapshot_id,
        snapshot_count=len(stamps),
        oldest_snapshot_age_ms=now_ms - min(stamps) if stamps else None,
        newest_snapshot_age_ms=now_ms - max(stamps) if stamps else None,
        manifest_count=len(view.manifests),
        data_files=len(view.data_files),
        data_bytes=sum(file.size_bytes for file in view.data_files),
        delete_files=len(view.delete_files),
        partitions=tuple(_partition_health(path, described[path], deletes[path]) for path in sorted(described)),
    )
