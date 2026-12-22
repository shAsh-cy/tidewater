"""The nine invariants (plan section 4). Each check is a small function returning violations.

The checks read metadata through ``harness.manifests`` and rows through the reader panel,
never through the code under test. I6 (row lineage) is not applicable: Tidewater does not
rewrite format v3 tables (docs/adr/0005).
"""

from __future__ import annotations

import io
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.io.pyarrow import pyarrow_to_schema
from pyiceberg.schema import Schema
from pyiceberg.table.refs import SnapshotRefType
from pyiceberg.table.snapshots import Snapshot
from pyiceberg.types import StructType

from tidewater.core.errors import ObjectNotFoundError, StoreError
from tidewater.core.invariants import READER_DISAGREEMENT, InvariantId
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import ObjectInfo, OpKind
from tidewater.harness.canonical import MAX_REPORTED_ROWS, RowDiff, diff_rows, split_version_id
from tidewater.harness.journal import Deletion
from tidewater.harness.manifests import (
    CONTENT_EQUALITY_DELETES,
    CONTENT_POSITION_DELETES,
    STATUS_ADDED,
    STATUS_DELETED,
    STATUS_EXISTING,
    Entry,
    ManifestInfo,
    SnapshotFiles,
)
from tidewater.harness.readers import PanelRead
from tidewater.iceberg.days import DAY_FIELD_NAME

NOT_APPLICABLE: Mapping[InvariantId, str] = {
    InvariantId.I6: "not applicable: Tidewater refuses to rewrite format v3 tables (docs/adr/0005)",
}
MAX_REPORTED_PATHS = 20
_SNAPSHOT_OPS = (OpKind.COMPACT, OpKind.DANGLING)


@dataclass(frozen=True, slots=True)
class AffectedRow:
    key: str
    detail: str
    deleted_at_step: int | None = None
    seen_at_step: int | None = None

    def to_document(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "detail": self.detail,
            "deleted_at_step": self.deleted_at_step,
            "seen_at_step": self.seen_at_step,
        }


@dataclass(frozen=True, slots=True)
class Violation:
    """One invariant that did not hold after one step."""

    invariant: str
    step: int
    summary: str
    reader: str | None = None
    rows: tuple[AffectedRow, ...] = ()
    paths: tuple[str, ...] = ()

    def to_document(self) -> dict[str, Any]:
        return {
            "invariant": self.invariant,
            "step": self.step,
            "summary": self.summary,
            "reader": self.reader,
            "rows": [row.to_document() for row in self.rows],
            "paths": list(self.paths),
        }


def _affected(diff: RowDiff, step: int) -> tuple[AffectedRow, ...]:
    rows = [AffectedRow(str(key), "missing", seen_at_step=step) for key in diff.missing]
    rows += [AffectedRow(str(key), "unexpected", seen_at_step=step) for key in diff.unexpected]
    rows += [AffectedRow(str(key), "changed", seen_at_step=step) for key in diff.changed]
    return tuple(rows[:MAX_REPORTED_ROWS])


# --- I1, I2, I5 and reader disagreement ------------------------------------------------


def i1_logical_content(step: int, reader: str, snapshot_id: int, diff: RowDiff) -> list[Violation]:
    """The current snapshot equals the model's rows."""
    if diff.empty:
        return []
    summary = f"current snapshot {snapshot_id} differs from the model: {diff.describe()}"
    return [Violation(InvariantId.I1.value, step, summary, reader=reader, rows=_affected(diff, step))]


def i2_time_travel(step: int, reader: str, snapshot_id: int, diff: RowDiff) -> list[Violation]:
    """A retained snapshot reads back as the model state at that snapshot."""
    if diff.empty:
        return []
    summary = f"retained snapshot {snapshot_id} differs from the model state at that snapshot: {diff.describe()}"
    return [Violation(InvariantId.I2.value, step, summary, reader=reader, rows=_affected(diff, step))]


class CommittedAt(NamedTuple):
    """A snapshot and the step that committed it."""

    snapshot_id: int
    step: int


