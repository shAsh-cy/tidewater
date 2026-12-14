"""Table checks that run after every step: rows through every reader, files, metadata.

What is read again is decided by what changed. A snapshot's content is fixed by its files, so
a snapshot already read without a violation is read again only when a stored object was
deleted or overwritten since. Every reader still reads every state that is checked.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pyarrow as pa
from pyiceberg.table.snapshots import Snapshot

from tidewater.core.errors import StoreError, TidewaterError
from tidewater.core.invariants import InvariantId
from tidewater.core.protocols import ObjectStore, Reader, TableState
from tidewater.harness.canonical import diff_rows
from tidewater.harness.invariants import (
    CommittedAt,
    FileInspector,
    Violation,
    failed_reads,
    i1_logical_content,
    i2_time_travel,
    i3_live_files_present,
    i5_no_resurrection,
    i6_row_lineage,
    i7_metadata_validity,
    reachable_objects,
    reader_disagreement,
)
from tidewater.harness.manifests import ManifestStore, SnapshotFiles
from tidewater.harness.model import Model
from tidewater.harness.readers import ReaderPanel

MAIN = "main"
_PARSE_ERRORS = (StoreError, ValueError, KeyError, EOFError, IndexError, TypeError)


@dataclass(frozen=True, slots=True)
class Evidence:
    """The first content mismatch of a run: what was expected and what one reader returned."""

    snapshot_id: int
    reader: str
    expected: pa.Table
    actual: pa.Table


def head_snapshot_id(state: TableState) -> int | None:
    snapshot = state.metadata.snapshot_by_name(MAIN)
    return snapshot.snapshot_id if snapshot is not None else None


def by_sequence(state: TableState) -> list[Snapshot]:
    return sorted(state.metadata.snapshots, key=lambda snapshot: snapshot.sequence_number or 0)


class Checker:
    """Checks I1, I2, I3, I5, I6, I7 and reader agreement against one warehouse."""

    def __init__(
        self,
        store: ObjectStore,
        readers: Sequence[Reader],
        model: Model,
        manifests: ManifestStore,
        sampled: frozenset[str] = frozenset(),
    ) -> None:
        self._store = store
        self._panel = ReaderPanel(readers, sampled)
        self._model = model
        self._manifests = manifests
        self._inspector = FileInspector(store)
        self._verified: set[int] = set()
        self._parents: dict[int, int | None] = {}
        self._ignored: set[int] = set()
        self._intermediate: dict[int, int] = {}
        self._last_location: str | None = None
        self.evidence: Evidence | None = None
        self.snapshots_read = 0
        self.thorough_reads = 0

    @property
    def reader_names(self) -> tuple[str, ...]:
        return self._panel.names

    def _ever_held(self, state: TableState, snapshot_id: int) -> bool:
        """Whether a ref pointed at the snapshot in a metadata version since the last check.
        A version that cannot be read counts as one that did."""
        for entry in reversed(state.metadata.metadata_log):
            if entry.metadata_file == self._last_location:
                return False
            try:
                document = json.loads(self._store.get(entry.metadata_file))
            except (TidewaterError, OSError, ValueError):
                return True
            targets = {ref.get("snapshot-id") for ref in (document.get("refs") or {}).values()}
            targets.add(document.get("current-snapshot-id"))
            if snapshot_id in targets:
                return True
        return False

    def ancestors(self, snapshot_id: int | None) -> set[int]:
        """The snapshot and everything before it, by the parent pointers seen so far; snapshots
        that expiry has removed since are included."""
        found: set[int] = set()
        current = snapshot_id
        while current is not None and current not in found:
            found.add(current)
            current = self._parents.get(current)
        return found

    def ignore(self, snapshot_id: int) -> None:
        """A snapshot the harness crafted so that it cannot be read: its rows are not checked."""
        self._ignored.add(snapshot_id)

    def real(self, files: Mapping[int, SnapshotFiles]) -> list[SnapshotFiles]:
        """The files of every snapshot the harness did not craft: only these must exist."""
        return [found for snapshot_id, found in files.items() if snapshot_id not in self._ignored]

    @property
    def intermediate(self) -> Mapping[int, int]:
        """Snapshots classified as intermediate, with the step at which each was first seen."""
        return dict(self._intermediate)

    def adopt(self, state: TableState, step: int) -> list[int]:
        """Give every snapshot the model does not know the rows of its parent.

        Returns the new snapshots that are intermediate: written by maintenance, the parent of
        a snapshot that arrived with them, and held by no ref in the current metadata or in any
        metadata version committed since the last check. Such a snapshot exists only inside
        one catalog commit; no reader could ever have been pointed at it, so its rows are not
        compared (I2 stays strict for every other snapshot).
        """
        fresh = [s for s in by_sequence(state) if not self._model.knows(s.snapshot_id)]
        for snapshot in by_sequence(state):
            self._parents.setdefault(snapshot.snapshot_id, snapshot.parent_snapshot_id)
        for snapshot in fresh:
            parent = snapshot.parent_snapshot_id
            known_parent = parent if parent is not None and self._model.knows(parent) else None
            self._model.adopt(snapshot.snapshot_id, known_parent, step)
        held = {ref.snapshot_id for ref in state.metadata.refs.values()}
        parents_of_fresh = {s.parent_snapshot_id for s in fresh}
        candidates = [s.snapshot_id for s in fresh if s.snapshot_id not in held and s.snapshot_id in parents_of_fresh]
        found = [snapshot_id for snapshot_id in candidates if not self._ever_held(state, snapshot_id)]
        self._last_location = state.metadata_location
        for snapshot_id in found:
            self._intermediate[snapshot_id] = step
        return found

    def lineage(self, state: TableState, step: int) -> list[Violation]:
        """Main is the model's anchor (the last writer commit) or descends from it through
        maintenance snapshots only. Parent pointers are remembered, so expiry cannot hide the path."""
        anchor = self._model.anchor
        head = head_snapshot_id(state)
        if anchor is None:
            return []
        current = head
        while current is not None and current != anchor and not self._model.is_writer(current):
            current = self._parents.get(current)
        if current == anchor:
            return []
        summary = (
            f"main is at snapshot {head}, which does not contain the last writer commit {anchor}: "
            "a committed change was dropped from the table"
        )
        return [Violation(InvariantId.I1.value, step, summary)]

    def files(self, state: TableState, step: int) -> tuple[dict[int, SnapshotFiles], list[Violation]]:
        """Manifest contents of every snapshot; unreadable metadata is an I3 violation."""
        found: dict[int, SnapshotFiles] = {}
        violations: list[Violation] = []
        for snapshot in by_sequence(state):
            try:
                found[snapshot.snapshot_id] = self._manifests.snapshot(snapshot)
            except _PARSE_ERRORS as err:
                summary = f"metadata of snapshot {snapshot.snapshot_id} cannot be read: {type(err).__name__}: {err}"
                violations.append(Violation(InvariantId.I3.value, step, summary, paths=(snapshot.manifest_list,)))
        return found, violations

    def check(
        self, state: TableState, step: int, *, reread_all: bool, thorough_new: bool = True, thorough_all: bool = True
    ) -> list[Violation]:
        """Check every snapshot not verified yet, or all of them with ``reread_all``.

        ``thorough_new`` brings the sampled readers in for snapshots read for the first time,
        ``thorough_all`` for every snapshot read (docs/adr/0034).
        """
        files, violations = self.files(state, step)
        head = head_snapshot_id(state)
        violations.extend(self.lineage(state, step))
        skipped = self._ignored | set(self._intermediate)
        targets = [
            s
            for s in by_sequence(state)
            if (reread_all or s.snapshot_id not in self._verified) and s.snapshot_id not in skipped
        ]
        for snapshot in targets:
            is_new = snapshot.snapshot_id not in self._verified
            thorough = thorough_all or (thorough_new and is_new)
            found = self._check_rows(state, snapshot, step, is_head=snapshot.snapshot_id == head, thorough=thorough)
            if not found:
                self._verified.add(snapshot.snapshot_id)
            violations.extend(found)
        violations.extend(i3_live_files_present(step, reachable_objects(state, self.real(files)), self._store))
        violations.extend(i6_row_lineage(state.metadata.format_version))
        checked = [files[s.snapshot_id] for s in targets if s.snapshot_id in files]
        violations.extend(i7_metadata_validity(step, state, checked, self._inspector))
        return violations

    def _check_rows(
        self, state: TableState, snapshot: Snapshot, step: int, *, is_head: bool, thorough: bool
    ) -> list[Violation]:
        snapshot_id = snapshot.snapshot_id
        read = self._panel.read(state, snapshot_id, thorough=thorough)
        self.snapshots_read += 1
        self.thorough_reads += 1 if thorough else 0
        expected = self._model.live if is_head else self._model.state_at(snapshot_id)
        violations = failed_reads(step, read, is_head=is_head)
        for name in sorted(read.tables):
            actual = read.tables[name]
            diff = diff_rows(expected, actual)
            if diff.empty:
                continue
            content = i1_logical_content if is_head else i2_time_travel
            dead = self._model.dead_steps(diff.extra_versions)
            committed = CommittedAt(snapshot_id, self._model.step_of(snapshot_id))
            violations.extend(i5_no_resurrection(step, name, committed, diff, dead))
            violations.extend(content(step, name, snapshot_id, diff))
            if self.evidence is None:
                self.evidence = Evidence(snapshot_id, name, expected, actual)
        violations.extend(reader_disagreement(step, read))
        return violations
