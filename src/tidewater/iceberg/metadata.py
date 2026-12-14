"""Reading table contents from metadata: snapshot views and per-snapshot deltas.

Every manifest list and manifest is fetched with one bounded GET through the ObjectStore.
Metadata is untrusted input: sizes and counts are limited, anything malformed raises
UntrustedMetadataError, and nothing outside the table location is read.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pyiceberg.manifest import ManifestEntry, ManifestFile
from pyiceberg.partitioning import PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table.metadata import TableMetadata
from pyiceberg.table.snapshots import Snapshot
from pyiceberg.typedef import Record

from tidewater.core.errors import UntrustedMetadataError, UsageError, ValidationConflictError
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import MAIN_BRANCH, FileRef, ManifestRef, TableView
from tidewater.core.units import MIB
from tidewater.iceberg import compat
from tidewater.iceberg.avro_limits import check_container
from tidewater.iceberg.paths import PathGuard

_PARSE_ERRORS = (ValueError, KeyError, IndexError, TypeError, EOFError, AttributeError, struct.error, zlib.error)


def head_snapshot_id(state: TableState) -> int | None:
    """The snapshot ``main`` points at, or None for a table without one."""
    reference = state.metadata.refs.get(MAIN_BRANCH)
    return reference.snapshot_id if reference is not None else None


@dataclass(frozen=True, slots=True)
class MetadataLimits:
    """Upper bounds on what one metadata read may fetch or hold.

    The byte limits bound what is fetched. The count limits and the decoded block limit are
    checked from the Avro block headers before anything is decoded, and bound what is held
    in memory: an entry costs a few kilobytes once parsed, whatever it costs on disk.
    """

    max_manifest_list_bytes: int = 64 * MIB
    max_manifests_per_list: int = 100_000
    max_manifest_bytes: int = 256 * MIB
    max_entries_per_manifest: int = 500_000
    max_decoded_block_bytes: int = 256 * MIB


DEFAULT_LIMITS = MetadataLimits()


@dataclass(frozen=True, slots=True)
class SnapshotDelta:
    """What one snapshot changed: the files it added and the paths it removed."""

    snapshot_id: int
    sequence_number: int
    operation: str
    added: tuple[FileRef, ...] = ()
    removed: tuple[str, ...] = ()


@dataclass(slots=True)
class SnapshotMemo:
    """What a run has already read about committed snapshots, kept across table loads.

    A committed snapshot never changes, so neither does its delta nor its manifest list, and
    nothing here is ever invalidated. ``deltas`` is keyed by manifest list location and
    holds the snapshots of the lineage validated last. ``head_list`` is the one manifest
    list read last, and ``head_entries`` the manifests added by the snapshot whose delta was
    read last: validation ends on the head, and the commit that follows builds on that same
    list and often rewrites one of those manifests. ``moved`` maps a manifest this run
    rewrote to the manifest that replaced it.
    """

    deltas: dict[str, SnapshotDelta] = field(default_factory=dict)
    head_list: tuple[str, list[ManifestFile]] | None = None
    head_entries: dict[str, list[ManifestEntry]] = field(default_factory=dict)
    moved: dict[str, str] = field(default_factory=dict)

    def current_manifest(self, location: str) -> str:
        """Where the entries of ``location`` are now, following this run's own rewrites."""
        while location in self.moved:
            location = self.moved[location]
        return location