def i5_no_resurrection(
    step: int, reader: str, snapshot: CommittedAt, diff: RowDiff, dead_steps: Mapping[int, int]
) -> list[Violation]:
    """No row version removed by a committed operation is read in a later snapshot.

    ``dead_steps`` maps version ids to the step that removed them. Only versions removed
    before the snapshot was committed count: an older snapshot may hold them rightly.
    """
    back = [(version, dead_steps[version]) for version in diff.extra_versions if version in dead_steps]
    back = [(version, removed) for version, removed in back if removed <= snapshot.step]
    if not back:
        return []
    rows = tuple(
        AffectedRow(str(split_version_id(version)[0]), "resurrected", deleted_at_step=removed, seen_at_step=step)
        for version, removed in back[:MAX_REPORTED_ROWS]
    )
    summary = f"{len(back)} row(s) deleted by a committed operation are back in snapshot {snapshot.snapshot_id}"
    return [Violation(InvariantId.I5.value, step, summary, reader=reader, rows=rows)]


def failed_reads(step: int, read: PanelRead, *, is_head: bool) -> list[Violation]:
    """A reader that could not read a state it supports: the content cannot be what the model says."""
    invariant = InvariantId.I1 if is_head else InvariantId.I2
    return [
        Violation(invariant.value, step, f"snapshot {read.snapshot_id} could not be read: {error}", reader=name)
        for name, error in sorted(read.failed.items())
    ]


def reader_disagreement(step: int, read: PanelRead) -> list[Violation]:
    """Every pair of readers returned the same rows for the snapshot."""
    names = sorted(read.tables)
    if len(names) < 2:
        return []
    first = names[0]
    found: list[Violation] = []
    for other in names[1:]:
        diff = diff_rows(read.tables[first], read.tables[other])
        if not diff.empty:
            summary = f"snapshot {read.snapshot_id}: {other} differs from {first}: {diff.describe()}"
            found.append(
                Violation(READER_DISAGREEMENT, step, summary, reader=f"{first} vs {other}", rows=_affected(diff, step))
            )
    return found


# --- I3 ---------------------------------------------------------------------------------


def reachable_objects(state: TableState, snapshot_files: Iterable[SnapshotFiles]) -> dict[str, int | None]:
    """Every object the metadata references, with its recorded size where metadata records one."""
    objects: dict[str, int | None] = {state.metadata_location: None}
    objects.update(dict.fromkeys((entry.metadata_file for entry in state.metadata.metadata_log), None))
    for statistics in (*state.metadata.statistics, *state.metadata.partition_statistics):
        objects[statistics.statistics_path] = None
    for files in snapshot_files:
        objects[files.manifest_list] = None
        objects.update({manifest.path: manifest.length for manifest in files.manifests})
        objects.update({entry.path: entry.size_bytes for entry in files.live_entries})
    return objects


def i3_live_files_present(step: int, objects: Mapping[str, int | None], store: ObjectStore) -> list[Violation]:
    """Every referenced object exists in storage with its recorded size."""
    missing: list[str] = []
    wrong_size: list[str] = []
    for path in sorted(objects):
        try:
            info = store.head(path)
        except ObjectNotFoundError:
            missing.append(path)
            continue
        recorded = objects[path]
        if recorded is not None and info.size_bytes != recorded:
            wrong_size.append(path)
    if not missing and not wrong_size:
        return []
    summary = f"{len(missing)} referenced file(s) missing from storage, {len(wrong_size)} with a wrong size"
    return [Violation(InvariantId.I3.value, step, summary, paths=tuple((missing + wrong_size)[:MAX_REPORTED_PATHS]))]


# --- I4 ---------------------------------------------------------------------------------


def i4_orphan_safety(
    step: int,
    deletions: Sequence[Deletion],
    *,
    orphan_run: bool,
    grace_ms: int,
    in_flight: Mapping[str, int],
) -> list[Violation]:
    """No in-flight writer's file was deleted, and orphan cleanup deleted nothing young.

    ``in_flight`` maps paths of writes not yet committed to the time they were written. The
    age rule applies to deletes made by an orphan cleanup run; other operations may delete
    young files they own (a failed attempt's manifests, files of expired snapshots).
    """
    in_flight_hit = [d.path for d in deletions if d.created_ms is not None and d.path in in_flight]
    young = [
        d.path
        for d in deletions
        if orphan_run and d.created_ms is not None and d.at_ms - d.created_ms < grace_ms and d.path not in in_flight
    ]
    found: list[Violation] = []
    if in_flight_hit:
        summary = f"{len(in_flight_hit)} file(s) of an in-flight writer were deleted"
        found.append(Violation(InvariantId.I4.value, step, summary, paths=tuple(in_flight_hit[:MAX_REPORTED_PATHS])))
    if young:
        summary = f"orphan cleanup deleted {len(young)} file(s) younger than the grace window of {grace_ms} ms"
        found.append(Violation(InvariantId.I4.value, step, summary, paths=tuple(young[:MAX_REPORTED_PATHS])))
    return found


