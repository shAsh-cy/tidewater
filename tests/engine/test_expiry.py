from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from pyiceberg.table.refs import SnapshotRef
from pyiceberg.table.statistics import PartitionStatisticsFile
from pyiceberg.table.update import (
    AssertRefSnapshotId,
    RemoveSnapshotsUpdate,
    SetPartitionStatisticsUpdate,
    SetPropertiesUpdate,
)

from tests.engine.support import Env, finish, step_through
from tests.support.catalogs import ScriptedCatalog
from tests.support.tables import DAY1, SCHEMA, rows_on
from tidewater.core.errors import TransientStoreError, UsageError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import StoreOp, TableState
from tidewater.core.types import FileRef, OpKind, Phase, SnapshotChange
from tidewater.core.units import HOUR_MS, MINUTE_MS
from tidewater.engine.config import EngineConfig
from tidewater.engine.expiry import (
    Policy,
    Selection,
    branch_retained,
    commit_surprise,
    newly_unreachable,
    older_than,
    policy_for,
    ref_expired,
    ref_requirements,
    removal_updates,
    select,
)
from tidewater.engine.planner import plan
from tidewater.iceberg.reachability import reachable
from tidewater.store.decorators import FaultyStore


def history(env: Env, appends: int = 4) -> tuple[str, list[int]]:
    """An unpartitioned table with one append per hour; the newest snapshot is one hour old."""
    identifier = env.create_table(partitioned=False)
    ids: list[int] = []
    for number in range(appends):
        env.append(identifier, rows_on(DAY1, [number]))
        ids.append(env.head(identifier))
        env.clock.advance(HOUR_MS)
    return identifier, ids


def selected(env: Env, identifier: str, **options: int) -> Selection:
    return select(env.state(identifier).metadata, env.clock.now_ms(), EngineConfig.from_options(options))


# --- selection ---------------------------------------------------------------------------


def test_snapshots_older_than_the_age_expire(env: Env) -> None:
    identifier, ids = history(env)
    assert selected(env, identifier, older_than_ms=150 * MINUTE_MS).expired == (ids[0], ids[1])
    assert selected(env, identifier, older_than_ms=10 * HOUR_MS).empty


def test_the_cutoff_is_an_age_or_a_timestamp_and_each_key_means_one_thing(env: Env) -> None:
    """Quality review H1: one key carried an age for this engine and a timestamp for the others."""
    identifier, ids = history(env)
    now = env.clock.now_ms()
    assert selected(env, identifier, older_than_age_ms=150 * MINUTE_MS).expired == (ids[0], ids[1])
    assert selected(env, identifier, older_than_timestamp_ms=now - 150 * MINUTE_MS).expired == (ids[0], ids[1])
    assert selected(env, identifier, older_than_timestamp_ms=now).expired == tuple(ids[:3])
    assert selected(env, identifier, older_than_timestamp_ms=0).empty
    # A timestamp sent under the age key means a very large age: nothing is that old.
    assert selected(env, identifier, older_than_age_ms=now).empty
    for options in (
        {"older_than_age_ms": 0, "older_than_timestamp_ms": now},
        {"older_than_ms": 0, "older_than_age_ms": 0},
        {"older_than_timestamp_ms": -1},
        {"older_than_age_ms": -1},
    ):
        with pytest.raises(UsageError, match=r"more than once|must not be negative"):
            EngineConfig.from_options(options)


def test_expiry_by_timestamp_removes_snapshots_through_the_engine(env: Env) -> None:
    identifier, ids = history(env)
    outcome = env.run(
        identifier, OpKind.EXPIRE, older_than_timestamp_ms=env.clock.now_ms(), retain_last=1, allow_delete=True
    )
    assert outcome.kind is OutcomeKind.COMMITTED, outcome.reason
    assert [snapshot.snapshot_id for snapshot in env.state(identifier).metadata.snapshots] == [ids[3]]


def test_retain_last_keeps_the_newest_by_ancestry(env: Env) -> None:
    identifier, ids = history(env)
    assert selected(env, identifier, older_than_ms=0).expired == tuple(ids[:3])
    assert selected(env, identifier, older_than_ms=0, retain_last=2).expired == tuple(ids[:2])
    assert selected(env, identifier, older_than_ms=0, retain_last=9).empty


