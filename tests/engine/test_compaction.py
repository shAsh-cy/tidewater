from __future__ import annotations

import datetime as dt
import hashlib

import pytest
from pyiceberg.types import ListType, LongType, NestedField

from tests.engine.support import Env, FailNth, finish, step_through
from tests.support.avro import declared_fields
from tests.support.catalogs import ScriptedCatalog
from tests.support.tables import DAY1, DAY2, SCHEMA, arrow_rows, rows_on
from tidewater.core.errors import TransientStoreError, ValidationConflictError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import StoreOp
from tidewater.core.types import FileContent, FileRef, OpKind, Phase, SnapshotChange
from tidewater.engine.compaction import LiveFiles, assumed_gone, output_partition, replacement_sequence_number
from tidewater.engine.rolling import RollingWriter, RollTarget, should_roll
from tidewater.harness.faults import SimulatedCrash
from tidewater.harness.manifests import ManifestStore
from tidewater.iceberg import compat
from tidewater.iceberg.datafile import UNPARTITIONED, PartitionTarget
from tidewater.iceberg.days import DAY_SPEC, day_target
from tidewater.iceberg.delete_index import DeleteIndex
from tidewater.iceberg.snapshot_build import has_live_files
from tidewater.store.decorators import FaultyStore
from tidewater.store.memory import InMemoryStore

GROUP_PHASES = [Phase.READ, Phase.WRITE, Phase.VALIDATE, Phase.COMMIT, Phase.CLEANUP]


def fragmented(
    env: Env, days: tuple[dt.date, ...] = (DAY1, DAY2), files: int = 4, rows: int = 5
) -> tuple[str, list[int]]:
    identifier = env.create_table()
    keys: list[int] = []
    for day in days:
        for _ in range(files):
            batch = list(range(len(keys), len(keys) + rows))
            env.append_day(identifier, day, batch)
            keys.extend(batch)
    return identifier, keys


def replacement_files(env: Env, identifier: str) -> set[str]:
    """Data files the engine wrote; the test writers name theirs data-, posdel- and eqdel-."""
    writer_prefixes = ("data-", "posdel-", "eqdel-")
    return {
        path
        for path in env.stored(identifier)
        if "/data/" in path and not path.rsplit("/", 1)[1].startswith(writer_prefixes)
    }


def data_objects(env: Env, identifier: str) -> set[str]:
    return {path for path in env.stored(identifier) if "/data/" in path}


# --- the plain rewrite -------------------------------------------------------------------


def test_compacts_a_fragmented_partitioned_table(env: Env) -> None:
    identifier, keys = fragmented(env)
    start = env.view(identifier)
    run = env.start(identifier, OpKind.COMPACT)
    phases, outcome = finish(run)

    assert phases == [Phase.PLAN, *GROUP_PHASES, *GROUP_PHASES]
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.planned_actions == 2
    assert [group.kind for group in outcome.groups] == [OutcomeKind.COMMITTED] * 2
    assert len(outcome.snapshot_ids) == 2
    after = env.view(identifier)
    assert len(start.data_files) == 8
    assert len(after.data_files) == 2
    assert {file.partition_path for file in after.data_files} == {"ts_day=2026-12-01", "ts_day=2026-12-02"}
    for file in after.data_files:
        assert file.data_sequence_number == start.sequence_number
        assert f"/data/{file.partition_path}/" in file.path
    assert sorted(outcome.files_added) == sorted(file.path for file in after.data_files)
    assert sorted(outcome.files_removed) == sorted(file.path for file in start.data_files)
    assert outcome.files_deleted == ()
    env.check_readers(identifier, keys)


def test_snapshot_summary_carries_run_plan_and_attempt_ids(env: Env) -> None:
    identifier, _keys = fragmented(env, days=(DAY1,))
    outcome = env.run(identifier, OpKind.COMPACT)
    snapshot = env.state(identifier).metadata.snapshot_by_id(outcome.snapshot_ids[0])
    assert snapshot is not None
    summary = compat.summary_properties(snapshot)
    assert snapshot.summary is not None
    assert snapshot.summary.operation.value == "replace"
    assert len(summary["tidewater.plan-sha256"]) == 64
    assert summary["tidewater.run-id"]
    assert summary["tidewater.attempt-id"]
    assert summary["tidewater.version"]
    assert summary["tidewater.operation"] == "compact"
    assert summary["tidewater.action-id"] == "compact-0001"


