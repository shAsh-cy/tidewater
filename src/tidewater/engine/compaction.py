"""The rewrite executor (plan section 3.3, docs/adr/0020 and 0022).

Phases: PLAN once, then per group READ, WRITE, VALIDATE, COMMIT, CLEANUP. Every group is
read as of the starting snapshot pinned in PLAN, with every delete that applied at that
snapshot, and committed as one ``replace`` snapshot whose new files carry the starting
snapshot's sequence number. A group that fails loses only its own work.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from tidewater.core.errors import RefusedError, TidewaterError, ValidationConflictError
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind, summary_kind
from tidewater.core.plan import Action, Plan
from tidewater.core.protocols import TableState
from tidewater.core.types import (
    CommitResult,
    FileContent,
    FileRef,
    OpKind,
    Phase,
    RewriteValidation,
    SnapshotChange,
    TableView,
)
from tidewater.engine.audit import ACTION_REMOVE_ENTRY, AuditRecord
from tidewater.engine.context import EngineContext
from tidewater.engine.deleter import Deleter
from tidewater.engine.outcomes import failed_group, failure_kind, failure_reason, may_delete_written_files
from tidewater.engine.planfile import actions_for, assemble_plan, starting_snapshot_gone
from tidewater.engine.planner import compaction_actions
from tidewater.engine.proof import Claim, Reach
from tidewater.engine.rolling import RollingWriter, RollTarget
from tidewater.engine.run import DONE, Step
from tidewater.iceberg.committer import OPERATION_PROPERTY, Committer, refuse_unsupported_format
from tidewater.iceberg.datafile import PartitionTarget
from tidewater.iceberg.delete_index import DeleteIndex, equality_sequence_applies, is_global_delete
from tidewater.iceberg.metadata import MetadataReader, SnapshotMemo, load_located_view
from tidewater.iceberg.scan import DeleteFileCache, ReadOptions, read_data_file

ACTION_ID_PROPERTY = "tidewater.action-id"
DATA_PATH_PROPERTY = "write.data.path"


def output_partition(inputs: Sequence[FileRef]) -> PartitionTarget:
    """Replacement files go under the spec and partition values of the group's input files."""
    first = inputs[0]
    if any((file.spec_id, file.partition) != (first.spec_id, first.partition) for file in inputs):
        raise ValidationConflictError("a rewrite group mixes files of different partitions")
    return PartitionTarget(first.spec_id, first.partition, first.partition_path)


def replacement_sequence_number(starting_view: TableView) -> int:
    """Replacement files carry the starting snapshot's sequence number, so an equality delete
    committed while the rewrite ran is newer than them and still applies (docs/adr/0020)."""
    return starting_view.sequence_number


PartitionKey = tuple[int, tuple[Any, ...]]


@dataclass(frozen=True, slots=True)
class LiveFiles:
    """The live data files of the starting snapshot, indexed once for every group to ask."""

    by_path: Mapping[str, FileRef]
    by_partition: Mapping[PartitionKey, Sequence[FileRef]]

    @staticmethod
    def of(view: TableView) -> LiveFiles:
        by_partition: dict[PartitionKey, list[FileRef]] = defaultdict(list)
        for file in view.data_files:
            by_partition[(file.spec_id, file.partition)].append(file)
        return LiveFiles(view.data_by_path(), by_partition)


def removable_deletes(
    index: DeleteIndex, live: LiveFiles, group: Sequence[FileRef], already_rewritten: Collection[str]
) -> tuple[str, ...]:
    """Delete files applied to the group that apply to no live data file outside it.

    Files of the same partition are asked through the exact index. A file of another
    partition can only be reached by a global equality delete, by the sequence number rule,
    and the other partitions are walked only when the group has such a delete. Files this
    run already rewrote are no longer live and do not count.
    """
    applied = {delete.path: delete for file in group for delete in index.deletes_for(file)}
    if not applied:
        return ()
    gone = {file.path for file in group} | set(already_rewritten)
    partitions = {(file.spec_id, file.partition) for file in group}
    needed: set[str] = set()
    for key in partitions:
        for file in live.by_partition.get(key, ()):
            if file.path not in gone:
                needed.update(delete.path for delete in index.deletes_for(file))
    global_deletes = [
        delete
        for delete in applied.values()
        if delete.content is FileContent.EQUALITY_DELETES and is_global_delete(delete)
    ]
    if global_deletes:
        for key, files in live.by_partition.items():
            if key not in partitions:
                needed.update(_reached_by(global_deletes, files, gone))
    return tuple(sorted(set(applied) - needed))