def test_default_age_is_five_days(env: Env) -> None:
    identifier, ids = history(env)
    assert selected(env, identifier).empty
    env.clock.advance(5 * 24 * HOUR_MS)
    assert selected(env, identifier).expired == tuple(ids[:3])


def test_a_tagged_snapshot_is_kept(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[0], "release")
    selection = selected(env, identifier, older_than_ms=0)
    assert selection.expired == (ids[1], ids[2])
    assert selection.removed_refs == ()


def test_every_branch_keeps_its_own_newest_snapshots(env: Env) -> None:
    identifier, ids = history(env)
    env.branch(identifier, ids[1], "audit")
    extra = env.data_file(identifier, rows_on(DAY1, [50]))
    env.commit(identifier, SnapshotChange(operation="append", add=(extra,), branch="audit"))
    audit_head = env.state(identifier).metadata.refs["audit"].snapshot_id
    assert selected(env, identifier, older_than_ms=0).expired == (ids[0], ids[1], ids[2])
    assert selected(env, identifier, older_than_ms=0, retain_last=2).expired == (ids[0],)
    assert audit_head not in selected(env, identifier, older_than_ms=0).expired


def test_branch_retention_settings_win_over_the_table_wide_ones(env: Env) -> None:
    identifier, ids = history(env)
    env.branch(identifier, ids[2], "keep-two", min_snapshots_to_keep=2)
    assert selected(env, identifier, older_than_ms=0).expired == (ids[0],)
    env.branch(identifier, ids[0], "young-only", max_snapshot_age_ms=10 * HOUR_MS)
    assert selected(env, identifier, older_than_ms=0).empty


def test_table_properties_are_honored(env: Env) -> None:
    identifier, ids = history(env)
    env.set_properties(identifier, {"history.expire.min-snapshots-to-keep": "3"})
    assert selected(env, identifier, older_than_ms=0).expired == (ids[0],)
    env.set_properties(
        identifier,
        {"history.expire.min-snapshots-to-keep": "1", "history.expire.max-snapshot-age-ms": str(150 * MINUTE_MS)},
    )
    assert selected(env, identifier).expired == (ids[0], ids[1])
    assert selected(env, identifier, older_than_ms=0).expired == tuple(ids[:3])


def test_refs_past_their_maximum_age_are_removed_except_main(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[0], "old")
    env.tag(identifier, ids[2], "recent")
    env.set_properties(identifier, {"history.expire.max-ref-age-ms": str(3 * HOUR_MS)})
    selection = selected(env, identifier, older_than_ms=0)
    assert selection.removed_refs == ("old",)
    assert selection.expired == (ids[0], ids[1])

    env.set_properties(identifier, {"history.expire.max-ref-age-ms": "1"})
    selection = selected(env, identifier, older_than_ms=0)
    assert selection.removed_refs == ("old", "recent")
    assert "main" in env.state(identifier).metadata.refs
    assert selection.expired == tuple(ids[:3])


def test_a_ref_can_carry_its_own_maximum_age(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[0], "short", max_ref_age_ms=HOUR_MS)
    env.tag(identifier, ids[1], "long", max_ref_age_ms=100 * HOUR_MS)
    selection = selected(env, identifier, older_than_ms=0)
    assert selection.removed_refs == ("short",)
    assert selection.expired == (ids[0], ids[2])


def test_snapshots_on_no_ref_expire_by_age_only(env: Env) -> None:
    identifier, ids = history(env)
    env.branch(identifier, ids[3], "scratch")
    extra = env.data_file(identifier, rows_on(DAY1, [50]))
    env.commit(identifier, SnapshotChange(operation="append", add=(extra,), branch="scratch"))
    loose = env.state(identifier).metadata.refs["scratch"].snapshot_id
    env.raw_catalog.load_table(identifier).manage_snapshots().remove_branch("scratch").commit()
    env.clock.advance(10 * MINUTE_MS)
    assert loose not in selected(env, identifier, older_than_ms=30 * MINUTE_MS, retain_last=9).expired
    assert selected(env, identifier, older_than_ms=5 * MINUTE_MS, retain_last=9).expired == (loose,)


