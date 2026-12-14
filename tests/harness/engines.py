"""Small maintenance engines for testing the harness itself.

``FullRewriteEngine`` is a correct engine built on ``tidewater.iceberg``: it compacts a whole
partition into one file, expires snapshots, removes orphans and drops dangling deletes. Each
field of ``Flaws`` switches on one deliberate mistake, which is how the tests show that every
invariant can fire. These engines are test code; the reference engine lives in
``tidewater.engine``.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass, field

import pyarrow as pa
from pyiceberg.table.refs import SnapshotRefType
from pyiceberg.table.update import AssertTableUUID, RemoveSnapshotsUpdate, SetSnapshotRefUpdate

from tidewater.core.errors import (
    AmbiguousCommitError,
    CommitConflictError,
    TransientStoreError,
    ValidationConflictError,
)
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest, MaintenanceRun, TableState
from tidewater.core.types import FileContent, FileRef, OpKind, Phase, RewriteValidation, SnapshotChange, TableView
from tidewater.harness.world import EngineFactory, EngineHandles
from tidewater.iceberg import compat
from tidewater.iceberg.committer import Committer, MetadataChange
from tidewater.iceberg.datafile import UNASSIGNED_SEQUENCE, PartitionTarget, write_data_file
from tidewater.iceberg.delete_index import DeleteIndex, position_delete_targets
from tidewater.iceberg.metadata import load_view
from tidewater.iceberg.paths import normalize_location
from tidewater.iceberg.reachability import reachable, snapshot_reachable
from tidewater.iceberg.scan import read_data_file

DEFAULT_GRACE_MS = 3 * 86_400_000


def most_favourable_kind(kinds: Sequence[OutcomeKind]) -> OutcomeKind:
    """Any commit wins, otherwise the first kind that is not nothing-to-do.

    The flaw the reference engine had before ADR 0079: a call is reported as committed
    (exit code 0) when one part committed and the others failed. The engines of this module
    keep it; the reference engine uses ``core.outcome.summary_kind``.
    """
    if not kinds:
        return OutcomeKind.NOTHING_TO_DO
    if OutcomeKind.COMMITTED in kinds:
        return OutcomeKind.COMMITTED
    for kind in kinds:
        if kind is not OutcomeKind.NOTHING_TO_DO:
            return kind
    return OutcomeKind.NOTHING_TO_DO


Phases = Generator[Phase, None, Outcome]


PHANTOM_SNAPSHOT = 424242


@dataclass(frozen=True, slots=True)
class Flaws:
    """Deliberate mistakes. All False is the correct engine."""

    skip_validation: bool = False
    fresh_sequence: bool = False
    drop_last_row: bool = False
    report_success_always: bool = False
    delete_after_ambiguous: bool = False
    ignore_grace: bool = False
    reachable_from_main_only: bool = False
    leave_half_the_orphans: bool = False
    drop_applicable_deletes: bool = False
    deny_commit: bool = False
    no_dangling: bool = False
    raise_in_plan: bool = False
    roll_back_main: bool = False
    """Compaction moves main to the parent of its head and reports nothing-to-do."""
    stale_parent: bool = False
    """Compaction first moves main to the parent of its head, then rewrites on top of that."""
    report_phantom: bool = False
    """The compaction outcome names a snapshot the run did not commit."""
    claim_deletes: bool = False
    """Orphan cleanup reports its deletes and makes none."""
    misfile_output: bool = False
    """The rewritten file is entered under the partition value of the next day."""
    keep_deletes: bool = False
    """Not a mistake: the rewrite leaves the position delete files it applied, now dangling."""


@dataclass(slots=True)
class _Group:
    partition_path: str
    files: list[FileRef]
    deletes: list[FileRef]
    rows: pa.Table | None = None
    output: FileRef | None = None
    result: GroupOutcome | None = None
    keep_output: bool = False


class _PhasedRun:
    """A MaintenanceRun over a generator that yields each phase after doing its work."""

    def __init__(self, phases: Phases) -> None:
        self._phases = phases
        self._outcome: Outcome | None = None

    def step(self) -> Phase | None:
        if self._outcome is not None:
            return None
        try:
            return next(self._phases)
        except StopIteration as stop:
            self._outcome = stop.value
            return None

    def outcome(self) -> Outcome:
        if self._outcome is None:
            raise RuntimeError("the run has not finished")
        return self._outcome


def _main_ancestors(state: TableState) -> list[int]:
    found: list[int] = []
    snapshot = state.metadata.snapshot_by_name("main")
    while snapshot is not None:
        found.append(snapshot.snapshot_id)
        parent = snapshot.parent_snapshot_id
        snapshot = state.metadata.snapshot_by_id(parent) if parent is not None else None
    return found


@dataclass
class FullRewriteEngine:
    handles: EngineHandles
    flaws: Flaws = field(default_factory=Flaws)
    name: str = "full-rewrite"
    version: str = "test"

    def capabilities(self) -> frozenset[OpKind]:
        offered = frozenset(OpKind)
        return offered - {OpKind.DANGLING} if self.flaws.no_dangling else offered

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        starters: dict[OpKind, Callable[[MaintenanceRequest], Phases]] = {
            OpKind.COMPACT: self._compact,
            OpKind.EXPIRE: self._expire,
            OpKind.ORPHANS: self._orphans,
            OpKind.DANGLING: self._dangling,
        }
        if request.op is OpKind.COMPACT and self.flaws.roll_back_main:
            return _PhasedRun(self._roll_back(request))
        if request.op is OpKind.COMPACT and self.flaws.stale_parent:
            return _PhasedRun(self._on_stale_parent(request))
        return _PhasedRun(starters[request.op](request))

    def _on_stale_parent(self, request: MaintenanceRequest) -> Phases:
        self._move_main_to_parent(request.table)
        return (yield from self._compact(request))

    def _move_main_to_parent(self, table: str) -> None:
        """Point main at the parent of its head: the newest commit is no longer in the table."""
        head = self.handles.catalog.load(table).metadata.snapshot_by_name("main")
        if head is None or head.parent_snapshot_id is None:
            return
        update = SetSnapshotRefUpdate.model_validate(
            {"ref-name": "main", "type": "branch", "snapshot-id": head.parent_snapshot_id}
        )
        self.handles.catalog.commit(table, (), (update,))

    def _roll_back(self, request: MaintenanceRequest) -> Phases:
        self._move_main_to_parent(request.table)
        yield Phase.COMMIT
        return Outcome(OpKind.COMPACT, OutcomeKind.NOTHING_TO_DO, "nothing to do")

    def _committer(self) -> Committer:
        h = self.handles
        return Committer(h.catalog, h.store, h.clock, h.ids, h.meter)

    # --- compaction ----------------------------------------------------------------------

    def _groups(self, view: TableView, partitions: Sequence[str] | None, min_files: int) -> list[_Group]:
        by_partition: dict[str, _Group] = {}
        for data_file in view.data_files:
            group = by_partition.setdefault(data_file.partition_path, _Group(data_file.partition_path, [], []))
            group.files.append(data_file)
        for delete_file in view.delete_files:
            if delete_file.partition_path in by_partition:
                by_partition[delete_file.partition_path].deletes.append(delete_file)
        return [
            group
            for path, group in sorted(by_partition.items())
            if (partitions is None or path in partitions) and (len(group.files) >= min_files or group.deletes)
        ]

    def _change(self, group: _Group, view: TableView) -> SnapshotChange:
        paths = [f.path for f in group.files]
        position_deletes = [d.path for d in group.deletes if d.content is FileContent.POSITION_DELETES]
        validation = None
        if not self.flaws.skip_validation and view.snapshot_id is not None:
            validation = RewriteValidation(view.snapshot_id, frozenset(paths), frozenset(position_deletes))
        return SnapshotChange(
            operation="replace",
            add=(group.output,) if group.output is not None else (),
            remove=tuple(paths) if self.flaws.keep_deletes else (*paths, *position_deletes),
            explicit_sequence=not self.flaws.fresh_sequence,
            validation=validation,
        )

    def _read_group(self, group: _Group, state: TableState, index: DeleteIndex) -> None:
        schema = state.metadata.schema()
        batches: list[pa.RecordBatch] = []
        for data_file in group.files:
            batches.extend(read_data_file(self.handles.store, schema, data_file, index.deletes_for(data_file)))
        rows = pa.Table.from_batches(batches, schema=compat.arrow_schema(schema))
        if self.flaws.drop_last_row and rows.num_rows:
            rows = rows.slice(0, rows.num_rows - 1)
        group.rows = rows

    def _write_group(self, group: _Group, state: TableState, view: TableView) -> None:
        if group.rows is None or group.rows.num_rows == 0:
            return
        first = group.files[0]
        location = state.metadata.location.rstrip("/")
        path = f"{location}/data/{group.partition_path}/{self.name}-{self.handles.ids.uuid()}.parquet"
        sequence = UNASSIGNED_SEQUENCE if self.flaws.fresh_sequence else view.sequence_number
        shift = 1 if self.flaws.misfile_output else 0
        group.output = write_data_file(
            self.handles.store,
            path,
            state.metadata.schema(),
            [group.rows],
            PartitionTarget(first.spec_id, tuple(value + shift for value in first.partition), first.partition_path),
            data_sequence_number=sequence,
        )

    def _commit_group(self, table: str, group: _Group, view: TableView, committer: Committer) -> None:
        action = f"compact:{group.partition_path}"
        change = self._change(group, view)
        try:
            result = committer.commit(table, change, run_id=self.name)
        except ValidationConflictError as err:
            group.result = GroupOutcome(action, OutcomeKind.VALIDATION, str(err))
        except (AmbiguousCommitError, TransientStoreError) as err:
            # Whether the commit landed is unknown: the output may be live and must stay.
            group.result = GroupOutcome(action, OutcomeKind.FAILED, f"commit state unknown: {err}")
            group.keep_output = not self.flaws.delete_after_ambiguous
        except CommitConflictError as err:
            group.result = GroupOutcome(action, OutcomeKind.CONFLICT, str(err))
        else:
            group.keep_output = True
            group.result = GroupOutcome(
                action,
                OutcomeKind.COMMITTED,
                snapshot_id=None if self.flaws.deny_commit else result.snapshot_id,
                attempts=result.attempts,
                files_added=tuple(ref.path for ref in change.add),
                files_removed=change.remove,
            )

    def _bug_check(self) -> None:
        if self.flaws.raise_in_plan:
            raise RuntimeError("planning failed")

    def _compact(self, request: MaintenanceRequest) -> Phases:
        h = self.handles
        self._bug_check()
        state = h.catalog.load(request.table)
        view = load_view(state, h.store)
        groups = self._groups(view, request.partitions, int(request.options.get("min_input_files", 2)))
        yield Phase.PLAN
        if not groups:
            return Outcome(OpKind.COMPACT, OutcomeKind.NOTHING_TO_DO, "no partition has enough files")
        index = DeleteIndex(view)
        for group in groups:
            self._read_group(group, state, index)
        yield Phase.READ
        for group in groups:
            self._write_group(group, state, view)
        yield Phase.WRITE
        committer = self._committer()
        for group in groups:
            try:
                committer.validate(request.table, self._change(group, view))
            except ValidationConflictError as err:
                group.result = GroupOutcome(f"compact:{group.partition_path}", OutcomeKind.VALIDATION, str(err))
        yield Phase.VALIDATE
        for group in groups:
            if group.result is None:
                self._commit_group(request.table, group, view, committer)
        yield Phase.COMMIT
        for group in groups:
            if group.output is not None and not group.keep_output:
                h.store.delete(group.output.path)
        yield Phase.CLEANUP
        return self._compact_outcome(groups)

    def _compact_outcome(self, groups: list[_Group]) -> Outcome:
        results = [group.result for group in groups if group.result is not None]
        if self.flaws.report_success_always:
            results = [GroupOutcome(r.action_id, OutcomeKind.COMMITTED, snapshot_id=r.snapshot_id) for r in results]
        kind = most_favourable_kind([r.kind for r in results])
        return Outcome(
            op=OpKind.COMPACT,
            kind=kind,
            reason=next((r.reason for r in results if r.kind is kind), ""),
            planned_actions=len(groups),
            groups=tuple(results),
            snapshot_ids=(
                *(r.snapshot_id for r in results if r.snapshot_id is not None),
                *((PHANTOM_SNAPSHOT,) if self.flaws.report_phantom else ()),
            ),
            files_added=tuple(p for r in results for p in r.files_added),
            files_removed=tuple(p for r in results for p in r.files_removed),
        )

    # --- expiry --------------------------------------------------------------------------

    def _expirable(self, state: TableState, older_than_age_ms: int, retain_last: int) -> list[int]:
        metadata = state.metadata
        keep = {ref.snapshot_id for ref in metadata.refs.values()}
        for ref in metadata.refs.values():
            if ref.snapshot_ref_type != SnapshotRefType.BRANCH:
                continue
            snapshot = metadata.snapshot_by_id(ref.snapshot_id)
            depth = 0
            while snapshot is not None:
                if depth < retain_last or snapshot.timestamp_ms >= older_than_age_ms:
                    keep.add(snapshot.snapshot_id)
                depth += 1
                parent = snapshot.parent_snapshot_id
                snapshot = metadata.snapshot_by_id(parent) if parent is not None else None
        return sorted(
            s.snapshot_id
            for s in metadata.snapshots
            if s.snapshot_id not in keep and s.timestamp_ms < older_than_age_ms
        )

    def _still_reachable(self, state: TableState) -> frozenset[str]:
        h = self.handles
        everything = reachable(state, h.store)
        if self.flaws.reachable_from_main_only:
            from_main = snapshot_reachable(state, h.store, _main_ancestors(state)).all_paths()
            return from_main | everything.metadata_files | everything.statistics_files
        return everything.all_paths()

    def _expire(self, request: MaintenanceRequest) -> Phases:
        h = self.handles
        state = h.catalog.load(request.table)
        older_than = h.clock.now_ms() - int(request.options.get("older_than_age_ms", 0))
        expired = self._expirable(state, older_than, int(request.options.get("retain_last", 1)))
        yield Phase.PLAN
        if not expired:
            return Outcome(OpKind.EXPIRE, OutcomeKind.NOTHING_TO_DO, "no snapshot is old enough")
        before = snapshot_reachable(state, h.store, expired)
        yield Phase.READ

        def build(current: TableState) -> MetadataChange | None:
            remaining = [i for i in expired if current.metadata.snapshot_by_id(i) is not None]
            if not remaining:
                return None
            return (AssertTableUUID(uuid=current.metadata.table_uuid),), (
                RemoveSnapshotsUpdate.model_validate({"snapshot-ids": remaining}),
            )

        try:
            result = self._committer().commit_metadata(request.table, build, operation="expire")
        except AmbiguousCommitError as err:
            return Outcome(OpKind.EXPIRE, OutcomeKind.FAILED, f"ambiguous: {err}", planned_actions=1)
        except CommitConflictError as err:
            return Outcome(OpKind.EXPIRE, OutcomeKind.CONFLICT, str(err), planned_actions=1)
        yield Phase.COMMIT
        doomed = sorted(before.all_paths() - self._still_reachable(result.state))
        deleted_bytes = 0
        for path in doomed:
            deleted_bytes += h.store.head(path).size_bytes
            h.store.delete(path)
        yield Phase.CLEANUP
        return Outcome(
            OpKind.EXPIRE,
            OutcomeKind.COMMITTED,
            planned_actions=1,
            files_deleted=tuple(doomed),
            bytes_deleted=deleted_bytes,
        )

    # --- orphans -------------------------------------------------------------------------

    def _orphans(self, request: MaintenanceRequest) -> Phases:
        h = self.handles
        options = request.options
        grace = int(options.get("grace_ms", DEFAULT_GRACE_MS))
        location = h.catalog.load(request.table).metadata.location.rstrip("/") + "/"
        listing = list(h.store.list(location))
        yield Phase.PLAN
        live = self._still_reachable(h.catalog.load(request.table))
        yield Phase.READ
        cutoff = h.clock.now_ms() - grace
        candidates = [
            info
            for info in listing
            if normalize_location(info.path) not in live and (self.flaws.ignore_grace or info.created_ms <= cutoff)
        ]
        if listing and len(candidates) / len(listing) > float(options.get("max_delete_fraction", 0.2)):
            return Outcome(
                OpKind.ORPHANS,
                OutcomeKind.SAFETY_ABORT,
                f"{len(candidates)} of {len(listing)} files would be deleted",
                planned_actions=len(candidates),
            )
        yield Phase.VALIDATE
        doomed = candidates if options.get("allow_delete", True) else []
        if self.flaws.leave_half_the_orphans:
            doomed = doomed[: len(doomed) // 2]
        for info in doomed:
            if not self.flaws.claim_deletes:
                h.store.delete(info.path)
        yield Phase.CLEANUP
        return Outcome(
            OpKind.ORPHANS,
            OutcomeKind.COMMITTED if doomed else OutcomeKind.NOTHING_TO_DO,
            planned_actions=len(doomed),
            files_deleted=tuple(info.path for info in doomed),
            bytes_deleted=sum(info.size_bytes for info in doomed),
        )

    # --- dangling deletes ----------------------------------------------------------------

    def _dangling(self, request: MaintenanceRequest) -> Phases:
        h = self.handles
        view = load_view(h.catalog.load(request.table), h.store)
        index = DeleteIndex(view, resolver=lambda delete_file: position_delete_targets(h.store, delete_file))
        chosen = view.delete_files if self.flaws.drop_applicable_deletes else index.dangling()
        paths = tuple(sorted(delete_file.path for delete_file in chosen))
        yield Phase.PLAN
        if not paths or view.snapshot_id is None:
            return Outcome(OpKind.DANGLING, OutcomeKind.NOTHING_TO_DO, "no dangling delete file")
        validation = RewriteValidation(view.snapshot_id, frozenset(), frozenset(paths), check_new_deletes=False)
        change = SnapshotChange(operation="delete", remove=paths, validation=validation)
        try:
            result = self._committer().commit(request.table, change, run_id=self.name)
        except ValidationConflictError as err:
            return Outcome(OpKind.DANGLING, OutcomeKind.VALIDATION, str(err), planned_actions=1)
        except AmbiguousCommitError as err:
            return Outcome(OpKind.DANGLING, OutcomeKind.FAILED, f"ambiguous: {err}", planned_actions=1)
        except CommitConflictError as err:
            return Outcome(OpKind.DANGLING, OutcomeKind.CONFLICT, str(err), planned_actions=1)
        yield Phase.COMMIT
        return Outcome(
            OpKind.DANGLING,
            OutcomeKind.COMMITTED,
            planned_actions=1,
            snapshot_ids=(result.snapshot_id,),
            files_removed=paths,
        )


def correct_engine(handles: EngineHandles) -> MaintenanceEngine:
    return FullRewriteEngine(handles)


def second_engine(handles: EngineHandles) -> MaintenanceEngine:
    """The same engine under another name, for scenarios with two maintainers."""
    return FullRewriteEngine(handles, name="second-rewrite")


def flawed(**flaws: bool) -> EngineFactory:
    """A factory for the engine with the named mistakes switched on."""

    def factory(handles: EngineHandles) -> MaintenanceEngine:
        return FullRewriteEngine(handles, Flaws(**flaws), name="flawed-" + "-".join(sorted(flaws)))

    return factory


def skip_validation_engine(handles: EngineHandles) -> MaintenanceEngine:
    """Importable by name, for repro scripts."""
    return flawed(skip_validation=True)(handles)
