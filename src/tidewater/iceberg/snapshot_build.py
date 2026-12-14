"""Building one snapshot attempt: manifests, manifest list and summary (format v2).

The builder works on the head it is given. Untouched manifests are carried forward as they
are. A manifest that holds a removed path is rewritten: surviving entries become EXISTING
with their original sequence numbers and snapshot ids, removed ones become DELETED. Added
files go into one new manifest per content type and spec.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pyiceberg.manifest import DataFile, ManifestEntry, ManifestFile
from pyiceberg.partitioning import PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table.snapshots import Snapshot

from tidewater.core.errors import UsageError, ValidationConflictError
from tidewater.core.protocols import IdSource
from tidewater.core.types import FileContent, FileRef, SnapshotChange
from tidewater.iceberg import compat
from tidewater.iceberg.metadata import MetadataReader
from tidewater.iceberg.paths import PathGuard
from tidewater.store.fileio import StoreFileIO

METADATA_PATH_PROPERTY = "write.metadata.path"

_TOTALS: tuple[tuple[str, str, str], ...] = (
    ("total-data-files", "added_data_files", "deleted_data_files"),
    ("total-delete-files", "added_delete_files", "removed_delete_files"),
    ("total-records", "added_records", "deleted_records"),
    ("total-files-size", "added_files_size", "removed_files_size"),
    ("total-position-deletes", "added_position_deletes", "removed_position_deletes"),
    ("total-equality-deletes", "added_equality_deletes", "removed_equality_deletes"),
)
_COUNTS: tuple[tuple[str, str], ...] = (
    ("added-data-files", "added_data_files"),
    ("deleted-data-files", "deleted_data_files"),
    ("added-records", "added_records"),
    ("deleted-records", "deleted_records"),
    ("added-delete-files", "added_delete_files"),
    ("removed-delete-files", "removed_delete_files"),
    ("added-position-delete-files", "added_position_delete_files"),
    ("removed-position-delete-files", "removed_position_delete_files"),
    ("added-equality-delete-files", "added_equality_delete_files"),
    ("removed-equality-delete-files", "removed_equality_delete_files"),
    ("added-position-deletes", "added_position_deletes"),
    ("removed-position-deletes", "removed_position_deletes"),
    ("added-equality-deletes", "added_equality_deletes"),
    ("removed-equality-deletes", "removed_equality_deletes"),
    ("added-files-size", "added_files_size"),
    ("removed-files-size", "removed_files_size"),
)


@dataclass(slots=True)
class WrittenTally:
    """Counts of the manifest entries actually written as ADDED or DELETED in one attempt."""

    added_data_files: int = 0
    deleted_data_files: int = 0
    added_records: int = 0
    deleted_records: int = 0
    added_delete_files: int = 0
    removed_delete_files: int = 0
    added_position_delete_files: int = 0
    removed_position_delete_files: int = 0
    added_equality_delete_files: int = 0
    removed_equality_delete_files: int = 0
    added_position_deletes: int = 0
    removed_position_deletes: int = 0
    added_equality_deletes: int = 0
    removed_equality_deletes: int = 0
    added_files_size: int = 0
    removed_files_size: int = 0

    def count_added(self, data_file: DataFile) -> None:
        """Call for each entry written with status ADDED."""
        self.added_files_size += data_file.file_size_in_bytes
        content = compat.content_of(data_file)
        if content is FileContent.DATA:
            self.added_data_files += 1
            self.added_records += data_file.record_count
            return
        self.added_delete_files += 1
        if content is FileContent.EQUALITY_DELETES:
            self.added_equality_delete_files += 1
            self.added_equality_deletes += data_file.record_count
        else:
            self.added_position_delete_files += 1
            self.added_position_deletes += data_file.record_count

    def count_removed(self, data_file: DataFile) -> None:
        """Call for each entry written with status DELETED."""
        self.removed_files_size += data_file.file_size_in_bytes
        content = compat.content_of(data_file)
        if content is FileContent.DATA:
            self.deleted_data_files += 1
            self.deleted_records += data_file.record_count
            return
        self.removed_delete_files += 1
        if content is FileContent.EQUALITY_DELETES:
            self.removed_equality_delete_files += 1
            self.removed_equality_deletes += data_file.record_count
        else:
            self.removed_position_delete_files += 1
            self.removed_position_deletes += data_file.record_count


def summary_counts(
    tally: WrittenTally, parent_summary: Mapping[str, str] | None, *, has_parent: bool
) -> dict[str, str]:
    """Iceberg summary metrics (spec appendix F) from what was written.

    Change counts are written when non-zero. A running total is the parent's total plus
    what was added minus what was removed; it is left out when the parent snapshot exists
    but does not carry that total, because it cannot be derived.
    """
    fields = {key: str(getattr(tally, name)) for key, name in _COUNTS if getattr(tally, name) > 0}
    for key, added_name, removed_name in _TOTALS:
        previous = _previous_total(parent_summary, key, has_parent=has_parent)
        if previous is not None:
            fields[key] = str(previous + getattr(tally, added_name) - getattr(tally, removed_name))
    return fields


def _previous_total(parent_summary: Mapping[str, str] | None, key: str, *, has_parent: bool) -> int | None:
    if not has_parent:
        return 0
    raw = (parent_summary or {}).get(key)
    if raw is None or not raw.isdigit():
        return None
    return int(raw)


def entry_sequence_number(ref: FileRef, *, explicit_sequence: bool) -> int | None:
    """The data sequence number to write for an added file, or None to inherit the snapshot's.

    A rewrite passes ``explicit_sequence`` with the starting snapshot's sequence number so
    that equality deletes committed after the start still apply to the replacement files.
    """
    if explicit_sequence and ref.data_sequence_number >= 0:
        return ref.data_sequence_number
    return None


def snapshot_timestamp_ms(now_ms: int, parent: Snapshot | None) -> int:
    """The clock's time, but always later than the parent snapshot."""
    if parent is None:
        return now_ms
    return max(now_ms, parent.timestamp_ms + 1)


