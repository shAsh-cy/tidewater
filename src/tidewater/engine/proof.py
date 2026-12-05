"""The deletion proof (plan section 3.8): the one check every stored-object delete passes.

A path survives only if it is (1) inside the table location, (2) in the plan or in the
run's own candidate list, (3) unreachable from the table metadata as re-read now, and
(4) for orphans, older than the grace window against the clock now. A plan, a listing or an
earlier phase never authorizes a delete by itself. The object the store reports for the
path must be the one these conditions were checked for. And no path survives while the
table location overlaps the location of another table in the catalog.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from tidewater.core.errors import ObjectNotFoundError, PathSafetyError
from tidewater.core.protocols import TableState
from tidewater.core.types import ObjectInfo
from tidewater.engine.context import EngineContext
from tidewater.iceberg.paths import PathGuard, nested_tables, normalize_location
from tidewater.iceberg.reachability import reachable

REASON_OUTSIDE = "outside the table location"
REASON_NOT_AUTHORIZED = "not in the plan or the run's candidate list"
REASON_REACHABLE = "reachable from the current table metadata"
REASON_TOO_YOUNG = "younger than the grace window"
REASON_OTHER_OBJECT = "the store answered for another object than the location names"
REASON_SHARED_LOCATION = "the table location overlaps the location of"


@dataclass(frozen=True, slots=True)
class Reach:
    """Every location reachable from one metadata file, normalized."""

    metadata_location: str
    paths: frozenset[str]


@dataclass(frozen=True, slots=True)
class Rejection:
    path: str
    reason: str


@dataclass(frozen=True, slots=True)
class Proof:
    """``survivors`` may be deleted. ``missing`` no longer exist. ``rejected`` failed a condition."""

    survivors: tuple[ObjectInfo, ...] = ()
    rejected: tuple[Rejection, ...] = ()
    missing: tuple[str, ...] = ()


def reach_of(ctx: EngineContext, state: TableState) -> Reach:
    return Reach(state.metadata_location, reachable(state, ctx.store).all_paths())


def current_reach(ctx: EngineContext, identifier: str, hint: Reach | None = None) -> tuple[TableState, Reach]:
    """Load the table now and return its reachable set.

    ``hint`` is reused only when the catalog still points at the very metadata file the hint
    was computed from; one metadata file has one reachable set.
    """
    state = ctx.catalog.load(identifier)
    if hint is not None and hint.metadata_location == state.metadata_location:
        return state, hint
    return state, reach_of(ctx, state)


def normalized_or_none(guard: PathGuard, path: str) -> str | None:
    """The normalized location when it lies inside the table, else None."""
    try:
        return guard.check(path)
    except PathSafetyError:
        return None


def is_authorized(normalized: str, authorized: frozenset[str]) -> bool:
    return normalized in authorized


def still_unreachable(normalized: str, reach: Reach) -> bool:
    return normalized not in reach.paths


def older_than_grace(created_ms: int, now_ms: int, grace_ms: int) -> bool:
    """True when the object was created more than ``grace_ms`` before ``now_ms``."""
    return created_ms < now_ms - grace_ms


def shared_location_problem(ctx: EngineContext, state: TableState) -> str | None:
    """Why nothing under this table location may be deleted, or None.

    The confinement root is the table's own location, which is metadata and therefore
    untrusted. When it equals, contains or lies inside the location of another table of the
    catalog, "inside the table location and unreachable from this table" says nothing about
    the other table's live files, so no path passes. Only tables of the same catalog are seen.
    """
    nested = nested_tables(state.metadata.location, ctx.catalog.table_locations(), own_identifier=state.identifier)
    if not nested:
        return None
    return f"{REASON_SHARED_LOCATION}: {', '.join(nested)}"


def same_object(guard: PathGuard, normalized: str | None, info: ObjectInfo) -> bool:
    """The object the store looked up is the one the proof reasoned about.

    Reachability compares location strings; the store applies its own mapping from strings
    to objects. The proof holds only when both agree, so the location the store reports for
    what it found must normalize to the location that was proven unreachable.
    """
    return normalized is not None and normalized_or_none(guard, info.path) == normalized


def _normalized_set(paths: Collection[str]) -> frozenset[str]:
    normalized: set[str] = set()
    for path in paths:
        try:
            normalized.add(normalize_location(path))
        except PathSafetyError:
            continue
    return frozenset(normalized)


def _rejection(
    normalized: str | None,
    authorized: frozenset[str],
    reach: Reach,
    info: ObjectInfo | None,
    age: tuple[int, int] | None,
) -> str | None:
    """The first condition the path fails, or None. ``age`` is (now_ms, grace_ms) for orphans."""
    if normalized is None:
        return REASON_OUTSIDE
    if not is_authorized(normalized, authorized):
        return REASON_NOT_AUTHORIZED
    if not still_unreachable(normalized, reach):
        return REASON_REACHABLE
    if age is not None and info is not None and not older_than_grace(info.created_ms, age[0], age[1]):
        return REASON_TOO_YOUNG
    return None


def prove(
    ctx: EngineContext,
    identifier: str,
    paths: Sequence[str],
    *,
    authorized: Collection[str],
    grace_ms: int | None = None,
    hint: Reach | None = None,
) -> Proof:
    """Decide for each path whether it may be deleted now.

    Every path is looked up with HEAD, so its size and creation time are those of the
    object as it is now, and an object that is already gone is reported as missing.
    ``grace_ms`` is given for orphan deletes only.
    """
    if not paths:
        return Proof()
    state, reach = current_reach(ctx, identifier, hint)
    guard = PathGuard(state.metadata.location)
    shared = shared_location_problem(ctx, state)
    if shared is not None:
        return Proof(rejected=tuple(Rejection(path, shared) for path in paths))
    allowed = _normalized_set(authorized)
    age = (ctx.clock.now_ms(), grace_ms) if grace_ms is not None else None
    survivors: list[ObjectInfo] = []
    rejected: list[Rejection] = []
    missing: list[str] = []
    for path in paths:
        normalized = normalized_or_none(guard, path)
        info: ObjectInfo | None = None
        if normalized is not None:
            try:
                info = ctx.store.head(path)
            except ObjectNotFoundError:
                missing.append(path)
                continue
        reason = _rejection(normalized, allowed, reach, info, age)
        if reason is None and info is not None and not same_object(guard, normalized, info):
            reason = REASON_OTHER_OBJECT
        if reason is not None:
            rejected.append(Rejection(path, reason))
        elif info is not None:
            survivors.append(info)
    return Proof(tuple(survivors), tuple(rejected), tuple(missing))
