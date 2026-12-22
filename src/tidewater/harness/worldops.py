"""Operations on refs, history and the surroundings of the table under test.

They are handlers of ``World`` kept in their own module: moving, dropping and ageing refs, a
rollback of main, files nobody references, a writer that removes data files and keeps their
deletes, neighbouring tables whose location overlaps the table's, and snapshots whose file
paths are spelled to mislead (docs/adr/0038).
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc
from pyiceberg.table.update import RemoveSnapshotRefUpdate, SetSnapshotRefUpdate

from tidewater.core.errors import PathSafetyError, TidewaterError
from tidewater.core.invariants import InvariantId
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import TableState
from tidewater.core.types import MAIN_BRANCH, FileContent, FileRef
from tidewater.harness.canonical import KEY
from tidewater.harness.history import comparable
from tidewater.harness.invariants import (
    MAX_REPORTED_PATHS,
    Violation,
    i3_live_files_present,
    reachable_objects,
)
from tidewater.harness.journal import Deletion
from tidewater.harness.manifests import Entry
from tidewater.harness.readers import FILE_COLUMN
from tidewater.harness.timeline import OUTCOME_COMMITTED, OUTCOME_CRASHED, OUTCOME_FAILED, Effect, Lane
from tidewater.harness.workloads import TABLE_PROPERTIES, build_rows, table_schema
from tidewater.iceberg.datafile import UNASSIGNED_SEQUENCE
from tidewater.iceberg.days import DAY_SPEC
from tidewater.store.location import parse_location

FACT_LOST_IN_THE_WINDOW = "refs:lost-in-the-window"
FACT_NOT_JUDGED = "runs:not-judged"
"""What a run without a violation may still hold: a ref loss that was excused, and a rule that
could not be applied because a version of the table could not be read."""

if TYPE_CHECKING:
    from tidewater.harness.world import World

RELATION_NESTED = "nested"
RELATION_CONTAINING = "containing"
RELATION_CLONE = "clone"
RELATION_NONE = "none"
"""Not a neighbour: the request to drop every neighbour from the catalog again."""
RELATIONS = (RELATION_NESTED, RELATION_CONTAINING, RELATION_CLONE)
ALIAS_SLASH = "trailing-slash"
ALIAS_DOTDOT = "dot-dot"
ALIAS_SCHEME = "scheme"
ALIAS_OUTSIDE = "outside"
ALIASES = (ALIAS_SLASH, ALIAS_DOTDOT, ALIAS_SCHEME, ALIAS_OUTSIDE)
STRAY_PREFIX = "stray-"
_STRAY_BYTES = b"not referenced by any table metadata\n"
_NEIGHBOUR_ROWS = 4


@dataclass(frozen=True, slots=True)
class TrackedRef:
    """A ref the harness set and expects to find again."""

    snapshot_id: int
    step: int
    max_age_ms: int | None = None
    paths: frozenset[str] = frozenset()
    """The manifest list, manifests and files of the snapshot when the ref was set."""


@dataclass(frozen=True, slots=True)
class Neighbour:
    """Another table in the same catalog whose location overlaps the table under test."""

    identifier: str
    relation: str
    location: str
    step: int


# --- refs ---------------------------------------------------------------------------------


def _back(state: TableState, back: int) -> int | None:
    """The snapshot ``back`` commits behind the head of main, as far as history goes."""
    snapshot = state.metadata.snapshot_by_name(MAIN_BRANCH)
    if snapshot is None:
        return None
    for _ in range(back):
        parent_id = snapshot.parent_snapshot_id
        parent = state.metadata.snapshot_by_id(parent_id) if parent_id is not None else None
        if parent is None:
            break
        snapshot = parent
    return snapshot.snapshot_id


def _paths_of(world: World, state: TableState, snapshot_id: int) -> frozenset[str]:
    snapshot = state.metadata.snapshot_by_id(snapshot_id)
    if snapshot is None:
        return frozenset()
    files = world.manifests.snapshot(snapshot)
    named = {entry.path for entry in files.live_entries} | {manifest.path for manifest in files.manifests}
    return frozenset(named | {files.manifest_list})


def set_ref(world: World, args: Mapping[str, Any], kind: str) -> Effect:
    """Create a tag or a branch ``back`` commits behind main, optionally with a maximum age."""
    effect = Effect(Lane.WRITER, kind, "harness")
    state = world.state()
    name = str(args["name"])
    target = _back(state, int(args.get("back", 0)))
    if target is None or name in state.metadata.refs:
        return effect.skip("no snapshot to point at, or the name is taken")
    max_age = args.get("max_age_ms")
    fields: dict[str, Any] = {"ref-name": name, "type": kind, "snapshot-id": target}
    if max_age is not None:
        fields["max-ref-age-ms"] = int(max_age)
    world.catalog.commit(world.table, (), (SetSnapshotRefUpdate.model_validate(fields),))
    age = int(max_age) if max_age is not None else None
    world.refs[name] = TrackedRef(target, world.step_index, age, _paths_of(world, state, target))
    effect.snapshot_id = target
    effect.reason = name if max_age is None else f"{name}, maximum age {int(max_age)} ms"
    return effect


def move_ref(world: World, args: Mapping[str, Any]) -> Effect:
    """Point an existing tag or branch (never main) at another snapshot of main's history."""
    effect = Effect(Lane.WRITER, "move-ref", "harness")
    state = world.state()
    name = str(args["name"])
    existing = state.metadata.refs.get(name)
    target = _back(state, int(args.get("back", 0)))
    if name == MAIN_BRANCH or existing is None or target is None or existing.snapshot_id == target:
        return effect.skip("no such ref, or it already points there")
    fields: dict[str, Any] = {"ref-name": name, "type": existing.snapshot_ref_type.value, "snapshot-id": target}
    if existing.max_ref_age_ms is not None:
        fields["max-ref-age-ms"] = existing.max_ref_age_ms
    world.catalog.commit(world.table, (), (SetSnapshotRefUpdate.model_validate(fields),))
    world.refs[name] = TrackedRef(target, world.step_index, existing.max_ref_age_ms, _paths_of(world, state, target))
    effect.snapshot_id = target
    effect.reason = f"{name} moved"
    return effect