def _reached_by(global_deletes: Sequence[FileRef], files: Sequence[FileRef], gone: Collection[str]) -> set[str]:
    """The global equality deletes that still apply to one of ``files``."""
    return {
        delete.path
        for file in files
        if file.path not in gone
        for delete in global_deletes
        if equality_sequence_applies(file.data_sequence_number, delete.data_sequence_number)
    }


def assumed_gone(
    index: DeleteIndex, live: LiveFiles, removable: Collection[str], already_rewritten: Collection[str]
) -> frozenset[str]:
    """Files this run already rewrote that one of the dropped delete files applied to.

    ``removable_deletes`` did not count them because an earlier group's commit removed them.
    That holds only while that commit is in the branch, so the committer is told to check it
    against the head on every attempt (spec review H3).
    """
    if not removable or not already_rewritten:
        return frozenset()
    dropped = set(removable)
    return frozenset(
        path
        for path in already_rewritten
        if path in live.by_path and any(delete.path in dropped for delete in index.deletes_for(live.by_path[path]))
    )


def data_directory(state: TableState) -> str:
    configured = state.metadata.properties.get(DATA_PATH_PROPERTY)
    return (configured or f"{state.metadata.location.rstrip('/')}/data").rstrip("/")


@dataclass(slots=True)
class _Group:
    """Working state of one rewrite group."""

    number: int
    action: Action
    inputs: tuple[FileRef, ...] = ()
    deletes: dict[str, tuple[FileRef, ...]] = field(default_factory=dict)
    cache: DeleteFileCache | None = None
    writer: RollingWriter | None = None
    change: SnapshotChange | None = None
    failure: TidewaterError | None = None
    outcome: GroupOutcome | None = None
    deleted: tuple[str, ...] = ()
    bytes_deleted: int = 0


@dataclass(frozen=True, slots=True)
class _Start:
    """What PLAN pinned: the state it loaded and the view of the starting snapshot.

    ``live`` and ``manifest_of`` are built once here because every group asks them: the
    live data files by path and by partition, and the manifest each live file's entry was
    read from.
    """

    state: TableState
    view: TableView
    index: DeleteIndex
    plan_sha256: str
    live: LiveFiles
    manifest_of: Mapping[str, str]