@dataclass(slots=True)
class MetadataReader:
    """Fetches and parses manifest lists and manifests of one table within the limits.

    Parsed manifests are kept for the lifetime of the reader, so a manifest shared by many
    snapshots is fetched once. Create one reader per operation. A ``memo`` handed in by the
    caller outlives the reader and carries what it learned to the next one.

    Reads are confined to the table location: a manifest list or manifest is fetched, and a
    data or delete file is handed out as a ``FileRef``, only when its location passes the
    path guard. Metadata that points anywhere else raises PathSafetyError.
    """

    metadata: TableMetadata
    store: ObjectStore
    limits: MetadataLimits = DEFAULT_LIMITS
    memo: SnapshotMemo = field(default_factory=SnapshotMemo)
    _entries: dict[str, list[ManifestEntry]] = field(default_factory=dict)
    _guard: PathGuard = field(init=False)
    _avro: compat.EntryReaders = field(init=False, default_factory=dict)
    _specs: Mapping[int, PartitionSpec] = field(init=False)
    _schema: Schema = field(init=False)
    _partition_paths: dict[tuple[int, tuple[Any, ...]], str] = field(init=False, default_factory=dict)
    _checked_directories: set[str] = field(init=False, default_factory=set)

    def __post_init__(self) -> None:
        self._guard = PathGuard(self.metadata.location)
        self._specs = self.metadata.specs()
        self._schema = self.metadata.schema()

    def for_metadata(self, metadata: TableMetadata) -> MetadataReader:
        """A reader of another version of the same table's metadata that shares every
        manifest this one has parsed. A manifest never changes, whichever version names it."""
        return MetadataReader(metadata, self.store, self.limits, self.memo, self._entries)

    def manifest_list(self, snapshot: Snapshot) -> list[ManifestFile]:
        location = snapshot.manifest_list
        if not location:
            raise UntrustedMetadataError(f"snapshot {snapshot.snapshot_id} has no manifest list")
        if self.memo.head_list is not None and self.memo.head_list[0] == location:
            self._guard.check(location)
            return self.memo.head_list[1]
        manifests = self._read_manifest_list(location)
        self.memo.head_list = (location, manifests)
        return manifests

    def _read_manifest_list(self, location: str) -> list[ManifestFile]:
        data = self._fetch(location, self.limits.max_manifest_list_bytes, "manifest list")
        limit = self.limits.max_manifests_per_list
        check_container(
            location,
            data,
            kind="manifest list",
            max_records=limit,
            max_block_bytes=self.limits.max_decoded_block_bytes,
        )
        return _parsed(location, lambda: compat.parse_manifest_list(location, data, limit))

    def entries(self, manifest: ManifestFile) -> list[ManifestEntry]:
        """Entries of every status, with inherited sequence numbers and snapshot ids."""
        location = manifest.manifest_path
        cached = self._entries.get(location)
        if cached is not None:
            return cached
        remembered = self.memo.head_entries.get(location)
        if remembered is not None:
            self._guard.check(location)
            self._entries[location] = remembered
            return remembered
        data = self._fetch(location, self.limits.max_manifest_bytes, "manifest")
        limit = self.limits.max_entries_per_manifest
        check_container(
            location, data, kind="manifest", max_records=limit, max_block_bytes=self.limits.max_decoded_block_bytes
        )
        entries = _parsed(location, lambda: compat.parse_manifest(manifest, data, limit, self._avro))
        self._entries[location] = entries
        return entries

    def file_ref(self, entry: ManifestEntry) -> FileRef:
        spec_id = entry.data_file.spec_id
        spec = self._specs.get(spec_id)
        if spec is None:
            raise UntrustedMetadataError(f"manifest entry {entry.data_file.file_path} uses unknown spec {spec_id}")
        location = entry.data_file.file_path
        self._guard.check_file(location, self._checked_directories)
        try:
            return compat.file_ref_from_entry(entry, spec, self._partition_path)
        except UntrustedMetadataError:
            raise
        except _PARSE_ERRORS as err:
            raise UntrustedMetadataError(f"cannot read {location}: {type(err).__name__}: {err}") from err

    def _partition_path(self, spec: PartitionSpec, partition: tuple[Any, ...], record: Record) -> str:
        """The display path of a partition, rendered once for all the files that share it."""
        key = (spec.spec_id, partition)
        path = self._partition_paths.get(key)
        if path is None:
            path = self._partition_paths[key] = compat.partition_path(spec, self._schema, record)
        return path

    def _fetch(self, location: str, limit: int, kind: str) -> bytes:
        self._guard.check(location)
        data = self.store.get_range(location, 0, limit + 1)
        if len(data) > limit:
            raise UntrustedMetadataError(f"{kind} {location} is larger than the limit of {limit} bytes")
        return data