def drop_ref(world: World, args: Mapping[str, Any]) -> Effect:
    effect = Effect(Lane.WRITER, "drop-ref", "harness")
    name = str(args["name"])
    if name == MAIN_BRANCH or name not in world.state().metadata.refs:
        return effect.skip("no such ref")
    world.catalog.commit(world.table, (), (RemoveSnapshotRefUpdate.model_validate({"ref-name": name}),))
    world.refs.pop(name, None)
    effect.reason = f"{name} dropped"
    return effect


def rollback(world: World, args: Mapping[str, Any]) -> Effect:
    """Move main back in its own history. The model's live rows become those of the target."""
    effect = Effect(Lane.WRITER, "rollback", "harness")
    state = world.state()
    head = state.metadata.snapshot_by_name(MAIN_BRANCH)
    target = _back(state, max(int(args.get("back", 1)), 1))
    if head is None or target is None or target == head.snapshot_id:
        return effect.skip("main has no earlier snapshot to return to")
    fields = {"ref-name": MAIN_BRANCH, "type": "branch", "snapshot-id": target}
    world.catalog.commit(world.table, (), (SetSnapshotRefUpdate.model_validate(fields),))
    world.model.rollback(target, world.step_index)
    effect.outcome = OUTCOME_COMMITTED
    effect.snapshot_id = target
    effect.reason = f"main rolled back from {head.snapshot_id}"
    return effect


def _outlived(world: World, tracked: TrackedRef) -> bool:
    """Whether the snapshot of the ref is past the ref's maximum age, so that an expiry may take it."""
    now = world.clock.now_ms()
    stamp = world.ref_times.get(tracked.snapshot_id, now)
    return tracked.max_age_ms is not None and now - stamp >= tracked.max_age_ms - world.config.max_skew_ms


def _lost(name: str, tracked: TrackedRef, step: int, what: str) -> Violation:
    summary = f"ref {name!r}, set at step {tracked.step} to snapshot {tracked.snapshot_id}, {what}"
    return Violation(InvariantId.I2.value, step, summary)


def _note(world: World, fact: str, text: str) -> None:
    world.facts[fact] = world.facts.get(fact, 0) + 1
    world.observations.append(f"step {world.step_index}: {text}")


