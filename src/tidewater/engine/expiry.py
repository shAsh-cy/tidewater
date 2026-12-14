"""Snapshot expiry with file cleanup (plan section 3.5, docs/adr/0023).

Selection is a pure function of the table metadata, the clock and the config. The removal
is one metadata-only commit that requires every ref to be where the selection saw it. Files
are cleaned up only after that commit succeeded and matches the attempt, from
the committed metadata: exactly the files the expired snapshots referenced that nothing
references any more.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from pyiceberg.table.metadata import TableMetadata
from pyiceberg.table.refs import SnapshotRef, SnapshotRefType
from pyiceberg.table.snapshots import Snapshot
from pyiceberg.table.update import (
    AssertRefSnapshotId,
    AssertTableUUID,
    RemovePartitionStatisticsUpdate,
    RemoveSnapshotRefUpdate,
    RemoveSnapshotsUpdate,
    TableRequirement,
    TableUpdate,
)

from tidewater.core.errors import TidewaterError, UsageError
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.plan import Action, Plan
from tidewater.core.protocols import TableState
from tidewater.core.types import MAIN_BRANCH, OpKind, Phase
from tidewater.core.units import DAY_MS
from tidewater.engine.audit import ACTION_REMOVE_REF, ACTION_REMOVE_SNAPSHOT, AuditRecord
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.cost import ExpireShape
from tidewater.engine.deleter import Deleter, DeleteReport
from tidewater.engine.outcomes import failed_outcome
from tidewater.engine.planfile import actions_for
from tidewater.engine.proof import Claim, reach_of
from tidewater.engine.run import DONE, Step
from tidewater.iceberg.committer import MetadataChange
from tidewater.iceberg.metadata import MetadataReader
from tidewater.iceberg.reachability import snapshot_reachable
from tidewater.store.location import same_object_key

PROPERTY_MAX_SNAPSHOT_AGE = "history.expire.max-snapshot-age-ms"
PROPERTY_MIN_SNAPSHOTS = "history.expire.min-snapshots-to-keep"
PROPERTY_MAX_REF_AGE = "history.expire.max-ref-age-ms"
DEFAULT_MAX_SNAPSHOT_AGE_MS = 5 * DAY_MS
ACTION_ID = "expire"
PARAM_REMOVE_REFS = "remove_refs"


@dataclass(frozen=True, slots=True)
class Policy:
    """Table-wide retention after combining the config with the table properties."""

    max_snapshot_age_ms: int
    min_snapshots_to_keep: int
    max_ref_age_ms: int | None


@dataclass(frozen=True, slots=True)
class Selection:
    """Snapshots to expire, oldest first, and refs to remove."""

    expired: tuple[int, ...] = ()
    removed_refs: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not self.expired and not self.removed_refs

    def restricted_to(self, snapshot_ids: Collection[int], refs: Collection[str]) -> Selection:
        return Selection(
            tuple(snapshot_id for snapshot_id in self.expired if snapshot_id in snapshot_ids),
            tuple(name for name in self.removed_refs if name in refs),
        )


def _int_property(properties: Mapping[str, str], key: str) -> int | None:
    raw = properties.get(key)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError as err:
        raise UsageError(f"table property {key} is not an integer: {raw!r}") from err


def policy_for(metadata: TableMetadata, config: EngineConfig, now_ms: int) -> Policy:
    """An explicit cutoff option (an age, or a timestamp turned into an age at ``now_ms``)
    wins over the table's age property. For the number of snapshots to keep, the larger of
    ``retain_last`` and the table property wins."""
    properties = metadata.properties
    table_age = _int_property(properties, PROPERTY_MAX_SNAPSHOT_AGE)
    explicit = config.snapshot_age_ms(now_ms)
    age = explicit if explicit is not None else table_age
    return Policy(
        max_snapshot_age_ms=age if age is not None else DEFAULT_MAX_SNAPSHOT_AGE_MS,
        min_snapshots_to_keep=max(config.retain_last, _int_property(properties, PROPERTY_MIN_SNAPSHOTS) or 1),
        max_ref_age_ms=_int_property(properties, PROPERTY_MAX_REF_AGE),
    )


def older_than(timestamp_ms: int, now_ms: int, age_ms: int) -> bool:
    return timestamp_ms < now_ms - age_ms


def ref_expired(name: str, ref: SnapshotRef, snapshot: Snapshot | None, now_ms: int, policy: Policy) -> bool:
    """A ref past its maximum age is removed. ``main`` never is. A ref to a missing snapshot is."""
    if name == MAIN_BRANCH:
        return False
    if snapshot is None:
        return True
    max_age = ref.max_ref_age_ms if ref.max_ref_age_ms is not None else policy.max_ref_age_ms
    return max_age is not None and older_than(snapshot.timestamp_ms, now_ms, max_age)


def ancestry(by_id: Mapping[int, Snapshot], head_id: int) -> list[Snapshot]:
    """The head and its ancestors that are still in the metadata, newest first."""
    chain: list[Snapshot] = []
    current: int | None = head_id
    while current is not None and current in by_id and len(chain) <= len(by_id):
        chain.append(by_id[current])
        current = by_id[current].parent_snapshot_id
    return chain


def branch_retained(chain: Sequence[Snapshot], min_keep: int, now_ms: int, max_age_ms: int) -> set[int]:
    """Walk a branch from its head and keep snapshots while either rule still holds:
    fewer than ``min_keep`` kept so far, or the snapshot is not older than ``max_age_ms``."""
    kept: set[int] = set()
    for snapshot in chain:
        if len(kept) >= min_keep and older_than(snapshot.timestamp_ms, now_ms, max_age_ms):
            break
        kept.add(snapshot.snapshot_id)
    return kept


def _ref_retained(ref: SnapshotRef, by_id: Mapping[int, Snapshot], now_ms: int, policy: Policy) -> set[int]:
    if ref.snapshot_ref_type == SnapshotRefType.TAG:
        return {ref.snapshot_id}
    min_keep = ref.min_snapshots_to_keep if ref.min_snapshots_to_keep is not None else policy.min_snapshots_to_keep
    max_age = ref.max_snapshot_age_ms if ref.max_snapshot_age_ms is not None else policy.max_snapshot_age_ms
    return branch_retained(ancestry(by_id, ref.snapshot_id), max(1, min_keep), now_ms, max_age)


def select(metadata: TableMetadata, now_ms: int, config: EngineConfig) -> Selection:
    """Which snapshots and refs to remove now.

    Kept: per branch, by ancestry, the newest ``min-snapshots-to-keep`` and everything not
    older than the maximum age; the snapshot of every tag; and snapshots on no ref's
    ancestry that are not older than the maximum age. Everything else expires.
    """
    policy = policy_for(metadata, config, now_ms)
    by_id = {snapshot.snapshot_id: snapshot for snapshot in metadata.snapshots}
    removed_refs = sorted(
        name
        for name, ref in metadata.refs.items()
        if ref_expired(name, ref, by_id.get(ref.snapshot_id), now_ms, policy)
    )
    retained: set[int] = set()
    referenced: set[int] = set()
    for name, ref in metadata.refs.items():
        if name in removed_refs:
            continue
        retained |= _ref_retained(ref, by_id, now_ms, policy)
        referenced.update(snapshot.snapshot_id for snapshot in ancestry(by_id, ref.snapshot_id))
    expired = [
        snapshot
        for snapshot in metadata.snapshots
        if snapshot.snapshot_id not in retained
        and (
            snapshot.snapshot_id in referenced or older_than(snapshot.timestamp_ms, now_ms, policy.max_snapshot_age_ms)
        )
    ]
    expired.sort(key=lambda snapshot: (snapshot.timestamp_ms, snapshot.snapshot_id))
    return Selection(tuple(snapshot.snapshot_id for snapshot in expired), tuple(removed_refs))


def newly_unreachable(expired_paths: frozenset[str], still_reachable: frozenset[str]) -> frozenset[str]:
    """Files the expired snapshots referenced that the committed metadata no longer references.

    A file in a manifest shared with a retained snapshot is still reachable and stays.
    """
    return expired_paths - still_reachable


def removal_updates(selection: Selection, metadata: TableMetadata | None = None) -> tuple[TableUpdate, ...]:
    """The updates that remove the selection.

    Removing a snapshot removes its statistics entry with it, but not its partition
    statistics entry: that one stays in the metadata, keeps its file reachable, and the file
    is never deleted. With ``metadata`` given, the partition statistics of the expired
    snapshots are removed explicitly. Only entries that exist are named, because removing a
    missing one is an error.
    """
    updates: list[TableUpdate] = [
        RemoveSnapshotRefUpdate.model_validate({"ref-name": name}) for name in selection.removed_refs
    ]
    if metadata is not None:
        with_statistics = sorted({entry.snapshot_id for entry in metadata.partition_statistics})
        updates.extend(
            RemovePartitionStatisticsUpdate.model_validate({"snapshot-id": snapshot_id})
            for snapshot_id in with_statistics
            if snapshot_id in selection.expired
        )
    if selection.expired:
        updates.append(RemoveSnapshotsUpdate.model_validate({"snapshot-ids": list(selection.expired)}))
    return tuple(updates)


def ref_requirements(metadata: TableMetadata) -> tuple[TableRequirement, ...]:
    """Every ref of the loaded metadata must still point where the selection saw it.

    The catalog applies the removal to whatever metadata is current at the swap, and removing
    a snapshot also removes every ref that points at it. With these requirements a ref that
    moved since the load (an append, a rollback, a tag moved onto an old snapshot) is a
    definite conflict, and the retry selects again from the fresh metadata.
    """
    return tuple(
        AssertRefSnapshotId.model_validate({"ref": name, "snapshot-id": ref.snapshot_id})
        for name, ref in sorted(metadata.refs.items())
    )


def commit_surprise(before: TableState, selection: Selection, after: TableState) -> str | None:
    """Why the committed metadata is not the selection applied to the loaded metadata, or None.

    A ref created under a new name between the load and the swap is covered by no
    requirement; when it points at an expired snapshot the catalog drops it with the
    snapshot, and afterwards nothing in the refs shows it was there. The metadata log does:
    the committed metadata names the file it replaced, and that must be the file the
    selection was made from. Otherwise the files of the expired snapshots are not deleted.
    """
    if MAIN_BRANCH in before.metadata.refs and MAIN_BRANCH not in after.metadata.refs:
        return f"the {MAIN_BRANCH} branch is gone after the commit"
    expected = {
        name: ref.snapshot_id for name, ref in before.metadata.refs.items() if name not in selection.removed_refs
    }
    found = {name: ref.snapshot_id for name, ref in after.metadata.refs.items()}
    if found != expected:
        changed = sorted(name for name in expected.keys() | found.keys() if expected.get(name) != found.get(name))
        return f"refs differ from the attempt after the commit: {', '.join(changed)}"
    log = after.metadata.metadata_log
    replaced = log[-1].metadata_file if log else None
    if replaced is None or same_object_key(replaced) != same_object_key(before.metadata_location):
        return "the commit was applied to other metadata than the selection was made from"
    return None


def describe(selection: Selection) -> str:
    return f"{len(selection.expired)} snapshot(s) to expire, {len(selection.removed_refs)} ref(s) to remove"


def cleanup_shape(ctx: EngineContext, state: TableState, selection: Selection) -> ExpireShape:
    """What the cleanup after this expiry reads and deletes, from the metadata as it is now.

    The cleanup walks the expired snapshots and the retained ones with one reader, so a
    manifest both sides reference is read once, and it is counted once here as well.
    """
    expired_ids = frozenset(selection.expired)
    kept_ids = [s.snapshot_id for s in state.metadata.snapshots if s.snapshot_id not in expired_ids]
    reader = MetadataReader(state.metadata, ctx.store)
    expired = snapshot_reachable(state, ctx.store, expired_ids, reader=reader)
    kept = snapshot_reachable(state, ctx.store, kept_ids, reader=reader)
    return ExpireShape(
        manifest_lists_read=len(expired.manifest_lists | kept.manifest_lists),
        manifests_read=len(expired.manifests | kept.manifests),
        files_deleted=len(newly_unreachable(expired.all_paths(), kept.all_paths())),
    )


def plan_actions(ctx: EngineContext, state: TableState) -> list[Action]:
    now_ms = ctx.clock.now_ms()
    selection = select(state.metadata, now_ms, ctx.config)
    if selection.empty:
        return []
    policy = policy_for(state.metadata, ctx.config, now_ms)
    shape = cleanup_shape(ctx, state, selection)
    return [
        Action(
            id=ACTION_ID,
            op=OpKind.EXPIRE,
            partition_path=None,
            inputs=tuple(str(snapshot_id) for snapshot_id in selection.expired),
            params={PARAM_REMOVE_REFS: list(selection.removed_refs)},
            cost=ctx.cost.expire(shape),
            reason=(
                f"{describe(selection)}; older than {policy.max_snapshot_age_ms} ms, "
                f"keeping at least {policy.min_snapshots_to_keep} per branch"
            ),
        )
    ]


def planned_selection(plan: Plan) -> Selection:
    """What a plan file asks to expire. It only narrows what the fresh selection allows."""
    snapshot_ids: list[int] = []
    refs: list[str] = []
    for action in actions_for(plan, OpKind.EXPIRE):
        snapshot_ids.extend(int(text) for text in action.inputs)
        refs.extend(str(name) for name in action.params.get(PARAM_REMOVE_REFS, ()))
    return Selection(tuple(snapshot_ids), tuple(refs))


class ExpiryOperation:
    """Phases: PLAN (select), COMMIT (metadata-only commit with retry), CLEANUP (proof and deletes)."""

    op = OpKind.EXPIRE

    def __init__(self, ctx: EngineContext, identifier: str, run_id: str, planned: Plan | None = None) -> None:
        self._ctx = ctx
        self._identifier = identifier
        self._run_id = run_id
        self._planned = planned
        self._selection = Selection()
        self._attempted: tuple[TableState, Selection] | None = None
        self._after: TableState | None = None
        self._surprise: str | None = None
        self._unreachable: tuple[str, ...] = ()
        self._report = DeleteReport()
        self._result: Outcome | None = None

    def first_steps(self) -> Sequence[Step]:
        return [(Phase.PLAN, self._plan)]

    def abort(self, error: TidewaterError) -> None:
        outcome = failed_outcome(self.op, error, planned_actions=0 if self._selection.empty else 1)
        if self._after is not None:
            reason = f"snapshots were expired, then file cleanup failed: {outcome.reason}"
            outcome = dataclasses.replace(outcome, reason=reason)
        self._result = outcome

    def _select(self, state: TableState) -> Selection:
        """The fresh selection, narrowed to the plan when one was given."""
        fresh = select(state.metadata, self._ctx.clock.now_ms(), self._ctx.config)
        if self._planned is None:
            return fresh
        wanted = planned_selection(self._planned)
        return fresh.restricted_to(wanted.expired, wanted.removed_refs)

    def _plan(self) -> Sequence[Step]:
        self._selection = self._select(self._ctx.catalog.load(self._identifier))
        if self._selection.empty:
            return DONE
        return [(Phase.COMMIT, self._commit)]

    def _build(self, state: TableState) -> MetadataChange | None:
        """Called on freshly loaded state for every attempt: select again, never beyond the PLAN phase."""
        current = self._select(state).restricted_to(self._selection.expired, self._selection.removed_refs)
        if current.empty:
            return None
        self._attempted = (state, current)
        requirements = (AssertTableUUID(uuid=state.metadata.table_uuid), *ref_requirements(state.metadata))
        return requirements, removal_updates(current, state.metadata)

    def _commit(self) -> Sequence[Step]:
        result = self._ctx.committer().commit_metadata(self._identifier, self._build, operation=self.op.value)
        if not result.committed or self._attempted is None:
            self._attempted = None
            return DONE
        self._after = result.state
        before, selection = self._attempted
        self._surprise = commit_surprise(before, selection, result.state)
        now_ms = self._ctx.clock.now_ms()
        records = [AuditRecord(now_ms, self._run_id, ACTION_REMOVE_REF, name) for name in selection.removed_refs]
        records += [
            AuditRecord(now_ms, self._run_id, ACTION_REMOVE_SNAPSHOT, str(snapshot_id))
            for snapshot_id in selection.expired
        ]
        self._ctx.audit.append(self._identifier, records)
        return [(Phase.CLEANUP, self._cleanup)]

    def _cleanup(self) -> Sequence[Step]:
        if self._attempted is None or self._after is None or self._surprise is not None:
            return DONE
        before, selection = self._attempted
        reader = MetadataReader(before.metadata, self._ctx.store)
        expired_reach = snapshot_reachable(before, self._ctx.store, selection.expired, reader=reader)
        after_reach = reach_of(self._ctx, self._after, reader)
        self._unreachable = tuple(sorted(newly_unreachable(expired_reach.all_paths(), after_reach.paths)))
        claim = Claim(self._unreachable, authorized=self._unreachable, hint=after_reach)
        self._report = Deleter(self._ctx, self._identifier, self._run_id).delete(claim, why="expired")
        return DONE

    def outcome(self) -> Outcome:
        if self._result is not None:
            return self._result
        if self._selection.empty:
            return Outcome(op=self.op, kind=OutcomeKind.NOTHING_TO_DO, reason="no snapshot or ref to expire")
        if self._attempted is None:
            return Outcome(
                op=self.op,
                kind=OutcomeKind.NOTHING_TO_DO,
                reason="nothing selected can be expired any more",
                planned_actions=1,
            )
        selection = self._attempted[1]
        kind, reason = _summary(selection, self._report, self._surprise)
        return Outcome(
            op=self.op,
            kind=kind,
            reason=reason,
            planned_actions=1,
            groups=(GroupOutcome(ACTION_ID, kind, reason, files_removed=self._unreachable),),
            files_removed=self._unreachable,
            files_deleted=self._report.deleted,
            bytes_deleted=self._report.bytes_deleted,
        )


def _summary(selection: Selection, report: DeleteReport, surprise: str | None = None) -> tuple[OutcomeKind, str]:
    done = f"expired {len(selection.expired)} snapshot(s), removed {len(selection.removed_refs)} ref(s)"
    if surprise is not None:
        return OutcomeKind.SAFETY_ABORT, f"{done}; file cleanup aborted, no file was deleted: {surprise}"
    if report.rejected:
        return OutcomeKind.SAFETY_ABORT, f"{done}; file cleanup aborted: {report.rejection_summary()}"
    if report.would_delete:
        return OutcomeKind.COMMITTED, (
            f"{done}; {len(report.would_delete)} file(s), {report.would_delete_bytes} bytes, "
            "would be deleted with allow_delete"
        )
    return OutcomeKind.COMMITTED, f"{done}; deleted {len(report.deleted)} file(s), {report.bytes_deleted} bytes"