def test_a_property_that_is_not_a_number_is_a_usage_error(env: Env) -> None:
    identifier, _ids = history(env, appends=1)
    env.set_properties(identifier, {"history.expire.max-snapshot-age-ms": "soon"})
    with pytest.raises(UsageError, match="not an integer"):
        selected(env, identifier)


def test_selection_rules_one_by_one(env: Env) -> None:
    assert older_than(99, now_ms=200, age_ms=100)
    assert not older_than(100, now_ms=200, age_ms=100)
    identifier, _ids = history(env)
    snapshots = list(reversed(env.state(identifier).metadata.snapshots))
    now = env.clock.now_ms()
    assert branch_retained(snapshots, 1, now, 0) == {snapshots[0].snapshot_id}
    assert len(branch_retained(snapshots, 3, now, 0)) == 3
    assert len(branch_retained(snapshots, 1, now, 150 * MINUTE_MS)) == 2
    policy = Policy(max_snapshot_age_ms=0, min_snapshots_to_keep=1, max_ref_age_ms=HOUR_MS)
    tag = SnapshotRef.model_validate({"snapshot-id": snapshots[-1].snapshot_id, "type": "tag"})
    assert ref_expired("t", tag, snapshots[-1], now, policy)
    assert not ref_expired("main", tag, snapshots[-1], now, policy)
    assert ref_expired("t", tag, None, now, policy)
    assert not ref_expired("t", tag, snapshots[-1], now, Policy(0, 1, None))
    assert policy_for(env.state(identifier).metadata, EngineConfig(), now).max_snapshot_age_ms == 5 * 24 * HOUR_MS


def test_newly_unreachable_keeps_what_a_retained_snapshot_still_references() -> None:
    expired = frozenset({"a", "shared-manifest", "b-in-shared-manifest"})
    retained = frozenset({"shared-manifest", "b-in-shared-manifest", "c"})
    assert newly_unreachable(expired, retained) == frozenset({"a"})


# --- the run -----------------------------------------------------------------------------


def rewritten_history(env: Env) -> tuple[str, dict[str, FileRef]]:
    """S1 adds A, S2 adds B, S3 replaces A with C, S4 adds D. B's manifest is shared by S2 to S4."""
    identifier = env.create_table(partitioned=False)
    files: dict[str, FileRef] = {}
    files["a"] = env.append(identifier, rows_on(DAY1, [1, 2]))
    env.clock.advance(HOUR_MS)
    files["b"] = env.append(identifier, rows_on(DAY1, [3, 4]))
    env.clock.advance(HOUR_MS)
    replacement = env.data_file(identifier, rows_on(DAY1, [1, 2]))
    env.commit(identifier, SnapshotChange(operation="replace", add=(replacement,), remove=(files["a"].path,)))
    files["c"] = replacement
    env.clock.advance(HOUR_MS)
    files["d"] = env.append(identifier, rows_on(DAY1, [5]))
    env.clock.advance(HOUR_MS)
    return identifier, files


def is_metadata_json(path: str) -> bool:
    return path.endswith(".metadata.json")


def test_expiry_deletes_exactly_the_newly_unreachable_files(env: Env) -> None:
    identifier, files = rewritten_history(env)
    before = env.stored(identifier)
    expired_ids = env.snapshot_ids(identifier)[:3]

    phases, outcome = finish(env.start(identifier, OpKind.EXPIRE, older_than_ms=0, allow_delete=True))

    assert phases == [Phase.PLAN, Phase.COMMIT, Phase.CLEANUP]
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.planned_actions == 1
    assert len(env.snapshot_ids(identifier)) == 1
    state = env.state(identifier)
    still_reachable = reachable(state, env.store).all_paths()
    expected = {path for path in before if path not in still_reachable and not is_metadata_json(path)}
    assert set(outcome.files_deleted) == expected
    assert set(outcome.files_removed) == expected
    after = env.stored(identifier)
    assert {path for path in after if not is_metadata_json(path)} == before - expected - {
        path for path in before if is_metadata_json(path)
    }
    assert files["a"].path in expected
    assert {files["b"].path, files["c"].path, files["d"].path} <= after
    assert sum(1 for path in expected if "/snap-" in path) == 3
    assert outcome.bytes_deleted > 0
    env.check_readers(identifier, [1, 2, 3, 4, 5])
    lines = env.audit.lines(identifier)
    assert sum('"action":"remove-snapshot"' in line for line in lines) == 3
    assert all(any(str(snapshot_id) in line for line in lines) for snapshot_id in expired_ids)
    assert sum('"action":"delete-object"' in line for line in lines) == len(expected)