def test_a_compacted_table_has_nothing_left_to_do(env: Env) -> None:
    identifier, keys = fragmented(env)
    env.run(identifier, OpKind.COMPACT)
    head = env.head(identifier)
    phases, outcome = finish(env.start(identifier, OpKind.COMPACT))
    assert phases == [Phase.PLAN]
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert outcome.planned_actions == 0
    assert env.head(identifier) == head
    env.check_readers(identifier, keys)


def test_an_empty_table_has_nothing_to_do(env: Env) -> None:
    identifier = env.create_table()
    assert env.run(identifier, OpKind.COMPACT).kind is OutcomeKind.NOTHING_TO_DO


def test_partition_restriction_rewrites_only_that_partition(env: Env) -> None:
    identifier, keys = fragmented(env)
    outcome = env.run(identifier, OpKind.COMPACT, partitions=("ts_day=2026-12-02",))
    assert outcome.planned_actions == 1
    after = env.view(identifier)
    assert sum(1 for file in after.data_files if file.partition_path == "ts_day=2026-12-01") == 4
    assert sum(1 for file in after.data_files if file.partition_path == "ts_day=2026-12-02") == 1
    env.check_readers(identifier, keys)


def test_audit_records_every_entry_removed_from_metadata(env: Env) -> None:
    identifier, _keys = fragmented(env, days=(DAY1,))
    outcome = env.run(identifier, OpKind.COMPACT)
    lines = env.audit.lines(identifier)
    assert len(lines) == 4
    assert all('"action":"remove-manifest-entry"' in line for line in lines)
    assert all(any(path in line for path in outcome.files_removed) for line in lines)


# --- deletes -----------------------------------------------------------------------------