# --- I6 ---------------------------------------------------------------------------------


def i6_row_lineage(format_version: int) -> list[Violation]:
    """Not applicable (docs/adr/0005): no engine under test rewrites rows of a v3 table."""
    del format_version
    return []


# --- I7 ---------------------------------------------------------------------------------


def physical_schema_problems(physical: pa.Schema, schema: Schema | None) -> list[str]:
    """How the columns of a data file differ from the table schema, by field id.

    The harness never changes the schema, so every column of a file must carry the id, the
    name and the type of a field of the table, and every required field must be there.
    """
    if schema is None:
        return []
    try:
        written = pyarrow_to_schema(physical)
    except (ValueError, TypeError, pa.ArrowException) as err:
        return [f"its columns cannot be read as an Iceberg schema: {type(err).__name__}: {err}"[:300]]
    found: list[str] = []
    for field_id in sorted(written.field_ids):
        field = written.find_field(field_id)
        try:
            expected = schema.find_field(field_id)
        except ValueError:
            found.append(f"column {field.name!r} has field id {field_id}, which the table schema does not have")
            continue
        nested = isinstance(expected.field_type, StructType) and isinstance(field.field_type, StructType)
        if field.name != expected.name:
            found.append(f"field id {field_id} is named {field.name!r}, the table schema says {expected.name!r}")
        elif not nested and field.field_type != expected.field_type:
            found.append(f"column {field.name!r} is {field.field_type}, the table schema says {expected.field_type}")
    absent = [f.name for f in schema.fields if f.required and f.field_id not in written.field_ids]
    if absent:
        found.append(f"required column(s) missing: {', '.join(absent)}")
    return found


class FileInspector:
    """Reads data files once each to compare their contents with their manifest entries."""

    def __init__(self, store: ObjectStore) -> None:
        self._store = store
        self._verified: set[str] = set()

    def problems(self, entry: Entry, schema: Schema | None = None) -> list[str]:
        """Empty when the file holds ``record_count`` rows, all inside the entry's partition,
        in columns that carry the field ids, names and types of ``schema``."""
        if entry.path in self._verified:
            return []
        try:
            file = pq.ParquetFile(io.BytesIO(self._store.get(entry.path)))
            table = file.read(columns=["ts"])
        except (StoreError, pa.ArrowException, OSError) as err:
            return [f"{entry.path}: cannot be read: {type(err).__name__}"]
        found = [f"{entry.path}: {problem}" for problem in physical_schema_problems(file.schema_arrow, schema)]
        if table.num_rows != entry.record_count:
            found.append(f"{entry.path}: entry says {entry.record_count} rows, the file holds {table.num_rows}")
        expected = dict(entry.partition).get(DAY_FIELD_NAME)
        if table.num_rows and expected is not None:
            days = pc.min_max(table.column("ts").cast(pa.date32()).cast(pa.int32())).as_py()
            if days["min"] != expected or days["max"] != expected:
                found.append(f"{entry.path}: partition value {expected}, rows span days {days['min']} to {days['max']}")
        if not found:
            self._verified.add(entry.path)
        return found


def sequence_problems(state: TableState) -> list[str]:
    """Sequence numbers increase from parent to child along every branch."""
    metadata = state.metadata
    found: list[str] = []
    seen: set[int] = set()
    for name, ref in sorted(metadata.refs.items()):
        if ref.snapshot_ref_type != SnapshotRefType.BRANCH:
            continue
        current = metadata.snapshot_by_id(ref.snapshot_id)
        if current is None:
            found.append(f"branch {name} points at missing snapshot {ref.snapshot_id}")
        while current is not None and current.snapshot_id not in seen:
            seen.add(current.snapshot_id)
            parent = _parent(state, current)
            if parent is not None and (current.sequence_number or 0) <= (parent.sequence_number or 0):
                found.append(
                    f"snapshot {current.snapshot_id} has sequence number {current.sequence_number}, "
                    f"not above its parent's {parent.sequence_number}"
                )
            current = parent
    return found


def _parent(state: TableState, snapshot: Snapshot) -> Snapshot | None:
    if snapshot.parent_snapshot_id is None:
        return None
    return state.metadata.snapshot_by_id(snapshot.parent_snapshot_id)