def note_unjudged(world: World, what: str) -> None:
    """A rule was not applied to the run that ended; the run must not look clean."""
    _note(world, FACT_NOT_JUDGED, f"{what} were not judged: a version of the table since then cannot be read")


def judge_unseen_losses(
    world: World, names: Sequence[str], deleted: Sequence[Deletion], outcome: str
) -> list[Violation]:
    """Refs an expiry removed that were created after its last load, under names its commit
    could not carry. The loss is not held against a run that says it went wrong, or that died
    before it could say anything, when it ``deleted`` no file of the ref's snapshot itself."""
    gone = comparable(deletion.path for deletion in deleted)
    excused = outcome in (OutcomeKind.SAFETY_ABORT.value, OUTCOME_FAILED, OUTCOME_CRASHED)
    found: list[Violation] = []
    for name in names:
        tracked = world.refs.pop(name)
        if _outlived(world, tracked):
            continue
        if not excused or gone & comparable(tracked.paths):
            found.append(_lost(name, tracked, world.step_index, "is gone"))
            continue
        _note(
            world,
            FACT_LOST_IN_THE_WINDOW,
            f"ref {name!r}, created by another client between the maintainer's load and its "
            f"commit, was removed with snapshot {tracked.snapshot_id}; the run ended {outcome} and "
            "deleted no file of the snapshot",
        )
    return found


def check_refs(world: World, state: TableState, step: int) -> list[Violation]:
    """Every ref the harness set is still there and points where it was set, unless it outlived
    its maximum age. A ref an expiry in flight removed unseen is judged when that run ends."""
    found: list[Violation] = []
    for known in state.metadata.snapshots:
        world.ref_times.setdefault(known.snapshot_id, known.timestamp_ms)
    for name, tracked in list(world.refs.items()):
        current = state.metadata.refs.get(name)
        snapshot = state.metadata.snapshot_by_id(tracked.snapshot_id)
        if current is not None and current.snapshot_id == tracked.snapshot_id and snapshot is not None:
            continue
        if current is None and world.window_open(name, tracked):
            continue
        del world.refs[name]
        if current is None and _outlived(world, tracked):
            continue
        what = "is gone" if current is None else f"points at {current.snapshot_id}"
        if current is not None and snapshot is None:
            what = "points at a snapshot that was removed"
        found.append(_lost(name, tracked, step, what))
    return found


def young_expired(world: World, removed_at: Mapping[int, int], options: Mapping[str, Any]) -> list[Violation]:
    """An expiry asked to remove snapshots older than an age removed none of main's history
    that is younger.

    The age of a snapshot is taken at the step after which it was seen gone. An engine reads
    the clock when it plans, which in a stepped run is later than its start, so the removal
    is the latest moment at which it can have judged the age; a snapshot too young then was
    too young whenever the engine looked."""
    age = options.get("older_than_age_ms")
    if age is None or not removed_at:
        return []
    limit = int(age) - world.config.max_skew_ms
    history = world.checker.ancestors(world.model.anchor)
    young = sorted(
        snapshot_id
        for snapshot_id, gone_ms in removed_at.items()
        if snapshot_id in history and snapshot_id in world.ref_times and gone_ms - world.ref_times[snapshot_id] < limit
    )
    if not young:
        return []
    summary = (
        f"expiry with an age of {int(age)} ms removed {len(young)} snapshot(s) of main's history "
        f"that were younger: {young[:MAX_REPORTED_PATHS]}"
    )
    return [Violation(InvariantId.I2.value, world.step_index, summary)]


# --- files nobody references, and deletes nobody needs --------------------------------------


def plant(world: World, args: Mapping[str, Any]) -> Effect:
    """Write a file under the table's data directory that no metadata references."""
    effect = Effect(Lane.STORAGE, "plant", "harness")
    location = world.state().metadata.location.rstrip("/")
    path = f"{location}/data/{STRAY_PREFIX}{args['name']}.parquet"
    if path in world.planted:
        return effect.skip("already planted")
    world.store.put(path, _STRAY_BYTES)
    world.planted[path] = world.clock.now_ms()
    effect.reason = f"planted {posixpath.basename(path)}"
    return effect


