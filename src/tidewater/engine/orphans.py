"""Orphan cleanup (plan section 3.7), in the order that makes it safe.

1. List storage under the table location, completely.
2. Only then load fresh metadata and compute the reachable set. A file committed while the
   listing ran is then either absent from the listing or reachable.
3. Candidates are listed objects that are unreachable and older than the grace window.
4. Abort with no deletes when a safety check fails.
5. Delete through the deletion proof.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tidewater.core.errors import SafetyAbortError, StoreError, TidewaterError
from tidewater.core.outcome import GroupOutcome, Outcome, OutcomeKind
from tidewater.core.plan import Action, Plan
from tidewater.core.protocols import ObjectStore, Stage, TableState
from tidewater.core.types import ObjectInfo, OpKind, Phase
from tidewater.engine.context import EngineContext
from tidewater.engine.cost import OrphanShape
from tidewater.engine.deleter import Deleter, DeleteReport
from tidewater.engine.outcomes import failed_outcome
from tidewater.engine.planfile import actions_for
from tidewater.engine.proof import (
    REASON_SHARED_LOCATION,
    Claim,
    Reach,
    normalized_or_none,
    older_than_grace,
    shared_location_problem,
)
from tidewater.engine.run import DONE, Step
from tidewater.iceberg.paths import PathGuard, normalize_location
from tidewater.iceberg.reachability import ReachableSet, reachable

ACTION_ID = "orphans"
ReachableFn = Callable[[TableState, ObjectStore], ReachableSet]


@dataclass(frozen=True, slots=True)
class Listing:
    """Every object under the table location. ``before`` was loaded before the listing started
    and is used for the location only, never for reachability."""

    before: TableState
    objects: tuple[ObjectInfo, ...]


@dataclass(frozen=True, slots=True)
class Scan:
    """Result of steps 2 to 4. ``abort_reason`` is set when a safety check failed."""

    state: TableState
    reach: Reach
    listed: int
    candidates: tuple[ObjectInfo, ...]
    manifests_read: int = 0
    abort_reason: str | None = None
    manifest_lists_read: int = 0
    proof_follows: bool = False


def list_storage(ctx: EngineContext, identifier: str) -> Listing:
    """Step 1. A listing that raises is incomplete, and an incomplete listing is a safety abort."""
    before = ctx.catalog.load(identifier)
    prefix = before.metadata.location.rstrip("/") + "/"
    try:
        with ctx.meter.scope(OpKind.ORPHANS.value, Stage.LIST):
            objects = tuple(ctx.store.list(prefix))
    except StoreError as err:
        raise SafetyAbortError(f"listing {prefix} failed, so it is incomplete: {type(err).__name__}: {err}") from err
    return Listing(before, objects)


def metadata_for_reachability(ctx: EngineContext, identifier: str, loaded_before_listing: TableState) -> TableState:
    """Step 2: the metadata the reachable set is computed from is loaded after the listing.

    The state loaded before the listing must not be used: a file committed while the listing
    ran would be listed, unreachable from that older state, and deleted.
    """
    del loaded_before_listing
    return ctx.catalog.load(identifier)


def find_candidates(
    objects: Sequence[ObjectInfo], reach: Reach, guard: PathGuard, now_ms: int, grace_ms: int
) -> tuple[ObjectInfo, ...]:
    """Step 3: listed, inside the table, unreachable, and older than the grace window."""
    found: list[ObjectInfo] = []
    for info in objects:
        normalized = normalized_or_none(guard, info.path)
        if normalized is None or normalized in reach.paths:
            continue
        if older_than_grace(info.created_ms, now_ms, grace_ms):
            found.append(info)
    return tuple(found)


def listing_problem(listing: Listing) -> str | None:
    """The metadata file that was current before the listing started must be in the listing."""
    if not listing.objects:
        return "the listing is empty"
    expected = normalize_location(listing.before.metadata_location)
    root = normalize_location(listing.before.metadata.location).rstrip("/") + "/"
    if not expected.startswith(root):
        return None
    if expected not in {normalize_location(info.path) for info in listing.objects}:
        return f"the listing is incomplete: it lacks the current metadata file {expected}"
    return None


def empty_categories(state: TableState, reachable_set: ReachableSet) -> list[str]:
    """Reference categories that are empty although the metadata says they cannot be."""
    empty: list[str] = []
    if not reachable_set.metadata_files:
        empty.append("metadata files")
    if state.metadata.snapshots and not reachable_set.manifest_lists:
        empty.append("manifest lists")
    current = state.metadata.current_snapshot()
    summary = current.summary.additional_properties if current is not None and current.summary is not None else {}
    if int(summary.get("total-data-files", "0") or 0) > 0:
        if not reachable_set.manifests:
            empty.append("manifests")
        if not reachable_set.data_files:
            empty.append("data files")
    return empty


def over_fraction(candidates: int, listed: int, max_fraction: float) -> bool:
    return candidates > max_fraction * listed


def table_problem(
    listing: Listing, state: TableState, reachable_set: ReachableSet, candidates: int, limit: float
) -> str | None:
    """A failed safety check that needs nothing but the listing and the table itself, or None."""
    empty = empty_categories(state, reachable_set)
    if empty:
        return f"the reachable set has no {' and no '.join(empty)}, which this table must have"
    if over_fraction(candidates, len(listing.objects), limit):
        return (
            f"{candidates} of {len(listing.objects)} listed files would be deleted, more than the limit of {limit:.0%}"
        )
    return None


def safety_problem(ctx: EngineContext, found: Scan, listing: Listing, reachable_set: ReachableSet) -> str | None:
    """Step 4: the first failed safety check, or None.

    The order is: an incomplete listing, a table location shared with another table, an
    empty reference category, too large a fraction. The shared location costs a pass over
    the whole catalog and the deletion proof makes the same pass for every delete, so a
    scan whose candidates go on to the proof (``found.proof_follows``) leaves it to the
    proof, unless the scan stops here anyway (docs/adr/0103).
    """
    problem = listing_problem(listing)
    if problem is not None:
        return problem
    limit = ctx.config.max_delete_fraction
    later = table_problem(listing, found.state, reachable_set, len(found.candidates), limit)
    if later is not None or not found.candidates or not found.proof_follows:
        return shared_location_problem(ctx, found.state) or later
    return None


def scan(
    ctx: EngineContext,
    identifier: str,
    listing: Listing,
    reachable_fn: ReachableFn = reachable,
    *,
    proof_follows: bool = False,
) -> Scan:
    """Steps 2 to 4 for a finished listing.

    ``proof_follows`` says the caller hands every candidate to the deletion proof, as the
    operation does and the dry run does not.
    """
    state = metadata_for_reachability(ctx, identifier, listing.before)
    reachable_set = reachable_fn(state, ctx.store)
    reach = Reach(state.metadata_location, reachable_set.all_paths())
    guard = PathGuard(state.metadata.location)
    candidates = find_candidates(listing.objects, reach, guard, ctx.clock.now_ms(), ctx.config.grace_ms)
    found = Scan(
        state,
        reach,
        len(listing.objects),
        candidates,
        manifests_read=len(reachable_set.manifests),
        manifest_lists_read=len(reachable_set.manifest_lists),
        proof_follows=proof_follows,
    )
    return dataclasses.replace(found, abort_reason=safety_problem(ctx, found, listing, reachable_set))


def plan_actions(ctx: EngineContext, identifier: str) -> list[Action]:
    """The dry run: list, scan, and describe what a cleanup would delete."""
    result = scan(ctx, identifier, list_storage(ctx, identifier))
    if result.abort_reason is not None:
        raise SafetyAbortError(f"orphan cleanup would abort: {result.abort_reason}")
    if not result.candidates:
        return []
    total = sum(info.size_bytes for info in result.candidates)
    shape = OrphanShape(
        objects_listed=result.listed,
        manifests_read=result.manifests_read,
        files_deleted=len(result.candidates),
        manifest_lists_read=result.manifest_lists_read,
    )
    return [
        Action(
            id=ACTION_ID,
            op=OpKind.ORPHANS,
            partition_path=None,
            inputs=tuple(sorted(info.path for info in result.candidates)),
            input_bytes=total,
            params={"listed": result.listed, "grace_ms": ctx.config.grace_ms},
            cost=ctx.cost.orphans(shape),
            reason=(
                f"{len(result.candidates)} of {result.listed} listed files are unreachable and older than "
                f"{ctx.config.grace_ms} ms; {total} bytes"
            ),
        )
    ]


class OrphanOperation:
    """Phases: READ (list storage), PLAN (metadata, reachable set, candidates, safety), CLEANUP."""

    op = OpKind.ORPHANS

    def __init__(
        self,
        ctx: EngineContext,
        identifier: str,
        run_id: str,
        planned: Plan | None = None,
        reachable_fn: ReachableFn = reachable,
    ) -> None:
        self._ctx = ctx
        self._identifier = identifier
        self._run_id = run_id
        self._planned = planned
        self._reachable_fn = reachable_fn
        self._listing: Listing | None = None
        self._scan: Scan | None = None
        self._candidates: tuple[ObjectInfo, ...] = ()
        self._report = DeleteReport()
        self._result: Outcome | None = None

    def first_steps(self) -> Sequence[Step]:
        return [(Phase.READ, self._read)]

    def abort(self, error: TidewaterError) -> None:
        self._result = failed_outcome(self.op, error, planned_actions=1 if self._candidates else 0)

    def _read(self) -> Sequence[Step]:
        self._listing = list_storage(self._ctx, self._identifier)
        return [(Phase.PLAN, self._plan)]

    def _plan(self) -> Sequence[Step]:
        if self._listing is None:
            return DONE
        result = scan(self._ctx, self._identifier, self._listing, self._reachable_fn, proof_follows=True)
        if result.abort_reason is not None:
            raise SafetyAbortError(result.abort_reason)
        self._scan = result
        self._candidates = self._narrowed(result.candidates)
        if self._candidates:
            return [(Phase.CLEANUP, self._cleanup)]
        if result.candidates:
            # The plan file left nothing to delete, so no proof will make the check the scan left to it.
            problem = shared_location_problem(self._ctx, result.state)
            if problem is not None:
                raise SafetyAbortError(problem)
        return DONE

    def _planned_paths(self) -> frozenset[str] | None:
        if self._planned is None:
            return None
        return frozenset(path for action in actions_for(self._planned, self.op) for path in action.inputs)

    def _narrowed(self, candidates: tuple[ObjectInfo, ...]) -> tuple[ObjectInfo, ...]:
        """With a plan file, only candidates that are both in the plan and found again now."""
        planned = self._planned_paths()
        if planned is None:
            return candidates
        wanted = {normalize_location(path) for path in planned}
        return tuple(info for info in candidates if normalize_location(info.path) in wanted)

    def _cleanup(self) -> Sequence[Step]:
        if self._scan is None:
            return DONE
        planned = self._planned_paths()
        paths = [info.path for info in self._candidates]
        authorized = planned if planned is not None else paths
        claim = Claim(paths, authorized, grace_ms=self._ctx.config.grace_ms, hint=self._scan.reach)
        self._report = Deleter(self._ctx, self._identifier, self._run_id).delete(claim, why="orphan")
        shared = [item.reason for item in self._report.rejected if item.reason.startswith(REASON_SHARED_LOCATION)]
        if shared:
            # The check the scan left to the proof failed: the same abort the scan would have made.
            self._candidates = ()
            raise SafetyAbortError(shared[0])
        return DONE

    def outcome(self) -> Outcome:
        if self._result is not None:
            return self._result
        if not self._candidates:
            return Outcome(op=self.op, kind=OutcomeKind.NOTHING_TO_DO, reason="no orphan files past the grace window")
        kind, reason = _summary(self._report)
        named = self._report.would_delete or tuple(item.path for item in self._report.rejected)
        return Outcome(
            op=self.op,
            kind=kind,
            reason=reason,
            planned_actions=1,
            groups=(GroupOutcome(ACTION_ID, kind, reason, files_removed=named),),
            files_deleted=self._report.deleted,
            bytes_deleted=self._report.bytes_deleted,
        )


def _summary(report: DeleteReport) -> tuple[OutcomeKind, str]:
    if report.rejected:
        return OutcomeKind.SAFETY_ABORT, f"nothing deleted: {report.rejection_summary()}"
    if report.would_delete:
        return OutcomeKind.REFUSED, (
            f"allow_delete is off: {len(report.would_delete)} orphan file(s), "
            f"{report.would_delete_bytes} bytes, would be deleted"
        )
    if not report.deleted:
        return OutcomeKind.NOTHING_TO_DO, "the orphan files were already gone"
    return OutcomeKind.COMMITTED, f"deleted {len(report.deleted)} orphan file(s), {report.bytes_deleted} bytes"