def entry_problems(files: SnapshotFiles) -> list[str]:
    """Entry statuses, snapshot ids, sequence numbers, manifest counts and path uniqueness."""
    found: list[str] = []
    live_paths: set[str] = set()
    for entry in files.entries:
        found.extend(_entry_problems(entry, files))
        if entry.live:
            if entry.path in live_paths:
                found.append(f"{entry.path} is live twice in snapshot {files.snapshot_id}")
            live_paths.add(entry.path)
    for manifest in files.manifests:
        entries = [entry for entry in files.entries if entry.manifest_path == manifest.path]
        found.extend(_manifest_problems(manifest, entries))
    return found


def _manifest_problems(manifest: ManifestInfo, entries: Sequence[Entry]) -> list[str]:
    """The manifest list's counts match the manifest, and its ADDED and DELETED entries are its writer's."""
    found: list[str] = []
    for status, recorded, label in (
        (STATUS_ADDED, manifest.added_files, "added"),
        (STATUS_EXISTING, manifest.existing_files, "existing"),
        (STATUS_DELETED, manifest.deleted_files, "deleted"),
    ):
        actual = sum(1 for entry in entries if entry.status == status)
        if recorded is not None and recorded != actual:
            found.append(f"manifest {manifest.path}: list says {recorded} {label} files, it holds {actual}")
    found.extend(
        f"{entry.path}: status {entry.status} entry of snapshot {entry.snapshot_id} "
        f"in a manifest written by snapshot {manifest.added_snapshot_id}"
        for entry in entries
        if entry.status != STATUS_EXISTING and entry.snapshot_id != manifest.added_snapshot_id
    )
    return found


def _entry_problems(entry: Entry, files: SnapshotFiles) -> list[str]:
    found: list[str] = []
    if entry.snapshot_id is None:
        found.append(f"{entry.path}: entry has no snapshot id")
    if entry.live and entry.sequence_number is None:
        found.append(f"{entry.path}: live entry has no data sequence number")
    elif entry.live and (entry.sequence_number or 0) > files.sequence_number:
        found.append(
            f"{entry.path}: data sequence number {entry.sequence_number} is above "
            f"the snapshot's {files.sequence_number}"
        )
    if entry.status not in (STATUS_EXISTING, STATUS_ADDED, STATUS_DELETED):
        found.append(f"{entry.path}: unknown entry status {entry.status}")
    return found


_TOTALS: tuple[tuple[str, str], ...] = (
    ("total-data-files", "data_files"),
    ("total-delete-files", "delete_files"),
    ("total-records", "records"),
    ("total-position-deletes", "position_deletes"),
    ("total-equality-deletes", "equality_deletes"),
)
_CHANGES: tuple[tuple[str, str], ...] = (
    ("added-data-files", "added_data_files"),
    ("deleted-data-files", "deleted_data_files"),
    ("added-delete-files", "added_delete_files"),
    ("removed-delete-files", "removed_delete_files"),
    ("added-records", "added_records"),
    ("deleted-records", "deleted_records"),
)


def snapshot_counts(files: SnapshotFiles) -> dict[str, int]:
    """What the manifests of one snapshot say, in the terms of the snapshot summary."""
    live = files.live_entries
    mine = [entry for entry in files.entries if entry.snapshot_id == files.snapshot_id]
    added = [entry for entry in mine if entry.status == STATUS_ADDED]
    deleted = [entry for entry in mine if entry.status == STATUS_DELETED]
    return {
        "data_files": sum(1 for e in live if e.is_data),
        "delete_files": sum(1 for e in live if not e.is_data),
        "records": sum(e.record_count for e in live if e.is_data),
        "position_deletes": sum(e.record_count for e in live if e.content == CONTENT_POSITION_DELETES),
        "equality_deletes": sum(e.record_count for e in live if e.content == CONTENT_EQUALITY_DELETES),
        "added_data_files": sum(1 for e in added if e.is_data),
        "deleted_data_files": sum(1 for e in deleted if e.is_data),
        "added_delete_files": sum(1 for e in added if not e.is_data),
        "removed_delete_files": sum(1 for e in deleted if not e.is_data),
        "added_records": sum(e.record_count for e in added if e.is_data),
        "deleted_records": sum(e.record_count for e in deleted if e.is_data),
    }