def test_without_allow_delete_the_outcome_lists_what_would_be_deleted(env: Env) -> None:
    identifier, files = rewritten_history(env)
    before = env.stored(identifier)
    env.meter.reset()
    outcome = env.run(identifier, OpKind.EXPIRE, older_than_ms=0)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert "would be deleted with allow_delete" in outcome.reason
    assert outcome.files_deleted == ()
    assert files["a"].path in outcome.files_removed
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert before <= env.stored(identifier)
    assert len(env.snapshot_ids(identifier)) == 1
    env.check_readers(identifier, [1, 2, 3, 4, 5])


def test_a_tagged_snapshot_keeps_its_files_and_stays_readable(env: Env) -> None:
    identifier, files = rewritten_history(env)
    first = env.snapshot_ids(identifier)[0]
    env.tag(identifier, first, "release")

    outcome = env.run(identifier, OpKind.EXPIRE, older_than_ms=0, allow_delete=True)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert set(env.snapshot_ids(identifier)) == {first, env.head(identifier)}
    assert files["a"].path in env.stored(identifier)
    assert env.own_keys(identifier, first) == [1, 2]
    env.check_readers(identifier, [1, 2, 3, 4, 5])


def test_nothing_old_enough_is_nothing_to_do(env: Env) -> None:
    identifier, _files = rewritten_history(env)
    phases, outcome = finish(env.start(identifier, OpKind.EXPIRE, older_than_ms=100 * HOUR_MS, allow_delete=True))
    assert phases == [Phase.PLAN]
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert outcome.planned_actions == 0
    assert len(env.snapshot_ids(identifier)) == 4


def test_an_expired_ref_is_removed_with_its_snapshots(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[0], "old", max_ref_age_ms=HOUR_MS)
    outcome = env.run(identifier, OpKind.EXPIRE, older_than_ms=0, allow_delete=True)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert set(env.state(identifier).metadata.refs) == {"main"}
    assert env.snapshot_ids(identifier) == [ids[3]]
    assert any('"action":"remove-ref"' in line for line in env.audit.lines(identifier))
    env.check_readers(identifier, [0, 1, 2, 3])


def test_a_tag_created_after_planning_protects_its_snapshot(env: Env) -> None:
    identifier, ids = history(env)
    run = env.start(identifier, OpKind.EXPIRE, older_than_ms=0, allow_delete=True)
    step_through(run, Phase.PLAN)
    env.tag(identifier, ids[1], "late")
    _phases, outcome = finish(run)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert set(env.snapshot_ids(identifier)) == {ids[1], ids[3]}
    assert env.own_keys(identifier, ids[1]) == [0, 1]


def test_everything_protected_after_planning_is_nothing_to_do(env: Env) -> None:
    identifier, ids = history(env, appends=2)
    run = env.start(identifier, OpKind.EXPIRE, older_than_ms=0, allow_delete=True)
    step_through(run, Phase.PLAN)
    env.tag(identifier, ids[0], "late")
    phases, outcome = finish(run)
    assert phases == [Phase.COMMIT]
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert outcome.planned_actions == 1
    assert len(env.snapshot_ids(identifier)) == 2