def _parsed[T](location: str, parse: Callable[[], T]) -> T:
    try:
        result = parse()
    except UntrustedMetadataError:
        raise
    except _PARSE_ERRORS as err:
        raise UntrustedMetadataError(f"cannot read {location}: {type(err).__name__}: {err}") from err
    return result


def manifest_ref(manifest: ManifestFile) -> ManifestRef:
    return ManifestRef(
        path=manifest.manifest_path,
        size_bytes=manifest.manifest_length,
        content=compat.manifest_content(manifest),
        spec_id=manifest.partition_spec_id,
        sequence_number=manifest.sequence_number,
        min_sequence_number=manifest.min_sequence_number,
        added_snapshot_id=manifest.added_snapshot_id,
        added_files=manifest.added_files_count or 0,
        existing_files=manifest.existing_files_count or 0,
        deleted_files=manifest.deleted_files_count or 0,
    )


def resolve_snapshot(
    metadata: TableMetadata, snapshot_id: int | None = None, ref: str = MAIN_BRANCH
) -> Snapshot | None:
    """The snapshot to read: ``snapshot_id`` when given, otherwise the head of ``ref``.

    Returns None for a table without snapshots read through ``main``. An unknown snapshot id
    or an unknown ref other than ``main`` raises UsageError.
    """
    if snapshot_id is not None:
        snapshot = metadata.snapshot_by_id(snapshot_id)
        if snapshot is None:
            raise UsageError(f"snapshot {snapshot_id} is not in the table metadata")
        return snapshot
    reference = metadata.refs.get(ref)
    if reference is None:
        if ref == MAIN_BRANCH:
            return None
        raise UsageError(f"ref {ref!r} is not in the table metadata")
    snapshot = metadata.snapshot_by_id(reference.snapshot_id)
    if snapshot is None:
        raise UntrustedMetadataError(f"ref {ref!r} points at missing snapshot {reference.snapshot_id}")
    return snapshot


@dataclass(frozen=True, slots=True)
class LocatedView:
    """A view, and for each of its live files the manifest its entry was read from.

    A commit that removes some of the files can be told where they are
    (``Committer.commit(located=...)``) and then opens those manifests only.
    """

    view: TableView
    manifest_of: Mapping[str, str]


def load_located_view(
    reader: MetadataReader, identifier: str, snapshot_id: int | None = None, ref: str = MAIN_BRANCH
) -> LocatedView:
    """The live data files and delete files of one snapshot, for format v1, v2 and v3.

    The manifest list is read through ``reader``, so a reader that carries a committer's
    memo leaves the list there for the first commit to build on.
    """
    metadata = reader.metadata
    snapshot = resolve_snapshot(metadata, snapshot_id, ref)
    if snapshot is None:
        return LocatedView(TableView(identifier, metadata.location, metadata.format_version, None, 0, None), {})
    manifests = reader.manifest_list(snapshot)
    data_files: list[FileRef] = []
    delete_files: list[FileRef] = []
    manifest_of: dict[str, str] = {}
    for manifest in manifests:
        target = delete_files if compat.manifest_content(manifest) == compat.MANIFEST_CONTENT_DELETES else data_files
        first = len(target)
        target.extend(reader.file_ref(entry) for entry in reader.entries(manifest) if compat.is_live(entry))
        for position in range(first, len(target)):
            manifest_of.setdefault(target[position].path, manifest.manifest_path)
    view = TableView(
        identifier=identifier,
        location=metadata.location,
        format_version=metadata.format_version,
        snapshot_id=snapshot.snapshot_id,
        sequence_number=snapshot.sequence_number or 0,
        manifest_list=snapshot.manifest_list,
        data_files=tuple(data_files),
        delete_files=tuple(delete_files),
        manifests=tuple(manifest_ref(manifest) for manifest in manifests),
    )
    return LocatedView(view, manifest_of)


