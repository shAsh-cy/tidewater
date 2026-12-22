"""What the table said at every moment of a maintenance run, read from its metadata log.

A rule that compares only the start and the end of a run blames an engine for what other
clients did in between. The rules here hold a run to something only when it was so in every
metadata version the run could have seen (docs/adr/0130).
"""

from __future__ import annotations

import gzip
import zlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from pyiceberg.table.metadata import TableMetadataUtil
from pyiceberg.table.refs import SnapshotRef

from tidewater.core.errors import PathSafetyError, TidewaterError
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import MAIN_BRANCH
from tidewater.harness.journal import Listing, OwnCommit
from tidewater.iceberg.paths import normalize_location

MIN_SNAPSHOTS = "history.expire.min-snapshots-to-keep"
MAX_AGE = "history.expire.max-snapshot-age-ms"
_GZIP_MAGIC = b"\x1f\x8b"


def _version(store: ObjectStore, identifier: str, location: str) -> TableState | None:
    """One metadata version, plain or gzip as some catalogs write it, or None when it cannot
    be read any more."""
    try:
        data = store.get(location)
        text = gzip.decompress(data) if data.startswith(_GZIP_MAGIC) else data
        metadata = TableMetadataUtil.parse_raw(text.decode("utf-8"))
    except (TidewaterError, OSError, EOFError, zlib.error, ValueError):
        return None
    return TableState(identifier, metadata, location)


def versions(store: ObjectStore, state: TableState, since: str) -> list[TableState]:
    """Every metadata version from the file ``since`` to ``state``, oldest first. Empty when the
    metadata log does not reach back that far or one of them cannot be read."""
    earlier = [entry.metadata_file for entry in state.metadata.metadata_log]
    if since not in (*earlier, state.metadata_location):
        return []
    start = earlier.index(since) if since in earlier else len(earlier)
    found = [_version(store, state.identifier, location) for location in earlier[start:]]
    known = [version for version in found if version is not None]
    return [*known, state] if len(known) == len(found) else []


def comparable(paths: Iterable[str]) -> frozenset[str]:
    """Locations in the form in which equal ones are equal strings (docs/adr/0071). A string
    that is no location names no file."""
    found: set[str] = set()
    for path in paths:
        try:
            found.add(normalize_location(path))
        except PathSafetyError:
            continue
    return frozenset(found)


# --- snapshots an expiry has to remove ------------------------------------------------------


def _lineage(parents: Mapping[int, int | None], head: int) -> list[int]:
    """The snapshot and its ancestors that are still in the metadata, newest first."""
    found: list[int] = []
    current: int | None = head
    while current is not None and current in parents:
        found.append(current)
        current = parents[current]
    return found


def _retention(state: TableState, main: SnapshotRef, options: Mapping[str, Any]) -> tuple[int, int] | None:
    """How many snapshots of main to keep and up to which age: the most that the request, the
    table and the branch ask for. None when the request leaves either to the engine."""
    age, keep = options.get("older_than_age_ms"), options.get("retain_last")
    if age is None or keep is None:
        return None
    properties = state.metadata.properties
    counts = [int(keep), int(properties.get(MIN_SNAPSHOTS, 1)), main.min_snapshots_to_keep or 1]
    ages = [int(age), int(properties.get(MAX_AGE, 0)), main.max_snapshot_age_ms or 0]
    return max(counts), max(ages)


def expirable(state: TableState, options: Mapping[str, Any], now_ms: int) -> frozenset[int]:
    """The snapshots an expiry with these options has to remove, as far as every engine agrees:
    those of main's history that no retention rule keeps and that no other ref's history holds."""
    metadata = state.metadata
    main = metadata.refs.get(MAIN_BRANCH)
    retention = _retention(state, main, options) if main is not None else None
    if main is None or retention is None:
        return frozenset()
    keep, age = retention
    parents = {snapshot.snapshot_id: snapshot.parent_snapshot_id for snapshot in metadata.snapshots}
    held = {
        snapshot_id
        for name, ref in metadata.refs.items()
        if name != MAIN_BRANCH
        for snapshot_id in _lineage(parents, ref.snapshot_id)
    }
    old = {snapshot.snapshot_id for snapshot in metadata.snapshots if snapshot.timestamp_ms < now_ms - age}
    return frozenset(old.intersection(_lineage(parents, main.snapshot_id)[keep:]) - held)


# --- files a run named for removal ----------------------------------------------------------


class NamedFiles:
    """Judges the files an outcome names by every metadata version since the run had to know.
    ``unread`` tells whether a version was missing, so that some file was not judged."""

    def __init__(
        self, store: ObjectStore, state: TableState, reachable: Callable[[TableState], frozenset[str]]
    ) -> None:
        self._store = store
        self._state = state
        self._reachable = reachable
        self.unread = False

    def _referenced_since(self, paths: frozenset[str], since: str) -> frozenset[str]:
        """Those of ``paths`` that every version from ``since`` to the end references."""
        if not paths:
            return paths
        seen = versions(self._store, self._state, since)
        if not seen:
            self.unread = True
            return frozenset()
        for version in seen:
            paths &= comparable(self._reachable(version))
        return paths

    def after_commit(self, named: Iterable[str], commits: Sequence[OwnCommit]) -> frozenset[str]:
        """An expiry judges files by what its own commit left; without a commit, by nothing."""
        if not commits:
            return frozenset()
        return self._referenced_since(self._still_referenced(named), commits[0].after.metadata_location)

    def after_listing(self, named: Iterable[str], listings: Sequence[Listing]) -> frozenset[str]:
        """A cleanup judges a file by metadata no older than the end of the listing that first
        returned it. A file no listing returned is judged from the end of the first one."""
        if not listings:
            return frozenset()
        left = self._still_referenced(named)
        wrong: frozenset[str] = frozenset()
        for listing in listings:
            found = left & comparable(listing.paths)
            wrong |= self._referenced_since(found, listing.metadata_location)
            left -= found
        return wrong | self._referenced_since(left, listings[0].metadata_location)

    def _still_referenced(self, named: Iterable[str]) -> frozenset[str]:
        paths = comparable(named)
        return paths & comparable(self._reachable(self._state)) if paths else paths


# --- refs lost between a load and a commit --------------------------------------------------


def dropped_unseen(store: ObjectStore, commit: OwnCommit, name: str, snapshot_id: int, set_at: int) -> bool:
    """Whether ``commit`` removed the ref together with its snapshot although the last load
    before the commit did not show the ref. It was created, at step ``set_at``, under a new
    name after the phase that sent the commit had begun, so no requirement of the commit could
    carry it (docs/adr/0038). An engine that commits from an older load has to load again."""
    after = commit.after.metadata
    if set_at < commit.sent_at or commit.loaded is None or name in commit.loaded.metadata.refs or name in after.refs:
        return False
    if after.snapshot_by_id(snapshot_id) is not None or not after.metadata_log:
        return False
    replaced = _version(store, commit.after.identifier, after.metadata_log[-1].metadata_file)
    ref = replaced.metadata.refs.get(name) if replaced is not None else None
    return ref is not None and ref.snapshot_id == snapshot_id
