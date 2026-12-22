from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest

from tests.engine.support import Env, FailNth, finish, step_through
from tests.support.tables import DAY1, SCHEMA, rows_on
from tidewater.core.errors import TransientStoreError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import ObjectStore, StoreOp, TableState, drive
from tidewater.core.types import ObjectInfo, OpKind, Phase, SnapshotChange
from tidewater.core.units import DAY_MS
from tidewater.engine.orphans import (
    OrphanOperation,
    empty_categories,
    list_storage,
    listing_problem,
    metadata_for_reachability,
    over_fraction,
    scan,
)
from tidewater.engine.run import PhasedRun
from tidewater.harness.faults import SimulatedCrash
from tidewater.iceberg.reachability import ReachableSet, reachable
from tidewater.store.decorators import FaultyStore

GRACE_MS = 3 * DAY_MS


def table_with_orphans(env: Env, orphans: int = 2, appends: int = 3) -> tuple[str, list[str]]:
    identifier = env.create_table(partitioned=False)
    for number in range(appends):
        env.append(identifier, rows_on(DAY1, [number]))
    paths = [f"{env.location(identifier)}/data/orphan-{number}.parquet" for number in range(orphans)]
    for path in paths:
        env.store.put(path, b"left behind by a failed writer")
    return identifier, paths


def clean(env: Env, identifier: str, **options: Any) -> tuple[list[Phase], Outcome]:
    settings: dict[str, Any] = {"allow_delete": True, "max_delete_fraction": 1.0, **options}
    return finish(env.start(identifier, OpKind.ORPHANS, **settings))


def test_nothing_inside_the_grace_window_is_deleted(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS - 1000)
    env.meter.reset()
    outcome = env.run(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)

    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert set(orphans) <= env.stored(identifier)