def summary_problems(snapshot: Snapshot, files: SnapshotFiles) -> list[str]:
    """Summary counts equal the manifest contents. Totals are checked when present; a missing
    change count means zero."""
    summary = dict(snapshot.summary.additional_properties) if snapshot.summary is not None else {}
    counts = snapshot_counts(files)
    found: list[str] = []
    for key, name in _TOTALS:
        if key in summary and summary[key] != str(counts[name]):
            found.append(f"snapshot {snapshot.snapshot_id}: summary {key}={summary[key]}, manifests say {counts[name]}")
    for key, name in _CHANGES:
        if summary.get(key, "0") != str(counts[name]):
            found.append(
                f"snapshot {snapshot.snapshot_id}: summary {key}={summary.get(key, 'absent')}, "
                f"manifests say {counts[name]}"
            )
    return found


def i7_metadata_validity(
    step: int, state: TableState, snapshot_files: Sequence[SnapshotFiles], inspector: FileInspector
) -> list[Violation]:
    """Sequence numbers, entries, summary counts, path uniqueness, partition values and the
    physical schema of every data file."""
    problems = sequence_problems(state)
    paths: list[str] = []
    schema = state.metadata.schema()
    for files in snapshot_files:
        snapshot = state.metadata.snapshot_by_id(files.snapshot_id)
        problems.extend(entry_problems(files))
        if snapshot is not None:
            problems.extend(summary_problems(snapshot, files))
        for entry in files.data_files:
            found = inspector.problems(entry, schema)
            problems.extend(found)
            if found:
                paths.append(entry.path)
    if not problems:
        return []
    summary = f"{len(problems)} metadata problem(s); first: {problems[0]}"
    return [Violation(InvariantId.I7.value, step, summary, paths=tuple(paths[:MAX_REPORTED_PATHS]))]


# --- I8 ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ObservedRun:
    """What one maintenance run did to the table and to storage, as the harness saw it."""

    op: OpKind
    created_snapshots: frozenset[int] = frozenset()
    removed_snapshots: frozenset[int] = frozenset()
    deleted_paths: frozenset[str] = frozenset()
    """Every path the run asked storage to delete, whether or not the object still existed."""
    still_present: frozenset[str] = frozenset()
    """Paths the outcome lists as deleted that are still in storage."""
    lists_snapshots: bool = True
    """False for a black-box engine whose adapter cannot name the snapshots a run committed.
    A ``committed`` outcome of such an engine is then not asked to list them."""
    removed_refs: frozenset[str] = frozenset()
    """Refs that were in the table before the run and are not after it."""
    foreign_deletes: frozenset[str] = frozenset()
    """Existing objects the run deleted that it had not written itself."""
    ambiguous_fired: bool = False
    """Whether a fault that leaves a commit's fate unknown fired during the run."""
    named_while_referenced: frozenset[str] = frozenset()
    """Files an expiry or an orphan cleanup named for removal although the metadata the run had
    to judge them by and every version of the table since reference them."""

    def has_effect(self) -> bool:
        if self.op in _SNAPSHOT_OPS:
            return bool(self.created_snapshots)
        if self.op is OpKind.EXPIRE:
            return bool(self.removed_snapshots or self.removed_refs)
        return bool(self.deleted_paths)


_QUIET_OUTCOMES = frozenset(
    {
        OutcomeKind.NOTHING_TO_DO,
        OutcomeKind.CONFLICT,
        OutcomeKind.VALIDATION,
        OutcomeKind.REFUSED,
        OutcomeKind.UNSUPPORTED,
    }
)
"""Outcomes that say the run changed nothing in the table. A safety abort is not one of
them: it may stop a run after its commit and before its file cleanup, and says so."""


def _reported_snapshots(outcome: Outcome) -> set[int]:
    reported = set(outcome.snapshot_ids)
    reported.update(
        group.snapshot_id
        for group in outcome.groups
        if group.kind is OutcomeKind.COMMITTED and group.snapshot_id is not None
    )
    return reported