def test_a_commit_conflict_is_retried_and_concurrent_appends_survive(env: Env) -> None:
    identifier, ids = history(env)

    def concurrent_append() -> None:
        env.append(identifier, rows_on(DAY1, [77]))

    catalog = ScriptedCatalog(env.catalog, [concurrent_append, "conflict"])
    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(catalog=catalog), older_than_ms=0, allow_delete=True)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert ids[3] in env.snapshot_ids(identifier)
    env.check_readers(identifier, [0, 1, 2, 3, 77])


def test_conflicts_past_the_budget_are_a_conflict_outcome_and_delete_nothing(env: Env) -> None:
    identifier, _ids = history(env)
    before = env.stored(identifier)
    catalog = ScriptedCatalog(env.catalog, ["conflict", "conflict"])
    outcome = env.run(
        identifier, OpKind.EXPIRE, env.ctx(catalog=catalog), older_than_ms=0, allow_delete=True, retry_max_retries=1
    )
    assert outcome.kind is OutcomeKind.CONFLICT
    assert outcome.planned_actions == 1
    assert outcome.files_deleted == ()
    assert env.stored(identifier) == before
    assert len(env.snapshot_ids(identifier)) == 4


def test_a_file_referenced_again_before_cleanup_aborts_the_cleanup(env: Env) -> None:
    identifier, files = rewritten_history(env)
    run = env.start(identifier, OpKind.EXPIRE, older_than_ms=0, allow_delete=True)
    step_through(run, Phase.COMMIT)
    env.commit(identifier, SnapshotChange(operation="append", add=(files["a"],)))
    env.meter.reset()
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert "reachable from the current table metadata" in outcome.reason
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert outcome.exit_code == 5
    assert files["a"].path in env.stored(identifier)


def test_a_store_failure_in_cleanup_is_reported_after_the_expiry(env: Env) -> None:
    identifier, _files = rewritten_history(env)

    class FailDeletes:
        def before(self, op: StoreOp, path: str) -> None:
            if op is StoreOp.DELETE:
                raise TransientStoreError(path)

    failing = FaultyStore(env.store, FailDeletes())
    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(store=failing), older_than_ms=0, allow_delete=True)
    assert outcome.kind is OutcomeKind.FAILED
    assert outcome.reason.startswith("snapshots were expired, then file cleanup failed")
    assert len(env.snapshot_ids(identifier)) == 1
    env.check_readers(identifier, [1, 2, 3, 4, 5])


def test_expiry_on_a_table_sharing_another_tables_location_deletes_no_file(env: Env) -> None:
    """Security review H2: a table created at another table's location names the other
    table's live file in one snapshot and drops it in the next. Expiry then found the file
    inside "its" location and unreachable from its own metadata, and deleted it."""
    victim = env.create_table("victim", partitioned=False)
    live = env.append(victim, rows_on(DAY1, [1, 2, 3]))
    env.raw_catalog.create_table("db.shadow", SCHEMA, location=env.location(victim), properties={"format-version": "2"})
    env.commit("db.shadow", SnapshotChange(operation="append", add=(live,)))
    own = env.data_file("db.shadow", rows_on(DAY1, [9]))
    env.commit("db.shadow", SnapshotChange(operation="overwrite", add=(own,), remove=(live.path,)))
    env.clock.advance(10 * 24 * HOUR_MS)
    stored = env.stored(victim)
    env.meter.reset()

    outcome = env.run("db.shadow", OpKind.EXPIRE, env.ctx(allow_delete=True))

    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert "expired 1 snapshot(s)" in outcome.reason
    assert "overlaps the location of: db.victim" in outcome.reason
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert stored <= env.stored(victim)
    assert len(env.snapshot_ids("db.shadow")) == 1
    env.check_readers(victim, [1, 2, 3])


# --- races between the load and the swap (spec review H1) ---------------------------------


def test_a_tag_created_between_load_and_swap_stops_the_file_cleanup(env: Env) -> None:
    """A new ref name is covered by no requirement. The catalog drops the tag with its
    snapshot; the files that snapshot needs must stay."""
    identifier, files = rewritten_history(env)
    ids = env.snapshot_ids(identifier)
    before = env.stored(identifier)
    catalog = ScriptedCatalog(env.catalog, [lambda: env.tag(identifier, ids[1], "audit")])
    env.meter.reset()

    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(catalog=catalog), older_than_ms=0, allow_delete=True)

    assert outcome.kind is OutcomeKind.SAFETY_ABORT
    assert "no file was deleted" in outcome.reason
    assert "applied to other metadata than the selection was made from" in outcome.reason
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert before <= env.stored(identifier)
    assert files["a"].path in env.stored(identifier)