def test_exactly_the_orphans_are_deleted_after_the_grace_window(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS + 1000)
    before = env.stored(identifier)
    young = f"{env.location(identifier)}/data/young-orphan.parquet"
    env.store.put(young, b"an in-flight writer's file")

    run = env.start(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    phases, outcome = finish(run)

    assert phases == [Phase.READ, Phase.PLAN, Phase.CLEANUP]
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.planned_actions == 1
    assert sorted(outcome.files_deleted) == sorted(orphans)
    assert outcome.bytes_deleted == 2 * len(b"left behind by a failed writer")
    assert env.stored(identifier) == (before - set(orphans)) | {young}
    env.check_readers(identifier, [0, 1, 2])
    lines = env.audit.lines(identifier)
    assert len(lines) == 2
    assert all('"action":"delete-object"' in line and '"why":"orphan"' in line for line in lines)

    assert env.run(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0).kind is (
        OutcomeKind.NOTHING_TO_DO
    )


def test_a_grace_window_under_the_minimum_is_refused(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    with pytest.raises(UsageError, match="below the minimum"):
        env.start(identifier, OpKind.ORPHANS, grace_ms=1000)
    env.clock.advance(5000)
    outcome = env.run(
        identifier, OpKind.ORPHANS, grace_ms=1000, unsafe_short_grace=True, allow_delete=True, max_delete_fraction=1.0
    )
    assert sorted(outcome.files_deleted) == sorted(orphans)


def test_without_allow_delete_nothing_is_deleted_and_the_outcome_says_what_would_be(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS + 1000)
    env.meter.reset()
    outcome = env.run(identifier, OpKind.ORPHANS, max_delete_fraction=1.0)

    assert outcome.kind is OutcomeKind.REFUSED
    assert "allow_delete is off: 2 orphan file(s)" in outcome.reason
    assert sorted(outcome.groups[0].files_removed) == sorted(orphans)
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert set(orphans) <= env.stored(identifier)


def test_a_commit_between_the_listing_and_the_metadata_load_is_safe(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    slow_writer_file = env.data_file(identifier, rows_on(DAY1, [40, 41]))
    env.clock.advance(GRACE_MS + 1000)
    run = env.start(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    step_through(run, Phase.READ)
    env.commit(identifier, SnapshotChange(operation="append", add=(slow_writer_file,)))
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert sorted(outcome.files_deleted) == sorted(orphans)
    assert slow_writer_file.path in env.stored(identifier)
    env.check_readers(identifier, [0, 1, 2, 40, 41])


def test_a_safety_abort_lists_the_files_the_proof_refused(env: Env) -> None:
    """The commit lands after the reachability check: the proof refuses, and the outcome says which files."""
    identifier, orphans = table_with_orphans(env)
    slow_writer_file = env.data_file(identifier, rows_on(DAY1, [40, 41]))
    env.clock.advance(GRACE_MS + 1000)
    run = env.start(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    step_through(run, Phase.PLAN)
    env.commit(identifier, SnapshotChange(operation="append", add=(slow_writer_file,)))
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert outcome.groups[0].files_removed == (slow_writer_file.path,)
    assert outcome.files_deleted == ()
    assert set(orphans) <= env.stored(identifier)


@pytest.mark.parametrize("allow_delete", [True, False])
def test_an_abort_lists_every_refused_file_and_no_other(env: Env, allow_delete: bool) -> None:
    """Two files are refused for two reasons, two are not: the outcome names the refused ones."""
    identifier, orphans = table_with_orphans(env, orphans=3)
    committed_late = env.data_file(identifier, rows_on(DAY1, [40, 41]))
    env.clock.advance(GRACE_MS + 1000)
    run = env.start(identifier, OpKind.ORPHANS, allow_delete=allow_delete, max_delete_fraction=1.0)
    step_through(run, Phase.PLAN)
    env.commit(identifier, SnapshotChange(operation="append", add=(committed_late,)))
    env.store.put(orphans[0], b"written again, so young again")
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert "rejected 2 path(s)" in outcome.reason
    assert set(outcome.groups[0].files_removed) == {committed_late.path, orphans[0]}
    assert outcome.files_deleted == ()
    assert set(orphans) <= env.stored(identifier)


def test_reachability_uses_metadata_loaded_after_the_listing(env: Env) -> None:
    identifier, _orphans = table_with_orphans(env)
    ctx = env.ctx()
    listing = list_storage(ctx, identifier)
    env.append(identifier, rows_on(DAY1, [9]))
    fresh = metadata_for_reachability(ctx, identifier, listing.before)
    assert fresh.metadata_location != listing.before.metadata_location
    assert fresh.metadata.current_snapshot_id == env.head(identifier)


def test_a_file_committed_before_cleanup_stops_every_delete(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    late_file = env.data_file(identifier, rows_on(DAY1, [40]))
    env.clock.advance(GRACE_MS + 1000)
    run = env.start(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    step_through(run, Phase.PLAN)
    env.commit(identifier, SnapshotChange(operation="append", add=(late_file,)))
    env.meter.reset()
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert "reachable from the current table metadata" in outcome.reason
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert set(orphans) <= env.stored(identifier)
    env.check_readers(identifier, [0, 1, 2, 40])


def test_orphans_that_vanished_before_cleanup_are_nothing_to_do(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS + 1000)
    run = env.start(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    step_through(run, Phase.PLAN)
    for path in orphans:
        env.store.delete(path)
    _phases, outcome = finish(run)
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert "already gone" in outcome.reason


def test_files_of_a_crashed_rewrite_are_reclaimed_after_the_grace_window(env: Env) -> None:
    identifier = env.create_table(partitioned=False)
    for number in range(4):
        env.append(identifier, rows_on(DAY1, [number]))

    crashing = FaultyStore(env.store, FailNth(StoreOp.PUT, "/metadata/", SimulatedCrash("killed")))
    with pytest.raises(SimulatedCrash):
        env.run(identifier, OpKind.COMPACT, env.ctx(store=crashing))
    leftovers = env.stored(identifier) - reachable(env.state(identifier), env.store).all_paths()
    assert len(leftovers) == 1

    env.clock.advance(GRACE_MS + 1000)
    outcome = env.run(identifier, OpKind.ORPHANS, allow_delete=True, max_delete_fraction=1.0)
    assert set(outcome.files_deleted) == leftovers
    assert env.stored(identifier) <= reachable(env.state(identifier), env.store).all_paths()
    env.check_readers(identifier, [0, 1, 2, 3])


# --- safety aborts -----------------------------------------------------------------------


def assert_aborted(env: Env, identifier: str, outcome: Outcome, orphans: list[str], reason: str) -> None:
    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert reason in outcome.reason
    assert outcome.files_deleted == ()
    assert outcome.exit_code == 5
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert set(orphans) <= env.stored(identifier)


def test_abort_when_the_listing_fails(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS + 1000)

    class FailList:
        def before(self, op: StoreOp, path: str) -> None:
            if op is StoreOp.LIST:
                raise TransientStoreError("listing page 2 timed out")

    env.meter.reset()
    ctx = env.ctx(store=FaultyStore(env.store, FailList()))
    phases, outcome = finish(env.start(identifier, OpKind.ORPHANS, ctx, allow_delete=True, max_delete_fraction=1.0))
    assert phases == [Phase.READ]
    assert_aborted(env, identifier, outcome, orphans, "so it is incomplete")


@dataclass
class TruncatedListing:
    """A store whose listing silently stops early or returns nothing."""

    inner: ObjectStore
    keep: int

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        for count, info in enumerate(self.inner.list(prefix)):
            if count >= self.keep:
                return
            yield info

    def __getattr__(self, name: str) -> object:
        return getattr(self.inner, name)


@pytest.mark.parametrize(("keep", "reason"), [(0, "the listing is empty"), (3, "the listing is incomplete")])
def test_abort_when_the_listing_is_incomplete(env: Env, keep: int, reason: str) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS + 1000)
    env.meter.reset()
    store: ObjectStore = TruncatedListing(env.store, keep)  # type: ignore[assignment]  # test double forwards the rest
    ctx = env.ctx(store=store)
    phases, outcome = finish(env.start(identifier, OpKind.ORPHANS, ctx, allow_delete=True, max_delete_fraction=1.0))
    assert phases == [Phase.READ, Phase.PLAN]
    assert_aborted(env, identifier, outcome, orphans, reason)


def test_abort_when_a_reference_category_is_unexpectedly_empty(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.clock.advance(GRACE_MS + 1000)

    def no_manifests(state: TableState, store: ObjectStore) -> ReachableSet:
        full = reachable(state, store)
        return ReachableSet(metadata_files=full.metadata_files, manifest_lists=full.manifest_lists)

    ctx = env.ctx(allow_delete=True, max_delete_fraction=1.0)
    env.meter.reset()
    operation = OrphanOperation(ctx, identifier, "run-1", reachable_fn=no_manifests)
    outcome = drive(PhasedRun(operation, env.meter))
    assert_aborted(env, identifier, outcome, orphans, "the reachable set has no manifests and no data files")
    env.check_readers(identifier, [0, 1, 2])


def test_empty_category_rule(env: Env) -> None:
    identifier, _orphans = table_with_orphans(env)
    state = env.state(identifier)
    full = reachable(state, env.store)
    assert empty_categories(state, full) == []
    assert empty_categories(state, ReachableSet()) == ["metadata files", "manifest lists", "manifests", "data files"]
    empty_table = env.state(env.create_table("empty"))
    assert empty_categories(empty_table, reachable(empty_table, env.store)) == []


def test_abort_when_another_table_nests_inside_the_location(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.raw_catalog.create_table("db.inner", SCHEMA, location=f"{env.location(identifier)}/data/inner")
    env.clock.advance(GRACE_MS + 1000)
    env.meter.reset()
    _phases, outcome = clean(env, identifier)
    assert_aborted(env, identifier, outcome, orphans, "overlaps the location of: db.inner")


def test_the_overlap_check_is_left_to_the_proof_when_there_are_candidates(env: Env) -> None:
    """The pass over the catalog is made once per run (docs/adr/0103). With candidates the
    deletion proof makes it, and its refusal is the same safety abort, one phase later."""
    identifier, orphans = table_with_orphans(env)
    env.raw_catalog.create_table("db.inner", SCHEMA, location=f"{env.location(identifier)}/data/inner")
    env.clock.advance(GRACE_MS + 1000)
    env.meter.reset()
    phases, outcome = clean(env, identifier)
    assert phases == [Phase.READ, Phase.PLAN, Phase.CLEANUP]
    assert_aborted(env, identifier, outcome, orphans, "overlaps the location of: db.inner")
    assert outcome.planned_actions == 0
    assert env.meter.counts.get(StoreOp.HEAD, 0) == 0


def test_the_overlap_check_stays_in_the_scan_when_nothing_would_be_deleted(env: Env) -> None:
    identifier, orphans = table_with_orphans(env)
    env.raw_catalog.create_table("db.inner", SCHEMA, location=f"{env.location(identifier)}/data/inner")
    env.clock.advance(GRACE_MS - 1000)
    env.meter.reset()
    phases, outcome = clean(env, identifier)
    assert phases == [Phase.READ, Phase.PLAN]
    assert_aborted(env, identifier, outcome, orphans, "overlaps the location of: db.inner")


def test_a_dry_scan_makes_the_overlap_check_itself(env: Env) -> None:
    """``plan`` and ``inspect`` hand their candidates to no proof, so their scan checks."""
    identifier, _orphans = table_with_orphans(env)
    env.raw_catalog.create_table("db.inner", SCHEMA, location=f"{env.location(identifier)}/data/inner")
    env.clock.advance(GRACE_MS + 1000)
    ctx = env.ctx()
    found = scan(ctx, identifier, list_storage(ctx, identifier))
    assert found.candidates
    assert found.abort_reason is not None
    assert "overlaps the location of: db.inner" in found.abort_reason
    left_to_the_proof = scan(ctx, identifier, list_storage(ctx, identifier), proof_follows=True)
    assert left_to_the_proof.abort_reason is None


def test_abort_when_too_large_a_fraction_would_be_deleted(env: Env) -> None:
    identifier, orphans = table_with_orphans(env, orphans=6, appends=1)
    env.clock.advance(GRACE_MS + 1000)
    env.meter.reset()
    outcome = env.run(identifier, OpKind.ORPHANS, allow_delete=True)
    assert_aborted(env, identifier, outcome, orphans, "more than the limit of 20%")


def test_fraction_and_listing_rules(env: Env) -> None:
    assert not over_fraction(2, 10, 0.2)
    assert over_fraction(3, 10, 0.2)
    assert not over_fraction(0, 0, 0.2)
    identifier, _orphans = table_with_orphans(env)
    assert listing_problem(list_storage(env.ctx(), identifier)) is None
