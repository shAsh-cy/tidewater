"""Dangling-delete removal (plan section 3.6).

A delete file is dangling when it applies to no live data file of the current snapshot.
The pass drops its manifest entries in one commit; the committer rewrites a delete manifest
that also holds entries that stay. The delete file itself stays in storage until no
snapshot references it.

Validation: a concurrent commit that removed one of the delete files is a conflict (the
committer checks it), and so is one that added a data file a delete file applies to again.
The second check runs on every state the committer loads, through ``CheckedCatalog``, so
every attempt is built on a state that passed it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from pyiceberg.table.update import TableRequirement, TableUpdate

from tidewater.core.errors import TidewaterError, ValidationConflictError
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.plan import Action, Plan
from tidewater.core.protocols import Catalog, ObjectStore, TableState
from tidewater.core.types import CommitResult, FileRef, OpKind, Phase, RewriteValidation, SnapshotChange, TableView
from tidewater.engine.audit import ACTION_REMOVE_ENTRY, AuditRecord
from tidewater.engine.context import EngineContext
from tidewater.engine.cost import DanglingShape
from tidewater.engine.outcomes import failed_outcome
from tidewater.engine.planfile import actions_for
from tidewater.engine.run import DONE, Step
from tidewater.iceberg.committer import OPERATION_PROPERTY, Committer, refuse_unsupported_format
from tidewater.iceberg.delete_index import DeleteIndex, position_delete_targets
from tidewater.iceberg.metadata import MetadataReader, SnapshotMemo, added_since, head_snapshot_id, load_located_view

ACTION_ID = "dangling"
_MANIFESTS_WRITTEN = 1
"""Estimate for the cost model: one rewritten delete manifest. The cost model adds the
manifest list of the commit itself."""


def exact_index(view: TableView, store: ObjectStore) -> DeleteIndex:
    """A delete index that reads position delete files to learn which data files they name."""
    return DeleteIndex(view, resolver=lambda delete_file: position_delete_targets(store, delete_file))


def dangling_files(index: DeleteIndex) -> tuple[FileRef, ...]:
    """Delete files that apply to no live data file. A delete that still applies to one file stays."""
    return tuple(sorted(index.dangling(), key=lambda delete_file: delete_file.path))


def check_not_revived(
    reader: MetadataReader, state: TableState, starting_snapshot_id: int, delete_files: Sequence[FileRef]
) -> None:
    """Conflict when a snapshot after the start added a data file one of ``delete_files`` applies to.

    ``reader`` reads ``state``; with the committer's memo it reads each snapshot once for
    this check and the committer's own validation together.
    """
    store = reader.store
    head = head_snapshot_id(state)
    if head is None:
        raise ValidationConflictError(f"starting snapshot {starting_snapshot_id} is gone: the branch has no snapshot")
    for delta in added_since(reader, starting_snapshot_id, head):
        added = tuple(ref for ref in delta.added if ref.is_data)
        if not added:
            continue
        view = TableView(
            identifier=state.identifier,
            location=state.metadata.location,
            format_version=state.metadata.format_version,
            snapshot_id=delta.snapshot_id,
            sequence_number=delta.sequence_number,
            manifest_list=None,
            data_files=added,
            delete_files=tuple(delete_files),
        )
        index = exact_index(view, store)
        revived = sorted({delete_file.path for data_file in added for delete_file in index.deletes_for(data_file)})
        if revived:
            raise ValidationConflictError(
                f"snapshot {delta.snapshot_id} added data that {len(revived)} delete file(s) apply to again",
                conflicting_snapshot_id=delta.snapshot_id,
                paths=tuple(revived),
            )


class CheckedCatalog:
    """A Catalog facade that runs a check on every state it loads, before handing it out."""

    def __init__(self, inner: Catalog, check: Callable[[TableState], None]) -> None:
        self._inner = inner
        self._check = check

    def load(self, identifier: str) -> TableState:
        state = self._inner.load(identifier)
        self._check(state)
        return state

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        return self._inner.commit(identifier, requirements, updates)

    def table_locations(self) -> Mapping[str, str]:
        return self._inner.table_locations()


def plan_actions(ctx: EngineContext, view: TableView) -> list[Action]:
    files = dangling_files(exact_index(view, ctx.store))
    if not files:
        return []
    unscoped = sum(1 for delete_file in view.delete_files if delete_file.referenced_data_file is None)
    shape = DanglingShape(
        manifests_read=len(view.manifests),
        manifests_written=_MANIFESTS_WRITTEN,
        manifest_lists_read=1,
        delete_files_read=unscoped,
    )
    return [
        Action(
            id=ACTION_ID,
            op=OpKind.DANGLING,
            partition_path=None,
            inputs=tuple(delete_file.path for delete_file in files),
            input_bytes=sum(delete_file.size_bytes for delete_file in files),
            input_rows=sum(delete_file.record_count for delete_file in files),
            cost=ctx.cost.dangling(shape),
            reason=f"{len(files)} of {len(view.delete_files)} delete files apply to no live data file",
        )
    ]


class DanglingOperation:
    """Phases: PLAN (find dangling delete files at the head), VALIDATE, COMMIT."""

    op = OpKind.DANGLING

    def __init__(self, ctx: EngineContext, identifier: str, run_id: str, planned: Plan | None = None) -> None:
        self._ctx = ctx
        self._identifier = identifier
        self._run_id = run_id
        self._planned = planned
        self._plan_sha256 = planned.sha256 if planned is not None else ""
        self._files: tuple[FileRef, ...] = ()
        self._located: dict[str, str] = {}
        self._change: SnapshotChange | None = None
        self._committer: Committer | None = None
        self._committed: CommitResult | None = None
        self._result: Outcome | None = None

    def first_steps(self) -> Sequence[Step]:
        return [(Phase.PLAN, self._plan)]

    def abort(self, error: TidewaterError) -> None:
        self._result = failed_outcome(self.op, error, planned_actions=1 if self._files else 0)

    def _narrowed(self, files: tuple[FileRef, ...]) -> tuple[FileRef, ...]:
        """With a plan file, only delete files that are both in the plan and dangling now."""
        if self._planned is None:
            return files
        wanted = {path for action in actions_for(self._planned, self.op) for path in action.inputs}
        return tuple(delete_file for delete_file in files if delete_file.path in wanted)

    def _plan(self) -> Sequence[Step]:
        ctx = self._ctx
        state = ctx.catalog.load(self._identifier)
        refuse_unsupported_format(state)
        memo = SnapshotMemo()
        located = load_located_view(MetadataReader(state.metadata, ctx.store, memo=memo), state.identifier)
        view = located.view
        starting = view.snapshot_id
        if starting is None:
            return DONE
        self._files = self._narrowed(dangling_files(exact_index(view, ctx.store)))
        if not self._files:
            return DONE
        files = self._files
        paths = tuple(delete_file.path for delete_file in files)
        self._change = SnapshotChange(
            operation="replace",
            remove=paths,
            validation=RewriteValidation(starting, frozenset(), frozenset(paths), check_new_deletes=False),
            summary={OPERATION_PROPERTY: self.op.value},
        )
        self._located = {path: located.manifest_of[path] for path in paths if path in located.manifest_of}

        def check(loaded: TableState) -> None:
            check_not_revived(MetadataReader(loaded.metadata, ctx.store, memo=memo), loaded, starting, files)

        self._committer = ctx.committer(CheckedCatalog(ctx.catalog, check), memo)
        return [(Phase.VALIDATE, self._validate)]

    def _validate(self) -> Sequence[Step]:
        if self._committer is None or self._change is None:
            return DONE
        self._committer.validate(self._identifier, self._change)
        return [(Phase.COMMIT, self._commit)]

    def _commit(self) -> Sequence[Step]:
        if self._committer is None or self._change is None:
            return DONE
        self._committed = self._committer.commit(
            self._identifier, self._change, run_id=self._run_id, plan_sha256=self._plan_sha256, located=self._located
        )
        now_ms = self._ctx.clock.now_ms()
        detail = {"snapshot_id": self._committed.snapshot_id, "why": "dangling delete file"}
        self._ctx.audit.append(
            self._identifier,
            [AuditRecord(now_ms, self._run_id, ACTION_REMOVE_ENTRY, path, detail) for path in self._change.remove],
        )
        return DONE

    def outcome(self) -> Outcome:
        if self._result is not None:
            return self._result
        if self._committed is None or self._change is None:
            return Outcome(op=self.op, kind=OutcomeKind.NOTHING_TO_DO, reason="no dangling delete files")
        removed = self._change.remove
        reason = f"dropped {len(removed)} dangling delete file(s) from the table metadata"
        group = GroupOutcome(
            ACTION_ID,
            OutcomeKind.COMMITTED,
            reason,
            snapshot_id=self._committed.snapshot_id,
            attempts=self._committed.attempts,
            files_removed=removed,
        )
        return Outcome(
            op=self.op,
            kind=OutcomeKind.COMMITTED,
            reason=reason,
            planned_actions=1,
            groups=(group,),
            snapshot_ids=(self._committed.snapshot_id,),
            files_removed=removed,
        )