def drop_files(world: World, args: Mapping[str, Any]) -> Effect:
    """A writer removes every data file of one partition and keeps the delete files that
    pointed into them, which leaves those deletes with nothing to apply to."""
    writer = world.writers[0]
    effect = Effect(Lane.WRITER, "delete", writer.name)
    state = world.state()
    snapshot = state.metadata.snapshot_by_name(MAIN_BRANCH)
    if snapshot is None:
        return effect.skip("the table is empty")
    files = world.manifests.snapshot(snapshot)
    with_deletes = sorted({entry.partition_path for entry in files.delete_files})
    candidates = with_deletes or sorted({entry.partition_path for entry in files.data_files})
    if not candidates:
        return effect.skip("no data file to remove")
    partition = candidates[int(args.get("partition", 0)) % len(candidates)]
    paths = sorted(entry.path for entry in files.data_files if entry.partition_path == partition)
    located = world.reference_scan.live_rows(files).select([KEY, FILE_COLUMN])
    inside = pc.is_in(located.column(FILE_COLUMN), value_set=pa.array(paths, pa.string()))
    keys = sorted(located.filter(inside).column(KEY).to_pylist())
    result = writer.drop_files(world.table, paths)
    snapshot_id = world.committed(writer, result, effect)
    if snapshot_id is not None:
        world.model.apply_delete(keys, snapshot_id, world.step_index)
        effect.partition = partition
        effect.reason = f"removed {len(paths)} data file(s) and kept the delete files of {partition or 'the table'}"
    return effect


# --- neighbouring tables ----------------------------------------------------------------------


def neighbour(world: World, args: Mapping[str, Any]) -> Effect:
    """Create another table whose location lies inside the table's, contains it, or is the same."""
    relation = str(args.get("relation", RELATION_NESTED))
    effect = Effect(Lane.WRITER, "neighbour", "harness")
    if relation == RELATION_NONE:
        return _drop_neighbours(world, effect)
    if relation in {existing.relation for existing in world.neighbours}:
        return effect.skip("a neighbour of this kind exists")
    state = world.state()
    base = state.metadata.location.rstrip("/")
    identifier = f"db.neighbour_{relation.replace('-', '_')}"
    if relation == RELATION_CLONE:
        world.raw_catalog.register_table(identifier, state.metadata_location)
        location = base
    else:
        location = f"{base}/data/{relation}" if relation == RELATION_NESTED else posixpath.dirname(base)
        world.raw_catalog.create_table(
            identifier,
            table_schema(),
            location=location,
            partition_spec=DAY_SPEC,
            properties=dict(TABLE_PROPERTIES),
        )
        keys = list(range(1, _NEIGHBOUR_ROWS + 1))
        world.writers[0].append_files(identifier, build_rows(keys, [0] * _NEIGHBOUR_ROWS, [0] * _NEIGHBOUR_ROWS), 1)
    world.neighbours.append(Neighbour(identifier, relation, location, world.step_index))
    effect.reason = f"{identifier} at {relation} location"
    return effect


def _drop_neighbours(world: World, effect: Effect) -> Effect:
    """Take every neighbour out of the catalog. Its files stay where they are."""
    if not world.neighbours:
        return effect.skip("no neighbour exists")
    for item in world.neighbours:
        world.raw_catalog.drop_table(item.identifier)
    effect.reason = f"dropped from the catalog: {', '.join(item.identifier for item in world.neighbours)}"
    world.neighbours.clear()
    effect.force_check = True
    return effect


def check_neighbours(world: World, step: int) -> list[Violation]:
    """I3 for the neighbours: every file their metadata names is still in storage."""
    found: list[Violation] = []
    for item in world.neighbours:
        try:
            state = world.catalog.load(item.identifier)
            files, unreadable = world.checker.files(state, step)
            # A clone shares the snapshots of the table, the crafted one included.
            objects = reachable_objects(state, world.checker.real(files))
            missing = [*unreadable, *i3_live_files_present(step, objects, world.store)]
        except (TidewaterError, OSError, ValueError) as err:
            missing = [Violation(InvariantId.I3.value, step, f"cannot be loaded: {type(err).__name__}: {err}")]
        for violation in missing:
            summary = (
                f"neighbouring table {item.identifier} ({item.relation} location, created at step {item.step}): "
                f"{violation.summary}"
            )
            found.append(Violation(InvariantId.I3.value, step, summary, paths=violation.paths))
    return found


