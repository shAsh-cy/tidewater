"""The harness's own reader for manifest lists and manifests, written on fastavro.

The checks must not depend on the code they check. ``tidewater.iceberg`` (metadata views,
reachability, the delete index, the scan) is the code under test and is patched by the
mutant suite, so this module parses the Avro files itself and applies sequence number
inheritance itself (docs/adr/0031).
"""

from __future__ import annotations

import datetime as dt
import io
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import fastavro
from pyiceberg.table.snapshots import Snapshot

from tidewater.core.protocols import ObjectStore

STATUS_EXISTING = 0
STATUS_ADDED = 1
STATUS_DELETED = 2
CONTENT_DATA = 0
CONTENT_POSITION_DELETES = 1
CONTENT_EQUALITY_DELETES = 2
_EPOCH = dt.date(1970, 1, 1)

PartitionValues = tuple[tuple[str, Any], ...]


@dataclass(frozen=True, slots=True)
class ManifestInfo:
    """One row of a manifest list."""

    path: str
    length: int
    content: int
    spec_id: int
    sequence_number: int
    min_sequence_number: int
    added_snapshot_id: int | None
    added_files: int | None
    existing_files: int | None
    deleted_files: int | None


@dataclass(frozen=True, slots=True)
class Entry:
    """One manifest entry with inherited sequence numbers and snapshot id filled in."""

    status: int
    snapshot_id: int | None
    sequence_number: int | None
    file_sequence_number: int | None
    content: int
    path: str
    partition: PartitionValues
    spec_id: int
    record_count: int
    size_bytes: int
    equality_ids: tuple[int, ...]
    manifest_path: str
    partition_path: str = ""

    @property
    def live(self) -> bool:
        return self.status != STATUS_DELETED

    @property
    def is_data(self) -> bool:
        return self.content == CONTENT_DATA

    @property
    def partition_key(self) -> tuple[int, PartitionValues]:
        return (self.spec_id, self.partition)


def _plain(value: Any) -> Any:
    """Partition values in a form that compares with file contents: dates as day ordinals."""
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return (value - _EPOCH).days
    return value


@dataclass(frozen=True, slots=True)
class SnapshotFiles:
    """Everything one snapshot's manifest list names, entries of every status included."""

    snapshot_id: int
    sequence_number: int
    manifest_list: str
    manifests: tuple[ManifestInfo, ...]
    entries: tuple[Entry, ...]

    @property
    def live_entries(self) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries if entry.live)

    @property
    def data_files(self) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries if entry.live and entry.is_data)

    @property
    def delete_files(self) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries if entry.live and not entry.is_data)


def _manifest_info(record: dict[str, Any]) -> ManifestInfo:
    return ManifestInfo(
        path=record["manifest_path"],
        length=record["manifest_length"],
        content=record.get("content") or 0,
        spec_id=record["partition_spec_id"],
        sequence_number=record.get("sequence_number") or 0,
        min_sequence_number=record.get("min_sequence_number") or 0,
        added_snapshot_id=record.get("added_snapshot_id"),
        added_files=record.get("added_files_count"),
        existing_files=record.get("existing_files_count"),
        deleted_files=record.get("deleted_files_count"),
    )


def _entry(record: dict[str, Any], manifest: ManifestInfo) -> Entry:
    status = record["status"]
    inherits = manifest.sequence_number == 0 or status == STATUS_ADDED
    sequence = record.get("sequence_number")
    file_sequence = record.get("file_sequence_number")
    snapshot_id = record.get("snapshot_id")
    data_file = record["data_file"]
    partition = data_file.get("partition") or {}
    return Entry(
        status=status,
        snapshot_id=snapshot_id if snapshot_id is not None else manifest.added_snapshot_id,
        sequence_number=manifest.sequence_number if sequence is None and inherits else sequence,
        file_sequence_number=manifest.sequence_number if file_sequence is None and inherits else file_sequence,
        content=data_file.get("content") or 0,
        path=data_file["file_path"],
        partition=tuple((name, _plain(value)) for name, value in partition.items()),
        spec_id=manifest.spec_id,
        record_count=data_file["record_count"],
        size_bytes=data_file["file_size_in_bytes"],
        equality_ids=tuple(data_file.get("equality_ids") or ()),
        manifest_path=manifest.path,
        partition_path="/".join(f"{name}={value}" for name, value in partition.items()),
    )


def _records(data: bytes) -> Iterable[dict[str, Any]]:
    return fastavro.reader(io.BytesIO(data))  # type: ignore[no-any-return]  # fastavro is untyped


class ManifestStore:
    """Parses manifest lists and manifests of one warehouse. Parsed manifests are kept.

    Manifests are immutable once written, so a parsed manifest is reused for every snapshot
    that carries it. ``forget`` drops everything, for callers that changed files in place.
    """

    def __init__(self, store: ObjectStore) -> None:
        self._store = store
        self._lists: dict[str, tuple[ManifestInfo, ...]] = {}
        self._entries: dict[str, tuple[Entry, ...]] = {}

    def forget(self) -> None:
        self._lists.clear()
        self._entries.clear()

    def manifests(self, manifest_list: str) -> tuple[ManifestInfo, ...]:
        cached = self._lists.get(manifest_list)
        if cached is None:
            cached = tuple(_manifest_info(record) for record in _records(self._store.get(manifest_list)))
            self._lists[manifest_list] = cached
        return cached

    def entries(self, manifest: ManifestInfo) -> tuple[Entry, ...]:
        cached = self._entries.get(manifest.path)
        if cached is None:
            cached = tuple(_entry(record, manifest) for record in _records(self._store.get(manifest.path)))
            self._entries[manifest.path] = cached
        return cached

    def snapshot(self, snapshot: Snapshot) -> SnapshotFiles:
        manifests = self.manifests(snapshot.manifest_list)
        entries = tuple(entry for manifest in manifests for entry in self.entries(manifest))
        return SnapshotFiles(
            snapshot_id=snapshot.snapshot_id,
            sequence_number=snapshot.sequence_number or 0,
            manifest_list=snapshot.manifest_list,
            manifests=manifests,
            entries=entries,
        )
