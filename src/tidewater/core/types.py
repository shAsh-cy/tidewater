"""Plain value types describing table contents. No I/O."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class FileContent(StrEnum):
    DATA = "data"
    POSITION_DELETES = "position-deletes"
    EQUALITY_DELETES = "equality-deletes"
    DELETION_VECTOR = "deletion-vector"


class OpKind(StrEnum):
    COMPACT = "compact"
    EXPIRE = "expire"
    ORPHANS = "orphans"
    DANGLING = "dangling"


class Phase(StrEnum):
    """Phases a maintenance run passes through, in order. Other commits may land between any two."""

    PLAN = "plan"
    READ = "read"
    WRITE = "write"
    VALIDATE = "validate"
    COMMIT = "commit"
    CLEANUP = "cleanup"


PHASE_ORDER: tuple[Phase, ...] = (Phase.PLAN, Phase.READ, Phase.WRITE, Phase.VALIDATE, Phase.COMMIT, Phase.CLEANUP)


@dataclass(frozen=True, slots=True)
class FileMetrics:
    """Column metrics carried into manifest entries. Keys are Iceberg field ids."""

    column_sizes: Mapping[int, int] = field(default_factory=dict)
    value_counts: Mapping[int, int] = field(default_factory=dict)
    null_value_counts: Mapping[int, int] = field(default_factory=dict)
    nan_value_counts: Mapping[int, int] = field(default_factory=dict)
    lower_bounds: Mapping[int, bytes] = field(default_factory=dict)
    upper_bounds: Mapping[int, bytes] = field(default_factory=dict)
    split_offsets: tuple[int, ...] | None = None
    sort_order_id: int | None = None


@dataclass(frozen=True, slots=True)
class FileRef:
    """One live manifest entry: a data file, a delete file or a deletion vector.

    ``data_sequence_number`` is the inherited or explicit data sequence number used
    for delete applicability (section 3.2). ``partition`` holds the raw partition
    tuple under ``spec_id``; ``partition_path`` is its display form
    (for example ``ts_day=2026-12-01``, or ``""`` when unpartitioned).
    ``unpartitioned_spec`` is True when the spec has no field or only void transforms; the
    partition tuple of such a spec can still hold one null per removed field.
    """

    path: str
    content: FileContent
    spec_id: int
    partition: tuple[Any, ...]
    partition_path: str
    record_count: int
    size_bytes: int
    data_sequence_number: int
    file_sequence_number: int | None = None
    added_snapshot_id: int | None = None
    equality_ids: tuple[int, ...] = ()
    referenced_data_file: str | None = None
    content_offset: int | None = None
    content_size_bytes: int | None = None
    file_format: str = "PARQUET"
    metrics: FileMetrics | None = field(default=None, compare=False, hash=False)
    unpartitioned_spec: bool = field(default=False, compare=False, hash=False)

    @property
    def is_data(self) -> bool:
        return self.content is FileContent.DATA

    @property
    def is_delete(self) -> bool:
        return self.content is not FileContent.DATA


DeleteRef = FileRef
"""A FileRef whose content is not DATA. Kept as an alias so signatures read clearly."""


@dataclass(frozen=True, slots=True)
class ManifestRef:
    path: str
    size_bytes: int
    content: str  # "data" or "deletes"
    spec_id: int
    sequence_number: int
    min_sequence_number: int
    added_snapshot_id: int | None
    added_files: int
    existing_files: int
    deleted_files: int


@dataclass(frozen=True, slots=True)
class TableView:
    """The live contents of one snapshot of one table."""

    identifier: str
    location: str
    format_version: int
    snapshot_id: int | None
    sequence_number: int
    manifest_list: str | None
    data_files: tuple[FileRef, ...] = ()
    delete_files: tuple[FileRef, ...] = ()
    manifests: tuple[ManifestRef, ...] = ()

    def data_by_path(self) -> dict[str, FileRef]:
        return {f.path: f for f in self.data_files}


@dataclass(frozen=True, slots=True)
class ObjectInfo:
    """Listing entry for one stored object. ``created_ms`` is the object's creation time."""

    path: str
    size_bytes: int
    created_ms: int


@dataclass(frozen=True, slots=True)
class SnapshotChange:
    """A change to commit as one snapshot on one branch.

    ``add`` entries with ``data_sequence_number >= 0`` and ``explicit_sequence=True`` keep
    that number (used for rewrites, section 3.3); otherwise they inherit the new snapshot's.
    ``remove`` lists live paths (data or delete files) whose entries become DELETED.
    ``validation`` is ``None`` for plain writer commits.
    """

    operation: str  # iceberg snapshot operation: append | replace | overwrite | delete
    add: tuple[FileRef, ...] = ()
    remove: tuple[str, ...] = ()
    explicit_sequence: bool = False
    validation: RewriteValidation | None = None
    summary: dict[str, str] = field(default_factory=dict)
    branch: str = "main"


@dataclass(frozen=True, slots=True)
class RewriteValidation:
    """Section 3.3 validation inputs: the starting snapshot and the files the work depends on.

    ``group_paths`` are data files being replaced. ``removed_delete_paths`` are delete
    files being dropped; a concurrent commit that removed any of them is a conflict.
    ``assumed_gone_paths`` are data files that were live at the starting snapshot and that
    the change takes to be removed since (an earlier commit of the same run rewrote them),
    which is why a delete that applied to them can be dropped. The commit is a conflict
    unless each of them was removed after the starting snapshot and not added again.
    """

    starting_snapshot_id: int
    group_paths: frozenset[str]
    removed_delete_paths: frozenset[str] = frozenset()
    check_new_deletes: bool = True
    assumed_gone_paths: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class CommitResult:
    snapshot_id: int
    sequence_number: int
    attempts: int
    attempt_id: str
    resolved_ambiguity: bool = False
    written_metadata_paths: tuple[str, ...] = ()