def load_view(
    state: TableState,
    store: ObjectStore,
    snapshot_id: int | None = None,
    ref: str = MAIN_BRANCH,
    *,
    limits: MetadataLimits = DEFAULT_LIMITS,
) -> TableView:
    """The view of ``load_located_view`` without the manifest locations."""
    return load_located_view(MetadataReader(state.metadata, store, limits), state.identifier, snapshot_id, ref).view


def lineage_since(metadata: TableMetadata, starting_snapshot_id: int, head_snapshot_id: int) -> list[Snapshot]:
    """Snapshots after ``starting_snapshot_id`` up to ``head_snapshot_id``, oldest first.

    Raises ValidationConflictError when the starting snapshot is not an ancestor of the head
    (it was expired, or the branch was replaced).
    """
    chain: list[Snapshot] = []
    current: int | None = head_snapshot_id
    while current is not None and current != starting_snapshot_id:
        snapshot = metadata.snapshot_by_id(current)
        if snapshot is None or len(chain) > len(metadata.snapshots):
            current = None
            break
        chain.append(snapshot)
        current = snapshot.parent_snapshot_id
    if current is None:
        raise ValidationConflictError(
            f"starting snapshot {starting_snapshot_id} is not an ancestor of {head_snapshot_id}",
            conflicting_snapshot_id=head_snapshot_id,
        )
    chain.reverse()
    return chain


def added_since(reader: MetadataReader, starting_snapshot_id: int, head_snapshot_id: int) -> list[SnapshotDelta]:
    """What each snapshot after the starting snapshot changed, oldest first.

    For every snapshot between start (exclusive) and head (inclusive) this reads that
    snapshot's manifest list and only the manifests the snapshot itself added. An entry
    belongs to the snapshot's delta when the snapshot wrote it: ADDED entries are added
    files, DELETED entries are removed paths. EXISTING entries are carried and ignored.

    A delta already in the reader's memo is not read again. The memo is then cut down to
    this lineage, so it holds no more than the snapshots since the starting one.
    """
    known = reader.memo.deltas
    lineage: dict[str, SnapshotDelta] = {}
    for snapshot in lineage_since(reader.metadata, starting_snapshot_id, head_snapshot_id):
        delta = known.get(snapshot.manifest_list or "")
        if delta is None or delta.snapshot_id != snapshot.snapshot_id:
            delta = _delta_of(reader, snapshot)
        lineage[snapshot.manifest_list or ""] = delta
    reader.memo.deltas = lineage
    return list(lineage.values())


def _delta_of(reader: MetadataReader, snapshot: Snapshot) -> SnapshotDelta:
    added: list[FileRef] = []
    removed: list[str] = []
    own_manifests: dict[str, list[ManifestEntry]] = {}
    for manifest in reader.manifest_list(snapshot):
        if manifest.added_snapshot_id != snapshot.snapshot_id:
            continue
        own_manifests[manifest.manifest_path] = reader.entries(manifest)
        for entry in own_manifests[manifest.manifest_path]:
            if entry.snapshot_id != snapshot.snapshot_id:
                continue
            if compat.is_added(entry):
                added.append(reader.file_ref(entry))
            elif not compat.is_live(entry):
                removed.append(entry.data_file.file_path)
    reader.memo.head_entries = own_manifests
    return SnapshotDelta(
        snapshot_id=snapshot.snapshot_id,
        sequence_number=snapshot.sequence_number or 0,
        operation=str(snapshot.summary.operation.value) if snapshot.summary is not None else "",
        added=tuple(added),
        removed=tuple(removed),
    )