def has_live_files(manifest: ManifestFile) -> bool:
    """False only when the manifest's counts say it holds no ADDED or EXISTING entry."""
    if manifest.added_files_count is None or manifest.existing_files_count is None:
        return True
    return manifest.added_files_count + manifest.existing_files_count > 0


@dataclass(frozen=True, slots=True)
class BuiltSnapshot:
    """``rewritten`` maps each parent manifest the attempt rewrote to the manifest that replaces it."""

    snapshot: Snapshot
    parent_snapshot_id: int | None
    written_paths: tuple[str, ...]
    rewritten: Mapping[str, str] = field(default_factory=dict)


Removals = list[tuple[ManifestFile, frozenset[str]]]
"""Each kept parent manifest, in list order, with the removed paths it holds."""


@dataclass
class SnapshotBuilder:
    """Writes the manifests and the manifest list of one attempt.

    ``reader`` is the reader the attempt was validated with, so a manifest list or manifest
    validation fetched is not fetched again. ``located`` says, for removed paths the caller
    has seen in a manifest, which manifest that was. ``written`` lists every object stored
    so far, so the caller can remove them when the attempt definitely failed.
    """

    reader: MetadataReader
    ids: IdSource
    snapshot_id: int
    located: Mapping[str, str] = field(default_factory=dict)
    written: list[str] = field(default_factory=list)
    tally: WrittenTally = field(default_factory=WrittenTally)
    rewritten: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        metadata = self.reader.metadata
        self._guard = PathGuard(metadata.location)
        self._file_io = StoreFileIO(self.reader.store)
        directory = metadata.properties.get(METADATA_PATH_PROPERTY) or f"{metadata.location.rstrip('/')}/metadata"
        self._metadata_directory = directory.rstrip("/")
        self._manifest_count = 0

    def build(
        self,
        change: SnapshotChange,
        parent: Snapshot | None,
        *,
        timestamp_ms: int,
        attempt_number: int,
        properties: Mapping[str, str],
    ) -> BuiltSnapshot:
        """Write everything for one attempt on top of ``parent`` and return the snapshot."""
        metadata = self.reader.metadata
        self._check_change(change)
        sequence_number = compat.next_sequence_number(metadata)
        parent_manifests = self.reader.manifest_list(parent) if parent is not None else []
        parent_id = parent.snapshot_id if parent is not None else None
        plan = self._plan_removals(parent_manifests, change, parent_id)
        manifests = [self._carry_or_rewrite(manifest, removing) for manifest, removing in plan]
        manifests.extend(self._add_manifests(change, sequence_number))
        location = f"{self._metadata_directory}/snap-{self.snapshot_id}-{attempt_number}-{self.ids.uuid()}.avro"
        self._guard.check(location)
        self.written.append(location)
        compat.write_manifest_list(
            self._file_io.new_output(location), self.snapshot_id, parent_id, sequence_number, manifests
        )
        parent_summary = compat.summary_properties(parent) if parent is not None else None
        summary = {
            **summary_counts(self.tally, parent_summary, has_parent=parent is not None),
            **properties,
        }
        snapshot = compat.new_snapshot(
            compat.SnapshotIdentity(self.snapshot_id, parent_id, sequence_number, metadata.current_schema_id),
            timestamp_ms=timestamp_ms,
            manifest_list=location,
            operation=change.operation,
            summary=summary,
        )
        return BuiltSnapshot(snapshot, parent_id, tuple(self.written), dict(self.rewritten))

    def _check_change(self, change: SnapshotChange) -> None:
        """Refuse unsafe paths and changes that would break content file uniqueness."""
        added = [ref.path for ref in change.add]
        for path in (*added, *change.remove):
            self._guard.check(path)
        if len(set(added)) != len(added):
            raise UsageError("the change adds the same path more than once")
        both = sorted(set(added).intersection(change.remove))
        if both:
            raise UsageError(f"the change adds and removes the same path: {both[0]}")

    def _plan_removals(
        self, parent_manifests: Sequence[ManifestFile], change: SnapshotChange, parent_id: int | None
    ) -> Removals:
        """Pair each kept parent manifest with the removed paths it holds.

        A path the caller located is looked for in that manifest only. Whatever is still
        not found after that (no location given, or the manifest is no longer in the parent)
        is searched for in list order, reading only as many manifests as needed. A removed
        path that is not live in the parent means somebody else removed it: a validation
        conflict.
        """
        remaining = set(change.remove)
        kept = [manifest for manifest in parent_manifests if has_live_files(manifest)]
        found = self._find_located(kept, remaining)
        if remaining:
            self._find_by_scan(kept, change, remaining, found)
        if remaining:
            missing = tuple(sorted(remaining))
            raise ValidationConflictError(
                f"{len(missing)} path(s) to remove are not live in snapshot {parent_id}: somebody else removed them",
                conflicting_snapshot_id=parent_id,
                paths=missing,
            )
        return [(manifest, frozenset(found.get(manifest.manifest_path, ()))) for manifest in kept]

    def _live_paths(self, manifest: ManifestFile) -> set[str]:
        return {entry.data_file.file_path for entry in self.reader.entries(manifest) if compat.is_live(entry)}

    def _find_located(self, kept: Sequence[ManifestFile], remaining: set[str]) -> dict[str, set[str]]:
        """Open only the manifests the located paths name. Takes what it finds out of ``remaining``."""
        wanted: dict[str, set[str]] = {}
        for path in remaining:
            manifest_path = self.located.get(path)
            if manifest_path is not None:
                wanted.setdefault(manifest_path, set()).add(path)
        found: dict[str, set[str]] = {}
        for manifest in kept:
            candidates = wanted.get(manifest.manifest_path)
            if candidates:
                found[manifest.manifest_path] = candidates & self._live_paths(manifest)
                remaining -= found[manifest.manifest_path]
        return found

    def _find_by_scan(
        self, kept: Sequence[ManifestFile], change: SnapshotChange, remaining: set[str], found: dict[str, set[str]]
    ) -> None:
        """Search the manifests in list order until nothing remains. Adds to ``found``."""
        known_data = change.validation.group_paths if change.validation is not None else frozenset()
        known_deletes = change.validation.removed_delete_paths if change.validation is not None else frozenset()
        for manifest in kept:
            is_delete_manifest = compat.manifest_content(manifest) == compat.MANIFEST_CONTENT_DELETES
            candidates = remaining - (known_data if is_delete_manifest else known_deletes)
            if not candidates:
                continue
            here = candidates & self._live_paths(manifest)
            found.setdefault(manifest.manifest_path, set()).update(here)
            remaining -= here
            if not remaining:
                return

    def _carry_or_rewrite(self, manifest: ManifestFile, removing: frozenset[str]) -> ManifestFile:
        if not removing:
            return manifest
        replacement = self._rewrite(manifest, self.reader.entries(manifest), removing)
        self.rewritten[manifest.manifest_path] = replacement.manifest_path
        return replacement

    def _rewrite(
        self, manifest: ManifestFile, entries: Iterable[ManifestEntry], removing: frozenset[str]
    ) -> ManifestFile:
        output = self._file_io.new_output(self._next_manifest_location())
        spec = self._spec(manifest.partition_spec_id)
        writer = compat.manifest_writer(
            compat.manifest_content(manifest), spec, self._schema(), output, self.snapshot_id
        )
        with writer:
            for entry in entries:
                if not compat.is_live(entry):
                    continue
                if entry.data_file.file_path in removing:
                    writer.delete(entry)
                    self.tally.count_removed(entry.data_file)
                else:
                    writer.existing(entry)
        return writer.to_manifest_file()

    def _add_manifests(self, change: SnapshotChange, sequence_number: int) -> list[ManifestFile]:
        groups: dict[tuple[str, int], list[FileRef]] = {}
        for ref in change.add:
            content = compat.MANIFEST_CONTENT_DATA if ref.is_data else compat.MANIFEST_CONTENT_DELETES
            groups.setdefault((content, ref.spec_id), []).append(ref)
        manifests: list[ManifestFile] = []
        for content, spec_id in sorted(groups):
            # Entries are built first, so a refused file fails before a manifest is opened.
            entries = [self._added_entry(ref, change, sequence_number) for ref in groups[(content, spec_id)]]
            spec = self._spec(spec_id)
            output = self._file_io.new_output(self._next_manifest_location())
            with compat.manifest_writer(content, spec, self._schema(), output, self.snapshot_id) as writer:
                for entry in entries:
                    writer.add_entry(entry)
                    self.tally.count_added(entry.data_file)
            manifests.append(writer.to_manifest_file())
        return manifests

    def _added_entry(self, ref: FileRef, change: SnapshotChange, sequence_number: int) -> ManifestEntry:
        explicit = entry_sequence_number(ref, explicit_sequence=change.explicit_sequence)
        if explicit is not None and explicit > sequence_number:
            raise UsageError(f"explicit sequence number {explicit} is newer than the commit's {sequence_number}")
        return compat.added_entry(self.snapshot_id, compat.data_file_from_ref(ref), explicit)

    def _next_manifest_location(self) -> str:
        location = f"{self._metadata_directory}/{self.ids.uuid()}-m{self._manifest_count}.avro"
        self._manifest_count += 1
        self._guard.check(location)
        # Recorded before the write, so a manifest left half-written by an error is still cleaned up.
        self.written.append(location)
        return location

    def _spec(self, spec_id: int) -> PartitionSpec:
        spec = self.reader.metadata.specs().get(spec_id)
        if spec is None:
            raise UsageError(f"partition spec {spec_id} is not in the table metadata")
        return spec

    def _schema(self) -> Schema:
        return self.reader.metadata.schema()