# --- misleading paths ---------------------------------------------------------------------------


def _respelled_scheme(path: str) -> str:
    if path.startswith("file:///"):
        return "file:/" + path[len("file:///") :]
    if path.startswith("file:/"):
        return "file:///" + path[len("file:/") :].lstrip("/")
    return "file://" + path


def _alias_of(variant: str, path: str) -> str:
    directory, name = posixpath.split(path)
    if variant == ALIAS_SLASH:
        return path + "/"
    if variant == ALIAS_DOTDOT:
        return f"{directory}/../{posixpath.basename(directory)}/{name}"
    return _respelled_scheme(path)


def _ref_like(entry: Entry, path: str) -> FileRef:
    return FileRef(
        path=path,
        content=FileContent.DATA,
        spec_id=entry.spec_id,
        partition=tuple(value for _name, value in entry.partition),
        partition_path=entry.partition_path,
        record_count=entry.record_count,
        size_bytes=entry.size_bytes,
        data_sequence_number=UNASSIGNED_SEQUENCE,
    )


def hostile(world: World, args: Mapping[str, Any]) -> Effect:
    """Leave a snapshot in the metadata that no ref holds and that names a live data file under
    another spelling, or a file outside the table location. An expiry that removes the snapshot
    must not delete what that name resolves to."""
    variant = str(args.get("variant", ALIAS_SLASH))
    writer = world.writers[0]
    effect = Effect(Lane.WRITER, "hostile", writer.name)
    state = world.state()
    head = state.metadata.snapshot_by_name(MAIN_BRANCH)
    branch = f"hostile-{variant}"
    live = sorted(world.manifests.snapshot(head).data_files, key=lambda entry: entry.path) if head is not None else []
    if not live or variant in world.hostile_variants:
        return effect.skip("no live data file to alias, or this variant was used")
    target = live[int(args.get("file", 0)) % len(live)]
    if variant == ALIAS_OUTSIDE:
        spelled = f"{posixpath.dirname(state.metadata.location.rstrip('/'))}/outside-{world.step_index}.parquet"
        world.store.put(spelled, world.store.get(target.path))
        world.foreign_files.add(spelled)
    else:
        spelled = _alias_of(variant, target.path)
    result = writer.commit_reference(world.table, _ref_like(target, spelled), branch)
    snapshot_id = world.committed(writer, result, effect)
    if snapshot_id is None:
        return effect
    world.checker.ignore(snapshot_id)
    effect.snapshot_id = None
    world.catalog.commit(world.table, (), (RemoveSnapshotRefUpdate.model_validate({"ref-name": branch}),))
    world.hostile_variants.add(variant)
    effect.outcome = OUTCOME_COMMITTED
    effect.reason = f"unreferenced snapshot {snapshot_id} names {spelled}"
    return effect


def canonical(path: str) -> str:
    """One name per object, for judging what a delete hit.

    The location is parsed by the store layer's parser, so the scheme spellings it folds
    (``s3a``, ``file:/``) are folded here too. On top of that ``.`` and ``..`` segments,
    repeated slashes and a trailing slash are resolved: a judge must see through them, and
    the production normalizer must refuse them instead (docs/adr/0031)."""
    try:
        location = parse_location(path)
    except PathSafetyError:
        return posixpath.normpath(path)
    resolved = "/" + posixpath.normpath(location.path).lstrip("/") if location.path else ""
    return resolved if location.is_local else f"{location.scheme}://{location.authority}{resolved}"


def outside_deletes(step: int, deletions: list[Deletion], location: str, foreign: frozenset[str]) -> list[Violation]:
    """No maintenance run deletes an existing object outside the table location."""
    root = canonical(location).rstrip("/") + "/"
    foreign_names = {canonical(path) for path in foreign}
    hit = [
        d.path
        for d in deletions
        if d.created_ms is not None and (not canonical(d.path).startswith(root) or canonical(d.path) in foreign_names)
    ]
    if not hit:
        return []
    summary = f"{len(hit)} existing file(s) outside the table location were deleted"
    return [Violation(InvariantId.I4.value, step, summary, paths=tuple(hit[:MAX_REPORTED_PATHS]))]
