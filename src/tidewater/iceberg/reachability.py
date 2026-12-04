"""Which files a table's metadata still references (plan section 3.1).

Reachability is computed over every snapshot in the metadata: all branches, all tags, and
snapshots that no ref points at but that have not been expired. Never over ``main`` alone.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from pyiceberg.table.snapshots import Snapshot

from tidewater.core.errors import UsageError
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.iceberg import compat
from tidewater.iceberg.metadata import DEFAULT_LIMITS, MetadataLimits, MetadataReader
from tidewater.iceberg.paths import normalize_location


@dataclass(frozen=True, slots=True)
class ReachableSet:
    """Normalized locations, by kind of file."""

    data_files: frozenset[str] = frozenset()
    delete_files: frozenset[str] = frozenset()
    manifests: frozenset[str] = frozenset()
    manifest_lists: frozenset[str] = frozenset()
    metadata_files: frozenset[str] = frozenset()
    statistics_files: frozenset[str] = frozenset()

    def all_paths(self) -> frozenset[str]:
        return (
            self.data_files
            | self.delete_files
            | self.manifests
            | self.manifest_lists
            | self.metadata_files
            | self.statistics_files
        )


def snapshots_to_walk(state: TableState) -> list[Snapshot]:
    """Every snapshot whose files are reachable: all of them, whatever ref they are on."""
    return list(state.metadata.snapshots)


def _walk(
    state: TableState, store: ObjectStore, snapshots: Iterable[Snapshot], limits: MetadataLimits
) -> tuple[set[str], set[str], set[str], set[str]]:
    reader = MetadataReader(state.metadata, store, limits)
    data_files: set[str] = set()
    delete_files: set[str] = set()
    manifests: set[str] = set()
    manifest_lists: set[str] = set()
    for snapshot in snapshots:
        manifest_lists.add(normalize_location(snapshot.manifest_list))
        for manifest in reader.manifest_list(snapshot):
            location = normalize_location(manifest.manifest_path)
            if location in manifests:
                continue
            manifests.add(location)
            is_delete_manifest = compat.manifest_content(manifest) == compat.MANIFEST_CONTENT_DELETES
            target = delete_files if is_delete_manifest else data_files
            target.update(
                normalize_location(entry.data_file.file_path)
                for entry in reader.entries(manifest)
                if compat.is_live(entry)
            )
    return data_files, delete_files, manifests, manifest_lists


def _statistics(state: TableState, snapshot_ids: frozenset[int] | None) -> frozenset[str]:
    metadata = state.metadata
    entries = [*metadata.statistics, *metadata.partition_statistics]
    return frozenset(
        normalize_location(entry.statistics_path)
        for entry in entries
        if snapshot_ids is None or entry.snapshot_id in snapshot_ids
    )


def reachable(state: TableState, store: ObjectStore, *, limits: MetadataLimits = DEFAULT_LIMITS) -> ReachableSet:
    """Everything the loaded metadata references.

    Data and delete files are those with a live entry in some snapshot. ``metadata_files``
    is the current metadata file plus every entry of the metadata log. ``statistics_files``
    holds statistics and partition statistics files.
    """
    data_files, delete_files, manifests, manifest_lists = _walk(state, store, snapshots_to_walk(state), limits)
    metadata_files = {normalize_location(state.metadata_location)}
    metadata_files.update(normalize_location(entry.metadata_file) for entry in state.metadata.metadata_log)
    return ReachableSet(
        data_files=frozenset(data_files),
        delete_files=frozenset(delete_files),
        manifests=frozenset(manifests),
        manifest_lists=frozenset(manifest_lists),
        metadata_files=frozenset(metadata_files),
        statistics_files=_statistics(state, None),
    )


def snapshot_reachable(
    state: TableState, store: ObjectStore, snapshot_ids: Iterable[int], *, limits: MetadataLimits = DEFAULT_LIMITS
) -> ReachableSet:
    """What the given snapshots reference: their files, manifests, manifest lists and statistics.

    ``metadata_files`` is empty, because metadata files do not belong to a snapshot. Expiry
    diffs the set for the snapshots it removes against the set for those it keeps.
    """
    wanted = frozenset(snapshot_ids)
    snapshots: list[Snapshot] = []
    for snapshot_id in sorted(wanted):
        snapshot = state.metadata.snapshot_by_id(snapshot_id)
        if snapshot is None:
            raise UsageError(f"snapshot {snapshot_id} is not in the table metadata")
        snapshots.append(snapshot)
    data_files, delete_files, manifests, manifest_lists = _walk(state, store, snapshots, limits)
    return ReachableSet(
        data_files=frozenset(data_files),
        delete_files=frozenset(delete_files),
        manifests=frozenset(manifests),
        manifest_lists=frozenset(manifest_lists),
        statistics_files=_statistics(state, wanted),
    )