def test_position_deletes_are_applied_and_removed_in_the_same_commit(env: Env) -> None:
    identifier = env.create_table()
    first = env.append_day(identifier, DAY1, range(0, 10))
    second = env.append_day(identifier, DAY1, range(10, 20))
    env.delete_positions(identifier, first, [0, 1])
    env.delete_positions_in(identifier, {first.path: [5], second.path: [0, 9]}, first)
    expected = sorted(set(range(20)) - {0, 1, 5, 10, 19})
    env.check_readers(identifier, expected)

    outcome = env.run(identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    after = env.view(identifier)
    assert len(after.data_files) == 1
    assert after.delete_files == ()
    assert len(outcome.files_removed) == 4
    assert after.data_files[0].record_count == len(expected)
    env.check_readers(identifier, expected)


def test_a_delete_file_that_still_applies_outside_the_group_is_kept(env: Env) -> None:
    identifier = env.create_table()
    small_a = env.append_day(identifier, DAY1, range(0, 5))
    small_b = env.append_day(identifier, DAY1, range(5, 10))
    big = env.append_day(identifier, DAY1, range(100, 400))
    shared = env.delete_positions_in(identifier, {small_a.path: [0], big.path: [0]}, small_a)
    expected = sorted((set(range(10)) | set(range(100, 400))) - {0, 100})
    limit = int((small_b.size_bytes + big.size_bytes) / 2 / 0.75)

    outcome = env.run(identifier, OpKind.COMPACT, target_file_size_bytes=limit, max_group_bytes=10 * limit)

    assert outcome.kind is OutcomeKind.COMMITTED
    after = env.view(identifier)
    assert big.path in after.data_by_path()
    assert [delete.path for delete in after.delete_files] == [shared.path]
    assert shared.path not in outcome.files_removed
    env.check_readers(identifier, expected)


def test_equality_deletes_are_applied_and_removed(env: Env) -> None:
    identifier = env.create_table()
    env.append_day(identifier, DAY1, range(0, 10))
    env.append_day(identifier, DAY1, range(10, 20))
    env.delete_keys(identifier, [3, 12], day_target(DAY1))
    expected = sorted(set(range(20)) - {3, 12})
    env.check_readers(identifier, expected, equality_deletes=True)

    outcome = env.run(identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    after = env.view(identifier)
    assert after.delete_files == ()
    assert len(after.data_files) == 1
    env.check_readers(identifier, expected)


def test_a_global_equality_delete_needed_by_another_partition_is_kept(env: Env) -> None:
    identifier, keys = fragmented(env, files=2)
    global_delete = env.delete_keys(identifier, [1, 11], env.unpartitioned_spec(identifier))
    expected = sorted(set(keys) - {1, 11})
    outcome = env.run(identifier, OpKind.COMPACT, partitions=("ts_day=2026-12-01",))

    assert outcome.kind is OutcomeKind.COMMITTED
    assert [delete.path for delete in env.view(identifier).delete_files] == [global_delete.path]
    env.check_readers(identifier, expected, equality_deletes=True)

    again = env.run(identifier, OpKind.COMPACT)
    assert again.kind is OutcomeKind.COMMITTED
    assert env.view(identifier).delete_files == ()
    env.check_readers(identifier, expected)


def declared_equality_ids(env: Env, identifier: str) -> dict[str, str]:
    """The declared type of ``equality_ids`` in each live delete manifest, by path."""
    state = env.state(identifier)
    snapshot = state.metadata.current_snapshot()
    assert snapshot is not None
    manifests = compat.parse_manifest_list(snapshot.manifest_list, env.store.get(snapshot.manifest_list))
    return {
        manifest.manifest_path: declared_fields(env.store, manifest.manifest_path)[135][1]
        for manifest in manifests
        if compat.manifest_content(manifest) == compat.MANIFEST_CONTENT_DELETES and has_live_files(manifest)
    }


def as_an_earlier_build_wrote_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Declare ``equality_ids`` as a list of long, which is what builds before the repair did."""
    listed = ListType(136, LongType(), element_required=True)
    monkeypatch.setattr(compat, "_EQUALITY_IDS", NestedField(135, "equality_ids", listed, required=False))


def test_a_manifest_of_an_earlier_build_is_read_carried_and_corrected_when_rewritten(env: Env) -> None:
    identifier, keys = fragmented(env, files=2)
    with pytest.MonkeyPatch.context() as earlier:
        as_an_earlier_build_wrote_it(earlier)
        both_days = tuple(
            env.equality_delete_file(identifier, [key], day_target(day)) for key, day in ((1, DAY1), (11, DAY2))
        )
        env.commit(identifier, SnapshotChange(operation="delete", add=both_days))
        env.delete_keys(identifier, [12], day_target(DAY2))
    before = declared_equality_ids(env, identifier)
    expected = sorted(set(keys) - {1, 11, 12})
    assert list(before.values()) == ["list<136: long>"] * 2
    env.check_readers(identifier, expected, equality_deletes=True)
    table = env.raw_catalog.load_table(identifier)
    snapshot = table.current_snapshot()
    assert snapshot is not None
    deletes = sorted(delete.path for delete in env.view(identifier).delete_files)
    assert sorted(entry.path for entry in ManifestStore(env.store).snapshot(snapshot).delete_files) == deletes
    listed = table.inspect.delete_files()
    assert sorted(listed.column("file_path").to_pylist()) == deletes
    assert listed.column("equality_ids").to_pylist() == [[1]] * 3

    assert env.run(identifier, OpKind.COMPACT, partitions=("ts_day=2026-12-01",)).kind is OutcomeKind.COMMITTED

    after = declared_equality_ids(env, identifier)
    carried = before.keys() & after.keys()
    assert [after[path] for path in carried] == ["list<136: long>"]
    assert [after[path] for path in after.keys() - carried] == ["list<136: int>"]
    env.check_readers(identifier, expected, equality_deletes=True)

    assert env.run(identifier, OpKind.COMPACT).kind is OutcomeKind.COMMITTED
    assert declared_equality_ids(env, identifier) == {}
    env.check_readers(identifier, expected)


def test_a_delete_ratio_threshold_of_zero_clears_every_delete_file_that_applies(env: Env) -> None:
    """How the owner of a table with manifests of an earlier build gets rid of them."""
    identifier = env.create_table()
    env.append_day(identifier, DAY1, range(100))
    env.delete_keys(identifier, [3], day_target(DAY1))

    assert env.run(identifier, OpKind.COMPACT, target_file_size_bytes=1).kind is OutcomeKind.NOTHING_TO_DO
    outcome = env.run(identifier, OpKind.COMPACT, target_file_size_bytes=1, delete_ratio_threshold=0.0)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert declared_equality_ids(env, identifier) == {}
    env.check_readers(identifier, sorted(set(range(100)) - {3}))


def test_a_group_whose_rows_are_all_deleted_commits_a_pure_removal(env: Env) -> None:
    identifier = env.create_table()
    doomed = env.append_day(identifier, DAY1, range(0, 3))
    env.append_day(identifier, DAY2, range(10, 13))
    env.delete_positions(identifier, doomed, [0, 1, 2])

    outcome = env.run(identifier, OpKind.COMPACT)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.files_added == ()
    assert len(outcome.files_removed) == 2
    after = env.view(identifier)
    assert [file.partition_path for file in after.data_files] == ["ts_day=2026-12-02"]
    assert after.delete_files == ()
    env.check_readers(identifier, [10, 11, 12])


# --- concurrent writers ------------------------------------------------------------------


def test_a_concurrent_equality_delete_still_applies_after_the_rewrite(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    run = env.start(identifier, OpKind.COMPACT)
    step_through(run, Phase.WRITE)
    env.delete_keys(identifier, [2, 7], day_target(DAY1))
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.COMMITTED
    expected = sorted(set(keys) - {2, 7})
    after = env.view(identifier)
    assert len(after.data_files) == 1
    assert len(after.delete_files) == 1
    assert after.data_files[0].data_sequence_number < after.delete_files[0].data_sequence_number
    env.check_readers(identifier, expected, equality_deletes=True)


def test_a_concurrent_position_delete_loses_only_its_group(env: Env) -> None:
    identifier, keys = fragmented(env)
    victim = next(file for file in env.view(identifier).data_files if file.partition_path == "ts_day=2026-12-01")
    before = data_objects(env, identifier)
    run = env.start(identifier, OpKind.COMPACT)
    step_through(run, Phase.READ)
    delete_file = env.delete_positions(identifier, victim, [0])
    phases, outcome = finish(run)

    assert phases == [Phase.WRITE, Phase.VALIDATE, Phase.CLEANUP, *GROUP_PHASES]
    # One group lost, one won: the run is not a success (quality review M2), the win is still reported.
    assert outcome.kind is OutcomeKind.VALIDATION
    assert outcome.exit_code == 4
    assert len(outcome.snapshot_ids) == 1
    assert outcome.planned_actions == 2
    lost, won = outcome.groups
    assert lost.kind is OutcomeKind.VALIDATION
    assert "ValidationConflictError" in lost.reason
    assert won.kind is OutcomeKind.COMMITTED
    assert len(outcome.files_deleted) == 1
    assert data_objects(env, identifier) == before | {delete_file.path} | set(won.files_added)
    after = env.view(identifier)
    assert sum(1 for file in after.data_files if file.partition_path == "ts_day=2026-12-01") == 4
    assert sum(1 for file in after.data_files if file.partition_path == "ts_day=2026-12-02") == 1
    removed_key = env.own_keys(identifier)
    assert len(removed_key) == len(keys) - 1
    env.check_readers(identifier, removed_key)
    assert any('"action":"delete-object"' in line for line in env.audit.lines(identifier))


def test_a_position_delete_between_validate_and_commit_is_caught_by_the_commit(env: Env) -> None:
    identifier, _keys = fragmented(env, days=(DAY1,))
    victim = env.view(identifier).data_files[0]
    run = env.start(identifier, OpKind.COMPACT)
    step_through(run, Phase.VALIDATE)
    env.delete_positions(identifier, victim, [1])
    phases, outcome = finish(run)

    assert phases == [Phase.COMMIT, Phase.CLEANUP]
    assert outcome.kind is OutcomeKind.VALIDATION
    assert outcome.snapshot_ids == ()
    assert replacement_files(env, identifier) == set()
    assert len(env.view(identifier).data_files) == 4


def test_a_concurrent_append_is_not_a_conflict(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    run = env.start(identifier, OpKind.COMPACT)
    step_through(run, Phase.WRITE)
    env.append_day(identifier, DAY1, [900, 901])
    _phases, outcome = finish(run)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert len(env.view(identifier).data_files) == 2
    env.check_readers(identifier, [*keys, 900, 901])


def test_a_concurrent_removal_of_a_group_file_is_a_validation_outcome(env: Env) -> None:
    identifier, _keys = fragmented(env, days=(DAY1,), files=2)
    victim = env.view(identifier).data_files[0]
    run = env.start(identifier, OpKind.COMPACT)
    step_through(run, Phase.WRITE)
    env.commit(identifier, SnapshotChange(operation="delete", remove=(victim.path,)))
    _phases, outcome = finish(run)
    assert outcome.kind is OutcomeKind.VALIDATION
    assert replacement_files(env, identifier) == set()
    env.check_readers(identifier, range(5, 10))


# --- commit outcomes ---------------------------------------------------------------------


def test_definite_conflicts_past_the_retry_budget_are_a_conflict_outcome(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    catalog = ScriptedCatalog(env.catalog, ["conflict", "conflict"])
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog), retry_max_retries=1)

    assert catalog.commit_calls == 2
    assert outcome.kind is OutcomeKind.CONFLICT
    assert outcome.planned_actions == 1
    assert outcome.snapshot_ids == ()
    assert outcome.exit_code == 3
    assert len(outcome.files_deleted) == 1
    assert replacement_files(env, identifier) == set()
    env.check_readers(identifier, keys)


def test_a_conflict_is_retried_and_then_commits(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    catalog = ScriptedCatalog(env.catalog, ["conflict"])
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.groups[0].attempts == 2
    env.check_readers(identifier, keys)


def test_a_retry_after_a_conflict_validates_against_the_writer_that_won(env: Env) -> None:
    """Mutant B11: the first attempt loses to a writer that deletes a row of a file in the
    group. The retry must validate again and stop, or the row comes back."""
    identifier, keys = fragmented(env, days=(DAY1,))
    victim = env.view(identifier).data_files[1]

    def concurrent_delete() -> None:
        env.delete_positions(identifier, victim, [0])

    catalog = ScriptedCatalog(env.catalog, [concurrent_delete])
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))

    assert outcome.kind is OutcomeKind.VALIDATION
    assert [group.kind for group in outcome.groups] == [OutcomeKind.VALIDATION]
    assert catalog.commit_calls == 1
    assert len(env.view(identifier).data_files) == 4
    env.check_readers(identifier, [key for key in keys if key != 5])


def test_an_ambiguous_commit_that_landed_is_a_success_and_deletes_nothing(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    catalog = ScriptedCatalog(env.catalog, ["ambiguous-landed"])
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))

    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.files_deleted == ()
    assert len(env.view(identifier).data_files) == 1
    env.check_readers(identifier, keys)


def test_an_unresolved_ambiguous_commit_that_landed_keeps_every_file(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    catalog = ScriptedCatalog(env.catalog, ["ambiguous-landed"], fail_loads_after_commit=True)
    env.meter.reset()
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))

    assert outcome.kind is OutcomeKind.FAILED
    assert "commit outcome unknown" in outcome.reason
    assert outcome.files_deleted == ()
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    after = env.view(identifier)
    assert len(after.data_files) == 1
    assert after.data_files[0].path in env.stored(identifier)
    env.check_readers(identifier, keys)


def test_an_unresolved_ambiguous_commit_that_did_not_land_leaves_orphans(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    head = env.head(identifier)
    catalog = ScriptedCatalog(env.catalog, ["ambiguous-lost"], fail_loads_after_commit=True)
    env.meter.reset()
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))

    assert outcome.kind is OutcomeKind.FAILED
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    assert len(replacement_files(env, identifier)) == 1
    assert env.head(identifier) == head
    env.check_readers(identifier, keys)


def test_an_ambiguous_commit_that_did_not_land_is_retried(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    catalog = ScriptedCatalog(env.catalog, ["ambiguous-lost"])
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.groups[0].attempts == 2
    env.check_readers(identifier, keys)


def assert_nothing_lost_after_late_landing(
    env: Env, identifier: str, catalog: ScriptedCatalog, keys: list[int]
) -> None:
    """The held request lands after the run ended: every file it references must still exist."""
    written = replacement_files(env, identifier)
    assert len(written) == 1
    catalog.deliver()
    live = {file.path for file in env.view(identifier).data_files}
    assert live == written
    assert live <= env.stored(identifier)
    env.check_readers(identifier, keys)


def test_a_store_error_after_an_ambiguous_commit_deletes_nothing(env: Env) -> None:
    """Security review H1, spec review H2: one network blip times the commit out and fails
    the next manifest write. The first request is still in flight and lands afterwards."""
    identifier, keys = fragmented(env, days=(DAY1,))
    catalog = ScriptedCatalog(env.catalog, ["ambiguous-held"])
    faulty = FaultyStore(env.store, FailNth(StoreOp.PUT, "-m0.avro", TransientStoreError("reset"), nth=2))
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog, store=faulty))

    assert outcome.kind is OutcomeKind.FAILED
    assert "commit outcome unknown" in outcome.reason
    assert "TransientStoreError" in outcome.reason
    assert outcome.files_deleted == ()
    assert_nothing_lost_after_late_landing(env, identifier, catalog, keys)


def test_a_refusal_after_an_ambiguous_commit_deletes_nothing(env: Env) -> None:
    """The retry is refused by a safety check (the metadata directory now lies outside the
    table) while the first request is still in flight."""
    identifier, keys = fragmented(env, days=(DAY1,))
    elsewhere = {"write.metadata.path": f"file://{env.root}/elsewhere"}
    catalog = ScriptedCatalog(
        env.catalog, ["ambiguous-held"], after_commit=[lambda: env.set_properties(identifier, elsewhere)]
    )
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(catalog=catalog))

    assert catalog.commit_calls == 1
    assert outcome.kind is OutcomeKind.FAILED
    assert "commit outcome unknown" in outcome.reason
    assert "PathSafetyError" in outcome.reason
    assert outcome.files_deleted == ()
    assert_nothing_lost_after_late_landing(env, identifier, catalog, keys)


# --- crashes and store failures ----------------------------------------------------------


def test_a_crash_after_data_files_are_written_leaves_orphans_and_no_commit(env: Env) -> None:
    identifier, keys = fragmented(env, days=(DAY1,))
    head = env.head(identifier)
    crashing = FaultyStore(env.store, FailNth(StoreOp.PUT, "/metadata/", SimulatedCrash("killed")))
    run = env.start(identifier, OpKind.COMPACT, env.ctx(store=crashing))
    env.meter.reset()
    with pytest.raises(SimulatedCrash):
        finish(run)

    assert env.head(identifier) == head
    assert len(replacement_files(env, identifier)) == 1
    assert env.meter.counts.get(StoreOp.DELETE, 0) == 0
    env.check_readers(identifier, keys)


def test_a_store_failure_while_writing_fails_the_group_and_cleans_up(env: Env) -> None:
    identifier, keys = fragmented(env)
    failing = FaultyStore(env.store, FailNth(StoreOp.GET, "/data/ts_day=2026-12-01/", TransientStoreError("reset")))
    outcome = env.run(identifier, OpKind.COMPACT, env.ctx(store=failing))

    assert [group.kind for group in outcome.groups] == [OutcomeKind.FAILED, OutcomeKind.COMMITTED]
    assert outcome.kind is OutcomeKind.FAILED
    assert outcome.exit_code == 6
    assert outcome.reason.startswith("1 of 2 group(s) committed; first problem:")
    assert len(outcome.snapshot_ids) == 1
    assert "TransientStoreError" in outcome.reason
    assert len(env.view(identifier).data_files) == 5
    env.check_readers(identifier, keys)


def test_a_failed_cleanup_is_reported_and_the_run_goes_on(env: Env) -> None:
    identifier, keys = fragmented(env)
    victim = next(file for file in env.view(identifier).data_files if file.partition_path == "ts_day=2026-12-01")
    failing = FaultyStore(env.store, FailNth(StoreOp.DELETE, "/data/", TransientStoreError("reset")))
    run = env.start(identifier, OpKind.COMPACT, env.ctx(store=failing))
    step_through(run, Phase.READ)
    env.delete_positions(identifier, victim, [0])
    _phases, outcome = finish(run)

    assert [group.kind for group in outcome.groups] == [OutcomeKind.VALIDATION, OutcomeKind.COMMITTED]
    assert "left as orphans" in outcome.groups[0].reason
    assert len(replacement_files(env, identifier)) == 2
    assert len(env.own_keys(identifier)) == len(keys) - 1


# --- output files ------------------------------------------------------------------------


def noisy_rows(day: dt.date, keys: range) -> list[tuple[int, dt.datetime, str]]:
    stamp = dt.datetime(day.year, day.month, day.day, 2, 0, 0)
    return [(k, stamp, hashlib.sha256(str(k).encode()).hexdigest()) for k in keys]


def test_output_files_roll_over_at_the_target_size(env: Env) -> None:
    identifier = env.create_table()
    keys: list[int] = []
    for start in range(0, 1200, 100):
        env.append(identifier, noisy_rows(DAY1, range(start, start + 100)), day_target(DAY1))
        keys.extend(range(start, start + 100))
    largest = max(file.size_bytes for file in env.view(identifier).data_files)
    target = 3 * largest

    outcome = env.run(
        identifier, OpKind.COMPACT, target_file_size_bytes=target, max_group_bytes=100 * target, row_batch_size=37
    )

    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.planned_actions == 1
    after = env.view(identifier)
    assert len(after.data_files) >= 3
    assert len(after.data_files) <= 8
    assert all(file.size_bytes <= target for file in after.data_files)
    assert sum(file.record_count for file in after.data_files) == 1200
    assert 1200 % 37 != 0
    env.check_readers(identifier, keys)


def test_rolling_writer_stores_the_last_partial_file() -> None:
    store = InMemoryStore()
    names = iter(f"mem://t/data/out-{n}.parquet" for n in range(100))
    target = RollTarget(UNPARTITIONED, target_bytes=1 << 30, data_sequence_number=4, properties={})
    writer = RollingWriter(store, SCHEMA, target, lambda: next(names))
    table = arrow_rows(rows_on(DAY1, range(10)))
    for batch in table.cast(compat.arrow_schema(SCHEMA)).to_batches(max_chunksize=3):
        writer.write(batch)
    assert writer.written == []
    written = writer.finish()
    assert [file.record_count for file in written] == [10]
    assert written[0].data_sequence_number == 4
    assert written[0].size_bytes == store.head(written[0].path).size_bytes
    assert writer.finish() == written


def test_rolling_writer_skips_empty_batches_and_writes_nothing_for_no_rows() -> None:
    store = InMemoryStore()
    target = RollTarget(UNPARTITIONED, target_bytes=10, data_sequence_number=1, properties={})
    writer = RollingWriter(store, SCHEMA, target, lambda: "mem://t/x")
    empty = arrow_rows([]).cast(compat.arrow_schema(SCHEMA)).to_batches()
    for batch in empty:
        writer.write(batch)
    assert writer.finish() == ()
    assert list(store.list("mem://")) == []


def test_should_roll_rule() -> None:
    assert not should_roll(100, 50, 200)
    assert should_roll(150, 50, 200)
    assert should_roll(10, 500, 200)


# --- single rules ------------------------------------------------------------------------


def file_in(day: dt.date, name: str) -> FileRef:
    target = day_target(day)
    return FileRef(f"file:///t/data/{name}", FileContent.DATA, 0, target.partition, target.partition_path, 1, 1, 1)


def test_output_partition_is_the_partition_of_the_inputs() -> None:
    target = output_partition([file_in(DAY2, "a"), file_in(DAY2, "b")])
    assert target == day_target(DAY2)
    with pytest.raises(ValidationConflictError):
        output_partition([file_in(DAY1, "a"), file_in(DAY2, "b")])


def test_replacement_files_carry_the_starting_sequence_number(env: Env) -> None:
    identifier, _keys = fragmented(env, days=(DAY1,), files=3)
    view = env.view(identifier)
    assert view.sequence_number == 3
    assert replacement_sequence_number(view) == 3


def test_a_rollback_between_groups_keeps_the_delete_the_restored_files_need(env: Env) -> None:
    """Spec review H3: group 2 dropped a global equality delete because group 1 had rewritten
    the other files it applied to. After a rollback to the starting snapshot those files are
    live again, and the dropped delete brought key 1 back."""
    identifier, keys = fragmented(env, files=2)
    global_delete = env.delete_keys(identifier, [1, 11], env.unpartitioned_spec(identifier))
    expected = sorted(set(keys) - {1, 11})
    start = env.head(identifier)
    run = env.start(identifier, OpKind.COMPACT)
    step_through(run, Phase.CLEANUP)
    assert env.head(identifier) != start
    env.raw_catalog.load_table(identifier).manage_snapshots().rollback_to_snapshot(start).commit()

    _phases, outcome = finish(run)

    second = outcome.groups[1]
    assert second.kind is OutcomeKind.VALIDATION
    assert "live again" in second.reason
    assert [delete.path for delete in env.view(identifier).delete_files] == [global_delete.path]
    assert env.own_keys(identifier) == expected
    env.check_readers(identifier, expected, equality_deletes=True)


def test_without_a_rollback_the_last_group_drops_the_global_delete(env: Env) -> None:
    identifier, keys = fragmented(env, files=2)
    env.delete_keys(identifier, [1, 11], env.unpartitioned_spec(identifier))
    outcome = env.run(identifier, OpKind.COMPACT)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert env.view(identifier).delete_files == ()
    env.check_readers(identifier, sorted(set(keys) - {1, 11}))


def test_assumed_gone_names_the_earlier_files_a_dropped_delete_applied_to(env: Env) -> None:
    identifier, _keys = fragmented(env, files=2)
    global_delete = env.delete_keys(identifier, [1, 11], env.unpartitioned_spec(identifier))
    view = env.view(identifier)
    index = DeleteIndex(view)
    live = LiveFiles.of(view)
    first_day = sorted(file.path for file in view.data_files if file.partition_path == "ts_day=2026-12-01")
    assert assumed_gone(index, live, [global_delete.path], first_day) == frozenset(first_day)
    assert assumed_gone(index, live, [], first_day) == frozenset()
    assert assumed_gone(index, live, [global_delete.path], []) == frozenset()
    assert assumed_gone(index, live, ["some/other/delete"], first_day) == frozenset()


def test_a_delete_under_an_all_void_spec_applies_to_every_partition(env: Env) -> None:
    """Spec review M1, on real metadata: a v1 table whose only partition field was removed
    and that was then upgraded to v2 has the spec ``ts_day: void``."""
    env.raw_catalog.create_table("db.v1", SCHEMA, partition_spec=DAY_SPEC, properties={"format-version": "1"})
    table = env.raw_catalog.load_table("db.v1")
    with table.update_spec() as update:
        update.remove_field("ts_day")
    with env.raw_catalog.load_table("db.v1").transaction() as transaction:
        transaction.upgrade_table_version(2)
    void_spec = env.raw_catalog.load_table("db.v1").spec()
    assert [str(partition_field.transform) for partition_field in void_spec.fields] == ["void"]
    assert compat.spec_is_unpartitioned(void_spec)
    assert not compat.spec_is_unpartitioned(DAY_SPEC)

    env.append_day("db.v1", DAY1, [1, 2, 3])
    env.append_day("db.v1", DAY2, [11, 12])
    env.delete_keys("db.v1", [1, 11], PartitionTarget(void_spec.spec_id, (None,), ""))

    view = env.view("db.v1")
    (delete,) = view.delete_files
    assert delete.partition == (None,)
    assert delete.unpartitioned_spec
    assert DeleteIndex(view).dangling() == ()
    assert env.own_keys("db.v1") == [2, 3, 12]
    outcome = env.run("db.v1", OpKind.DANGLING)
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert env.own_keys("db.v1") == [2, 3, 12]