def test_a_rollback_of_main_between_load_and_swap_is_a_conflict_and_main_survives(env: Env) -> None:
    identifier, files = rewritten_history(env)
    ids = env.snapshot_ids(identifier)

    def rollback() -> None:
        env.raw_catalog.load_table(identifier).manage_snapshots().rollback_to_snapshot(ids[1]).commit()

    catalog = ScriptedCatalog(env.catalog, [rollback])
    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(catalog=catalog), older_than_ms=0, allow_delete=True)

    assert catalog.commit_calls == 2
    assert outcome.kind is OutcomeKind.COMMITTED
    state = env.state(identifier)
    assert state.metadata.refs["main"].snapshot_id == ids[1]
    assert ids[1] in env.snapshot_ids(identifier)
    assert {files["a"].path, files["b"].path} <= env.stored(identifier)
    env.check_readers(identifier, [1, 2, 3, 4])


def test_a_moved_tag_between_load_and_swap_is_a_conflict_and_keeps_its_snapshot(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[3], "release")

    def move_tag() -> None:
        table = env.raw_catalog.load_table(identifier)
        table.manage_snapshots().remove_tag("release").create_tag(ids[0], "release").commit()

    catalog = ScriptedCatalog(env.catalog, [move_tag])
    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(catalog=catalog), older_than_ms=0, allow_delete=True)

    assert catalog.commit_calls == 2
    assert outcome.kind is OutcomeKind.COMMITTED
    assert env.state(identifier).metadata.refs["release"].snapshot_id == ids[0]
    assert set(env.snapshot_ids(identifier)) == {ids[0], ids[3]}
    assert env.own_keys(identifier, ids[0]) == [0]


def test_a_snapshot_expired_by_another_process_is_a_conflict_not_a_raw_error(env: Env) -> None:
    identifier, ids = history(env)

    def other_expiry() -> None:
        env.catalog.commit(identifier, (), (RemoveSnapshotsUpdate.model_validate({"snapshot-ids": [ids[0]]}),))

    catalog = ScriptedCatalog(env.catalog, [other_expiry])
    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(catalog=catalog), older_than_ms=0, allow_delete=True)

    assert catalog.commit_calls == 2
    assert outcome.kind is OutcomeKind.COMMITTED
    assert "expired 2 snapshot(s)" in outcome.reason
    assert env.snapshot_ids(identifier) == [ids[3]]
    env.check_readers(identifier, [0, 1, 2, 3])


def test_every_ref_of_the_loaded_state_is_required_to_be_unchanged(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[1], "keep")
    requirements = ref_requirements(env.state(identifier).metadata)
    assert [(r.ref, r.snapshot_id) for r in requirements if isinstance(r, AssertRefSnapshotId)] == [
        ("keep", ids[1]),
        ("main", ids[3]),
    ]


def test_commit_surprise_names_what_differs(env: Env) -> None:
    identifier, ids = history(env)
    env.tag(identifier, ids[0], "old")
    before = env.state(identifier)
    selection = Selection(expired=(ids[0],), removed_refs=("old",))
    after = env.catalog.commit(identifier, (), removal_updates(selection))
    assert commit_surprise(before, selection, after) is None

    def with_refs(refs: dict[str, SnapshotRef]) -> TableState:
        return dataclasses.replace(after, metadata=after.metadata.model_copy(update={"refs": refs}))

    main = after.metadata.refs["main"]
    assert commit_surprise(before, selection, with_refs({})) == "the main branch is gone after the commit"
    moved = main.model_copy(update={"snapshot_id": ids[2]})
    assert commit_surprise(before, selection, with_refs({"main": moved})) == (
        "refs differ from the attempt after the commit: main"
    )
    assert commit_surprise(before, Selection(expired=(ids[0],)), after) == (
        "refs differ from the attempt after the commit: old"
    )
    later = env.catalog.commit(identifier, (), (SetPropertiesUpdate(updates={"a": "b"}),))
    assert commit_surprise(before, selection, later) == (
        "the commit was applied to other metadata than the selection was made from"
    )
    no_log = dataclasses.replace(after, metadata=after.metadata.model_copy(update={"metadata_log": []}))
    assert commit_surprise(before, selection, no_log) is not None