class CompactionOperation:
    op = OpKind.COMPACT

    def __init__(
        self,
        ctx: EngineContext,
        identifier: str,
        run_id: str,
        planned: Plan | None = None,
        partitions: Sequence[str] | None = None,
    ) -> None:
        self._ctx = ctx
        self._identifier = identifier
        self._run_id = run_id
        self._planned = planned
        self._partitions = partitions
        self._memo = SnapshotMemo()
        self._committer: Committer = ctx.committer(memo=self._memo)
        self._start: _Start | None = None
        self._groups: list[_Group] = []
        self._rewritten: set[str] = set()
        self._aborted: TidewaterError | None = None
        self._reading: DeleteFileCache | None = None
        self._reach: Reach | None = None

    def first_steps(self) -> Sequence[Step]:
        return [(Phase.PLAN, self._plan)]

    def abort(self, error: TidewaterError) -> None:
        self._aborted = error

    # --- PLAN ------------------------------------------------------------------------------

    def _plan(self) -> Sequence[Step]:
        ctx = self._ctx
        state = ctx.catalog.load(self._identifier)
        refuse_unsupported_format(state)
        if self._planned is None:
            located = load_located_view(self._reader(state), state.identifier)
            view = located.view
            actions: Sequence[Action] = compaction_actions(ctx, view, self._partitions)
            plan_sha256 = assemble_plan(ctx, state, actions).sha256
        else:
            if starting_snapshot_gone(self._planned, state):
                raise RefusedError(
                    f"the plan's starting snapshot {self._planned.starting_snapshot_id} is no longer in the table"
                )
            located = load_located_view(self._reader(state), state.identifier, self._planned.starting_snapshot_id)
            view = located.view
            actions = actions_for(self._planned, self.op)
            plan_sha256 = self._planned.sha256
        if view.snapshot_id is None or not actions:
            return DONE
        index = DeleteIndex(view, resolver=self._position_targets)
        self._start = _Start(state, view, index, plan_sha256, LiveFiles.of(view), located.manifest_of)
        self._groups = [_Group(number, action) for number, action in enumerate(actions, start=1)]
        return self._steps_from(0)

    def _reader(self, state: TableState) -> MetadataReader:
        """A reader that leaves the manifest list it reads where the committer finds it."""
        return MetadataReader(state.metadata, self._ctx.store, memo=self._memo)

    def _position_targets(self, delete_file: FileRef) -> frozenset[str]:
        """The delete index asks which data files a position delete file names. The answer
        comes from the cache of the group being read, which keeps the decoded file for the
        positions the same group needs next, so the file is fetched once."""
        cache = self._reading if self._reading is not None else DeleteFileCache(self._ctx.store)
        return cache.targets(delete_file)

    def _steps_from(self, position: int) -> Sequence[Step]:
        if position >= len(self._groups):
            return DONE
        return [(Phase.READ, partial(self._read, position))]

    def _failed(self, position: int, error: TidewaterError) -> Sequence[Step]:
        group = self._groups[position]
        group.failure = error
        group.outcome = failed_group(group.action.id, error)
        return [(Phase.CLEANUP, partial(self._cleanup, position))]

    # --- per group -------------------------------------------------------------------------

    def _resolve_inputs(self, start: _Start, action: Action) -> tuple[FileRef, ...]:
        """The plan names paths; the files themselves come from the starting snapshot."""
        live = start.live.by_path
        missing = [path for path in action.inputs if path not in live]
        if missing or not action.inputs:
            raise ValidationConflictError(
                f"{len(missing)} input file(s) of {action.id} are not live in the starting snapshot",
                paths=tuple(missing),
            )
        return tuple(live[path] for path in action.inputs)

    def _read(self, position: int) -> Sequence[Step]:
        """Resolve the group's files and load the delete files that apply to them."""
        group = self._groups[position]
        start = self._start
        if start is None:
            return DONE
        group.cache = self._reading = DeleteFileCache(self._ctx.store)
        try:
            group.inputs = self._resolve_inputs(start, group.action)
            group.deletes = {file.path: start.index.deletes_for(file) for file in group.inputs}
            for file in group.inputs:
                for delete in group.deletes[file.path]:
                    _load_delete(group.cache, delete, file.path)
        except TidewaterError as error:
            return self._failed(position, error)
        finally:
            self._reading = None
        return [(Phase.WRITE, partial(self._write, position))]

    def _next_path(self, start: _Start, group: _Group, partition: PartitionTarget) -> Callable[[], str]:
        directory = data_directory(start.state)
        middle = f"{partition.partition_path}/" if partition.partition_path else ""
        counter = itertools.count(1)
        return lambda: f"{directory}/{middle}{self._run_id}-{group.number:04d}-{next(counter):04d}.parquet"

    def _write(self, position: int) -> Sequence[Step]:
        """Stream the live rows of the group into replacement files and build the change."""
        group = self._groups[position]
        start = self._start
        if start is None:
            return DONE
        try:
            added = self._rewrite(start, group)
            removable = removable_deletes(start.index, start.live, group.inputs, self._rewritten)
            earlier = assumed_gone(start.index, start.live, removable, self._rewritten)
        except TidewaterError as error:
            return self._failed(position, error)
        finally:
            group.cache = None
        group_paths = tuple(file.path for file in group.inputs)
        group.change = SnapshotChange(
            operation="replace",
            add=added,
            remove=group_paths + removable,
            explicit_sequence=True,
            validation=RewriteValidation(
                start.view.snapshot_id or 0,
                frozenset(group_paths),
                frozenset(removable),
                assumed_gone_paths=earlier,
            ),
            summary={OPERATION_PROPERTY: self.op.value, ACTION_ID_PROPERTY: group.action.id},
        )
        return [(Phase.VALIDATE, partial(self._validate, position))]

    def _rewrite(self, start: _Start, group: _Group) -> tuple[FileRef, ...]:
        """Write the group's live rows into files of the target size and return them."""
        ctx = self._ctx
        schema = start.state.metadata.schema()
        partition = output_partition(group.inputs)
        group.writer = RollingWriter(
            ctx.store,
            schema,
            RollTarget(
                partition,
                target_bytes=ctx.config.target_file_size_bytes,
                data_sequence_number=replacement_sequence_number(start.view),
                properties=start.state.metadata.properties,
            ),
            self._next_path(start, group, partition),
        )
        options = ReadOptions(batch_size=ctx.config.row_batch_size, cache=group.cache)
        for file in group.inputs:
            for batch in read_data_file(ctx.store, schema, file, group.deletes[file.path], options):
                group.writer.write(batch)
        return group.writer.finish()

    def _validate(self, position: int) -> Sequence[Step]:
        group = self._groups[position]
        if group.change is None:
            return DONE
        try:
            self._committer.validate(self._identifier, group.change)
        except TidewaterError as error:
            return self._failed(position, error)
        return [(Phase.COMMIT, partial(self._commit, position))]

    def _commit(self, position: int) -> Sequence[Step]:
        group = self._groups[position]
        start = self._start
        if group.change is None or start is None:
            return DONE
        change = group.change
        located = {path: start.manifest_of[path] for path in change.remove if path in start.manifest_of}
        try:
            result = self._committer.commit(
                self._identifier, change, run_id=self._run_id, plan_sha256=start.plan_sha256, located=located
            )
        except TidewaterError as error:
            return self._failed(position, error)
        self._record_commit(group, change, result)
        return [(Phase.CLEANUP, partial(self._cleanup, position))]

    def _record_commit(self, group: _Group, change: SnapshotChange, result: CommitResult) -> None:
        self._rewritten.update(file.path for file in group.inputs)
        group.outcome = GroupOutcome(
            action_id=group.action.id,
            kind=OutcomeKind.COMMITTED,
            reason=f"rewrote {len(group.inputs)} file(s) into {len(change.add)}",
            snapshot_id=result.snapshot_id,
            attempts=result.attempts,
            files_added=tuple(file.path for file in change.add),
            files_removed=change.remove,
        )
        detail = {"snapshot_id": result.snapshot_id, "why": "rewritten", "action": group.action.id}
        now_ms = self._ctx.clock.now_ms()
        self._ctx.audit.append(
            self._identifier,
            [AuditRecord(now_ms, self._run_id, ACTION_REMOVE_ENTRY, path, detail) for path in change.remove],
        )

    def _cleanup(self, position: int) -> Sequence[Step]:
        """After a definite failure, delete the group's replacement files. They were never
        committed. After an ambiguous commit nothing is deleted."""
        group = self._groups[position]
        written = [file.path for file in group.writer.written] if group.writer is not None else []
        if group.failure is not None and written and may_delete_written_files(group.failure):
            claim = Claim(written, authorized=written, hint=self._reach)
            deleter = Deleter(self._ctx, self._identifier, self._run_id)
            try:
                report = deleter.delete(claim, why="uncommitted replacement file", own_writes=True)
            except TidewaterError as error:
                _note(group, f"cleanup failed, {len(written)} file(s) left as orphans: {failure_reason(error)}")
            else:
                # The next failed group's proof reuses this walk while the table has not moved.
                self._reach = report.reach
                group.deleted = report.deleted
                group.bytes_deleted = report.bytes_deleted
                if report.rejected:
                    _note(group, f"cleanup skipped: {report.rejection_summary()}")
        return self._steps_from(position + 1)

    # --- outcome ---------------------------------------------------------------------------

    def outcome(self) -> Outcome:
        outcomes = tuple(group.outcome for group in self._groups if group.outcome is not None)
        kinds = [outcome.kind for outcome in outcomes]
        reasons = [outcome.reason for outcome in outcomes if outcome.kind is not OutcomeKind.COMMITTED]
        if self._aborted is not None:
            kinds.append(failure_kind(self._aborted))
            reasons.append(failure_reason(self._aborted))
        committed = [outcome for outcome in outcomes if outcome.kind is OutcomeKind.COMMITTED]
        summary = f"{len(committed)} of {len(self._groups)} group(s) committed"
        if not self._groups and self._aborted is None:
            summary = "no files to rewrite"
        return Outcome(
            op=self.op,
            kind=summary_kind(kinds),
            reason=f"{summary}; first problem: {reasons[0]}" if reasons else summary,
            planned_actions=len(self._groups),
            groups=outcomes,
            snapshot_ids=tuple(outcome.snapshot_id for outcome in committed if outcome.snapshot_id is not None),
            files_added=tuple(path for outcome in committed for path in outcome.files_added),
            files_removed=tuple(path for outcome in committed for path in outcome.files_removed),
            files_deleted=tuple(path for group in self._groups for path in group.deleted),
            bytes_deleted=sum(group.bytes_deleted for group in self._groups),
        )


def _load_delete(cache: DeleteFileCache, delete: FileRef, data_path: str) -> None:
    if delete.content is FileContent.EQUALITY_DELETES:
        cache.equality_rows(delete)
    else:
        cache.positions(delete, data_path)


def _note(group: _Group, text: str) -> None:
    if group.outcome is not None:
        group.outcome = GroupOutcome(
            action_id=group.outcome.action_id,
            kind=group.outcome.kind,
            reason=f"{group.outcome.reason}; {text}",
            attempts=group.outcome.attempts,
        )