def i8_honest_outcome(step: int, outcome: Outcome, observed: ObservedRun) -> list[Violation]:
    """The outcome says what happened: no silent no-op, no phantom commit, no denied commit.

    A ``failed`` outcome makes no claim about the table (for example after an ambiguous
    commit), so a snapshot that landed anyway is not held against it. Per group the same
    holds only when a fault that leaves a commit's fate unknown fired during the run: each
    group reported as ``failed`` then excuses one snapshot the outcome does not list.

    An outcome that says nothing changed (nothing to do, conflict, validation, refused,
    unsupported) is contradicted by a removed snapshot and by the deletion of an existing
    object the run had not written itself.

    Whatever its kind, the outcome of an expiry or an orphan cleanup names for removal no
    file the table has referenced all along: an expiry judges files by the metadata its own
    commit left, an orphan cleanup by metadata no older than the listing that returned them.
    """
    problems = _commit_claims(outcome, observed)
    if observed.named_while_referenced:
        problems.append(
            f"{outcome.op.value} named {len(observed.named_while_referenced)} file(s) for removal "
            "that the table references"
        )
    if observed.still_present:
        problems.append(f"{len(observed.still_present)} file(s) reported as deleted are still in storage")
    quiet = outcome.kind in _QUIET_OUTCOMES
    if quiet:
        problems.extend(_quiet_claims(outcome, observed))
    if not problems:
        return []
    listed = [
        *sorted(observed.still_present | observed.named_while_referenced),
        *(sorted(observed.foreign_deletes) if quiet else []),
    ]
    paths = tuple(listed[:MAX_REPORTED_PATHS])
    return [Violation(InvariantId.I8.value, step, "; ".join(problems), paths=paths)]


def _commit_claims(outcome: Outcome, observed: ObservedRun) -> list[str]:
    """Where what the outcome says about commits differs from the snapshots the run created."""
    problems: list[str] = []
    committed = outcome.kind is OutcomeKind.COMMITTED
    if committed and outcome.planned_actions > 0 and not observed.has_effect():
        problems.append(
            f"{outcome.op.value} reported success with {outcome.planned_actions} planned action(s), "
            "but nothing was committed"
        )
    reported = _reported_snapshots(outcome)
    phantom = sorted(reported - observed.created_snapshots) if outcome.op in _SNAPSHOT_OPS else []
    if phantom:
        problems.append(f"{outcome.op.value} reports snapshot(s) {phantom} that the run did not commit")
    denied = sorted(observed.created_snapshots - reported)
    failed_groups = sum(1 for group in outcome.groups if group.kind is OutcomeKind.FAILED)
    unknown_groups = failed_groups if observed.ambiguous_fired else 0
    unlisted = committed and not observed.lists_snapshots
    if len(denied) > unknown_groups and outcome.kind is not OutcomeKind.FAILED and not unlisted:
        problems.append(
            f"{outcome.op.value} reported {outcome.kind.value} but committed snapshot(s) {denied} it does not report"
        )
    return problems


def _quiet_claims(outcome: Outcome, observed: ObservedRun) -> list[str]:
    """What contradicts an outcome that says nothing changed."""
    problems: list[str] = []
    if observed.removed_snapshots:
        problems.append(
            f"{outcome.op.value} reported {outcome.kind.value} but removed "
            f"{len(observed.removed_snapshots)} snapshot(s)"
        )
    if observed.foreign_deletes:
        problems.append(
            f"{outcome.op.value} reported {outcome.kind.value} but deleted "
            f"{len(observed.foreign_deletes)} existing file(s) it had not written"
        )
    return problems


# --- I9 ---------------------------------------------------------------------------------


def find_leaks(
    listing: Iterable[ObjectInfo], reachable_paths: frozenset[str], cutoff_ms: int, in_flight: frozenset[str]
) -> list[ObjectInfo]:
    """Stored objects that nothing references, created at or before ``cutoff_ms``.

    Zero-byte keys ending in ``/`` are the directory markers some S3 clients create, not files.
    """
    return [
        info
        for info in listing
        if info.path not in reachable_paths
        and info.path not in in_flight
        and info.created_ms <= cutoff_ms
        and not (info.path.endswith("/") and info.size_bytes == 0)
    ]


def i9_reclamation(step: int, leaks: Sequence[ObjectInfo]) -> list[Violation]:
    """After cleanup past the grace window, storage holds no unreachable file older than it."""
    if not leaks:
        return []
    leaked_bytes = sum(info.size_bytes for info in leaks)
    summary = f"{len(leaks)} unreachable file(s) older than the grace window remain: {leaked_bytes} bytes leaked"
    paths = tuple(info.path for info in leaks[:MAX_REPORTED_PATHS])
    return [Violation(InvariantId.I9.value, step, summary, paths=paths)]


def i9_expired(step: int, left: Collection[int]) -> list[Violation]:
    """An expiry that reports success or nothing to do left no snapshot it was asked to remove."""
    if not left:
        return []
    summary = f"{len(left)} snapshot(s) older than the requested age remain after an expiry: {sorted(left)}"
    return [Violation(InvariantId.I9.value, step, summary)]