# --- cost prediction (quality review M1) --------------------------------------------------


class Recorded:
    """A store policy that records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[StoreOp, str]] = []

    def before(self, op: StoreOp, path: str) -> None:
        self.calls.append((op, path))

    def count(self, op: StoreOp, suffix: str = "") -> int:
        return sum(1 for seen, path in self.calls if seen is op and path.endswith(suffix))


def test_the_plan_predicts_what_the_cleanup_reads_and_deletes(env: Env) -> None:
    """The shape held the number of expired snapshots as "manifests" and no delete count, so
    the predicted HEADs and deletes were always zero."""
    identifier, ids = history(env)
    gone = env.view(identifier).data_files[0]
    env.commit(identifier, SnapshotChange(operation="delete", remove=(gone.path,)))
    env.clock.advance(HOUR_MS)
    options: dict[str, Any] = {"older_than_age_ms": 0, "allow_delete": True}

    (action,) = plan(env.ctx(**options), identifier, (OpKind.EXPIRE,)).actions
    terms = action.cost.terms
    assert terms["manifest_list_gets"] == len(ids) + 1
    assert terms["deletes"] == terms["proof_heads"] > len(ids)
    assert (action.cost.requests.class_a, action.cost.requests.free_ops) == (0, terms["deletes"])

    recorded = Recorded()
    outcome = env.run(identifier, OpKind.EXPIRE, env.ctx(store=FaultyStore(env.store, recorded), **options))
    assert outcome.kind is OutcomeKind.COMMITTED, outcome.reason
    assert gone.path in outcome.files_deleted
    assert terms["deletes"] == len(outcome.files_deleted) == recorded.count(StoreOp.DELETE)
    assert terms["proof_heads"] == recorded.count(StoreOp.HEAD)
    assert terms["manifest_list_gets"] + terms["manifest_gets"] == recorded.count(StoreOp.GET, ".avro")
    assert action.cost.requests.class_b == recorded.count(StoreOp.GET) + recorded.count(StoreOp.HEAD)


def test_partition_statistics_of_an_expired_snapshot_are_removed_and_deleted(env: Env) -> None:
    """Spec review L3: the entry stayed in the metadata, so its file stayed reachable for ever."""
    identifier, ids = history(env)
    location = env.location(identifier)
    paths = {snapshot_id: f"{location}/metadata/partition-stats-{snapshot_id}.parquet" for snapshot_id in ids[:2]}
    for snapshot_id, path in paths.items():
        env.store.put(path, b"statistics")
        entry = PartitionStatisticsFile.model_validate(
            {"snapshot-id": snapshot_id, "statistics-path": path, "file-size-in-bytes": 10}
        )
        env.catalog.commit(
            identifier, (), (SetPartitionStatisticsUpdate.model_validate({"partition-statistics": entry}),)
        )
    env.clock.advance(HOUR_MS)

    outcome = env.run(identifier, OpKind.EXPIRE, older_than_age_ms=0, retain_last=3, allow_delete=True)
    assert outcome.kind is OutcomeKind.COMMITTED, outcome.reason
    after = env.state(identifier).metadata
    assert [snapshot.snapshot_id for snapshot in after.snapshots] == ids[1:]
    assert [entry.snapshot_id for entry in after.partition_statistics] == [ids[1]]
    assert paths[ids[0]] in outcome.files_deleted
    assert not env.store.exists(paths[ids[0]])
    assert env.store.exists(paths[ids[1]])
    selection = Selection(expired=(ids[2],), removed_refs=())
    assert removal_updates(selection, after) == removal_updates(selection)
