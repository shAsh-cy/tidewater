from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from pyiceberg.table.update import (
    RemoveSnapshotsUpdate,
    SetPropertiesUpdate,
    SetSnapshotRefUpdate,
    TableRequirement,
    TableUpdate,
)

from tests.support.catalogs import Script, ScriptedCatalog
from tests.support.env import Env
from tests.support.faults import ScriptedFaults
from tests.support.tables import DAY1, DAY2, arrow_rows, duckdb_scan, keys_of, read_view, rows_on
from tests.support.v3 import empty_v3_state
from tidewater.core.deterministic import SeededIds
from tidewater.core.errors import (
    AmbiguousCommitError,
    PathSafetyError,
    RefusedError,
    RetriesExhaustedError,
    TransientStoreError,
    UsageError,
    ValidationConflictError,
)
from tidewater.core.protocols import Stage, StoreOp, TableState
from tidewater.core.types import CommitResult, FileContent, FileRef, RewriteValidation, SnapshotChange
from tidewater.iceberg import compat
from tidewater.iceberg.committer import (
    Committer,
    MetadataChange,
    RetryPolicy,
    backoff_ms,
    branch_head,
    find_attempt,
)
from tidewater.iceberg.datafile import UNPARTITIONED, PartitionTarget, write_data_file
from tidewater.iceberg.days import day_target
from tidewater.iceberg.delete_index import DeleteIndex
from tidewater.iceberg.metadata import MetadataReader, load_located_view
from tidewater.iceberg.scan import read_data_file
from tidewater.iceberg.snapshot_build import (
    WrittenTally,
    entry_sequence_number,
    has_live_files,
    snapshot_timestamp_ms,
    summary_counts,
)
from tidewater.store.decorators import FaultyStore


def scripted(env: Env, *script: Script, retry: RetryPolicy | None = None) -> tuple[ScriptedCatalog, Committer]:
    catalog = ScriptedCatalog(env.catalog, list(script))
    return catalog, env.new_committer(catalog, retry)


def metadata_files(env: Env, identifier: str) -> set[str]:
    return {
        info.path for info in env.store.list(f"{env.location(identifier)}/metadata/") if info.path.endswith(".avro")
    }


def summary_of(env: Env, identifier: str, snapshot_id: int | None = None) -> dict[str, str]:
    metadata = env.state(identifier).metadata
    snapshot = metadata.snapshot_by_id(snapshot_id) if snapshot_id is not None else metadata.current_snapshot()
    assert snapshot is not None
    return compat.summary_properties(snapshot)


def all_readers(env: Env, identifier: str, *, equality_deletes: bool = False) -> list[int]:
    """Keys read by Tidewater's reader, checked against DuckDB and (without equality deletes) PyIceberg."""
    state = env.state(identifier)
    own = keys_of(read_view(env.store, state, env.view(identifier)))
    assert keys_of(env.read_duckdb(identifier)) == own
    if not equality_deletes:
        assert keys_of(env.read_pyiceberg(identifier)) == own
    return own


def rewrite_change(
    env: Env, identifier: str, group: Sequence[FileRef], *, explicit: bool = True
) -> tuple[SnapshotChange, FileRef]:
    """Read ``group`` at the current snapshot with its deletes and build the replace change."""
    state = env.state(identifier)
    view = env.view(identifier)
    start = state.metadata.current_snapshot()
    assert start is not None
    index = DeleteIndex(view)
    live = [view.data_by_path()[f.path] for f in group]
    batches = [b for f in live for b in read_data_file(env.store, state.metadata.schema(), f, index.deletes_for(f))]
    first = live[0]
    replacement = write_data_file(
        env.store,
        env.new_path(identifier, "data", replace_target(first)),
        state.metadata.schema(),
        batches,
        PartitionTarget(first.spec_id, first.partition, first.partition_path),
        data_sequence_number=start.sequence_number or 0,
    )
    change = SnapshotChange(
        operation="replace",
        add=(replacement,),
        remove=tuple(f.path for f in live),
        explicit_sequence=explicit,
        validation=RewriteValidation(start.snapshot_id, frozenset(f.path for f in live)),
        summary={"tidewater.operation": "compact"},
    )
    return change, replacement


def replace_target(file: FileRef) -> PartitionTarget:
    return PartitionTarget(file.spec_id, file.partition, file.partition_path)


# --- plain commits -----------------------------------------------------------------------


@pytest.mark.parametrize("partitioned", [True, False])
def test_plain_append_is_read_by_every_reader(env: Env, *, partitioned: bool) -> None:
    identifier = env.create_table(partitioned=partitioned)
    target = day_target(DAY1) if partitioned else UNPARTITIONED
    ref = env.data_file(identifier, rows_on(DAY1, range(6)), target)
    env.clock.advance(5_000)
    result = env.committer.commit(
        identifier, SnapshotChange(operation="append", add=(ref,)), run_id="run-9", plan_sha256="feed"
    )
    assert (result.sequence_number, result.attempts, result.resolved_ambiguity) == (1, 1, False)
    assert len(result.written_metadata_paths) == 2
    assert all(env.store.exists(path) for path in result.written_metadata_paths)
    state = env.state(identifier)
    snapshot = state.metadata.current_snapshot()
    assert snapshot is not None
    assert snapshot.snapshot_id == result.snapshot_id
    assert snapshot.parent_snapshot_id is None
    assert snapshot.timestamp_ms == env.clock.now_ms()
    assert snapshot.manifest_list == result.written_metadata_paths[-1]
    assert snapshot.summary is not None
    assert snapshot.summary.operation.value == "append"
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5]
    summary = summary_of(env, identifier)
    assert summary["tidewater.run-id"] == "run-9"
    assert summary["tidewater.plan-sha256"] == "feed"
    assert summary["tidewater.attempt-id"] == result.attempt_id
    assert summary["tidewater.version"] == "0.1.0"
    view = env.view(identifier)
    assert [(f.data_sequence_number, f.added_snapshot_id) for f in view.data_files] == [(1, result.snapshot_id)]


def test_position_delete_commit(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(6)), day_target(DAY1))
    env.append(identifier, rows_on(DAY2, range(6, 9)), day_target(DAY2))
    env.delete_positions(identifier, first, [0, 5])
    assert all_readers(env, identifier) == [1, 2, 3, 4, 6, 7, 8]
    env.delete_positions(identifier, first, [2], referenced=False)
    assert all_readers(env, identifier) == [1, 3, 4, 6, 7, 8]
    summary = summary_of(env, identifier)
    assert summary["added-delete-files"] == "1"
    assert summary["added-position-deletes"] == "1"
    assert summary["total-position-deletes"] == "3"
    assert summary["total-delete-files"] == "2"


def test_equality_delete_commit_applies_only_to_older_data(env: Env) -> None:
    identifier = env.create_table(partitioned=False)
    env.append(identifier, rows_on(DAY1, range(5)))
    env.delete_keys(identifier, [1, 3, 99])
    env.append(identifier, rows_on(DAY1, [3]))
    assert all_readers(env, identifier, equality_deletes=True) == [0, 2, 3, 4]
    assert summary_of(env, identifier)["total-equality-deletes"] == "3"


# --- rewrite semantics -------------------------------------------------------------------


def test_rewrite_keeps_rows_and_drops_applied_position_deletes(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(5, 10)), day_target(DAY1))
    other = env.append(identifier, rows_on(DAY2, range(10, 13)), day_target(DAY2))
    delete = env.delete_positions(identifier, first, [1])
    change, replacement = rewrite_change(env, identifier, [first, second])
    change = replace(
        change,
        remove=(*change.remove, delete.path),
        validation=replace(change.validation, removed_delete_paths=frozenset({delete.path})),  # type: ignore[type-var]
    )
    result = env.commit(identifier, change)
    assert all_readers(env, identifier) == [0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    view = env.view(identifier)
    assert {f.path for f in view.data_files} == {replacement.path, other.path}
    assert view.delete_files == ()
    rewritten = view.data_by_path()[replacement.path]
    assert rewritten.data_sequence_number == 4
    assert rewritten.file_sequence_number == result.sequence_number == 5
    assert rewritten.metrics == replacement.metrics
    summary = summary_of(env, identifier)
    assert (summary["added-data-files"], summary["deleted-data-files"]) == ("1", "2")
    assert (summary["added-records"], summary["deleted-records"]) == ("9", "10")
    assert summary["removed-delete-files"] == "1"
    assert (summary["total-data-files"], summary["total-records"], summary["total-delete-files"]) == ("2", "12", "0")


def test_concurrent_equality_delete_still_applies_to_the_replacement(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(5, 10)), day_target(DAY1))
    change, replacement = rewrite_change(env, identifier, [first, second])
    env.delete_keys(identifier, [2, 7], day_target(DAY1))
    env.append(identifier, rows_on(DAY1, range(20, 22)), day_target(DAY1))
    result = env.commit(identifier, change)
    assert result.attempts == 1
    expected = [0, 1, 3, 4, 5, 6, 8, 9, 20, 21]
    assert all_readers(env, identifier, equality_deletes=True) == expected
    view = env.view(identifier)
    rewritten = view.data_by_path()[replacement.path]
    assert rewritten.data_sequence_number == 2
    (equality,) = view.delete_files
    assert equality.data_sequence_number == 3
    assert DeleteIndex(view).deletes_for(rewritten) == (equality,)


def test_without_the_starting_sequence_number_the_concurrent_delete_would_be_lost(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    change, replacement = rewrite_change(env, identifier, [first], explicit=False)
    env.delete_keys(identifier, [2], day_target(DAY1))
    env.commit(identifier, change)
    view = env.view(identifier)
    assert view.data_by_path()[replacement.path].data_sequence_number == 3
    assert keys_of(read_view(env.store, env.state(identifier), view)) == [0, 1, 2, 3, 4]
    assert keys_of(env.read_duckdb(identifier)) == [0, 1, 2, 3, 4]


def test_entry_sequence_number_rule() -> None:
    ref = FileRef("p", FileContent.DATA, 0, (), "", 1, 1, 4)
    assert entry_sequence_number(ref, explicit_sequence=True) == 4
    assert entry_sequence_number(ref, explicit_sequence=False) is None
    assert entry_sequence_number(replace(ref, data_sequence_number=-1), explicit_sequence=True) is None
    assert entry_sequence_number(replace(ref, data_sequence_number=0), explicit_sequence=True) == 0


def test_conflict_when_a_concurrent_commit_removed_a_group_file(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(5, 10)), day_target(DAY1))
    change, replacement = rewrite_change(env, identifier, [first, second])
    removal = env.commit(identifier, SnapshotChange(operation="delete", remove=(second.path,)))
    before = metadata_files(env, identifier)
    with pytest.raises(ValidationConflictError) as raised:
        env.commit(identifier, change)
    assert raised.value.conflicting_snapshot_id == removal.snapshot_id
    assert raised.value.paths == (second.path,)
    assert metadata_files(env, identifier) == before
    assert env.store.exists(replacement.path)
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4]
    with pytest.raises(ValidationConflictError):
        env.committer.validate(identifier, change)


@pytest.mark.parametrize("referenced", [True, False])
def test_conflict_when_a_concurrent_position_delete_targets_a_group_file(env: Env, *, referenced: bool) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    change, _replacement = rewrite_change(env, identifier, [first])
    delete = env.delete_positions(identifier, first, [3], referenced=referenced)
    delete_snapshot = env.state(identifier).metadata.current_snapshot_id
    with pytest.raises(ValidationConflictError) as raised:
        env.commit(identifier, change)
    assert raised.value.conflicting_snapshot_id == delete_snapshot
    assert raised.value.paths == (first.path,)
    assert delete.path in str(raised.value)
    assert all_readers(env, identifier) == [0, 1, 2, 4]


def test_new_position_deletes_can_be_ignored_when_the_change_says_so(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    change, _replacement = rewrite_change(env, identifier, [first])
    env.delete_positions(identifier, first, [3])
    relaxed = replace(change, validation=replace(change.validation, check_new_deletes=False))  # type: ignore[type-var]
    env.committer.validate(identifier, relaxed)
    with pytest.raises(ValidationConflictError):
        env.committer.validate(identifier, change)


def test_no_conflict_for_position_deletes_on_other_files(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    neighbour = env.append(identifier, rows_on(DAY1, range(5, 10)), day_target(DAY1))
    elsewhere = env.append(identifier, rows_on(DAY2, range(10, 15)), day_target(DAY2))
    change, _replacement = rewrite_change(env, identifier, [first])
    env.delete_positions(identifier, neighbour, [0])
    env.delete_positions(identifier, neighbour, [1], referenced=False)
    env.delete_positions(identifier, elsewhere, [0], referenced=False)
    env.commit(identifier, change)
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 7, 8, 9, 11, 12, 13, 14]


def test_unreferenced_position_delete_outside_the_bounds_is_not_read(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    neighbour = env.append(identifier, rows_on(DAY1, range(5, 10)), day_target(DAY1))
    change, _replacement = rewrite_change(env, identifier, [first])
    delete = env.delete_positions(identifier, neighbour, [1], referenced=False)
    env.meter.records.clear()
    env.committer.validate(identifier, change)
    assert delete.path not in {path for _op, path, *_ in env.meter.records}


def test_validation_fails_when_the_starting_snapshot_is_gone(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    change, _replacement = rewrite_change(env, identifier, [first])
    gone = replace(change, validation=replace(change.validation, starting_snapshot_id=4242))  # type: ignore[type-var]
    with pytest.raises(ValidationConflictError):
        env.commit(identifier, gone)
    on_new_branch = replace(change, branch="fresh")
    with pytest.raises(ValidationConflictError, match="no snapshot"):
        env.commit(identifier, on_new_branch)


def test_validate_without_validation_inputs_does_nothing_and_writes_nothing(env: Env) -> None:
    identifier = env.create_table()
    ref = env.data_file(identifier, rows_on(DAY1, range(2)), day_target(DAY1))
    env.meter.records.clear()
    env.committer.validate(identifier, SnapshotChange(operation="append", add=(ref,)))
    assert env.meter.count(StoreOp.PUT) == 0


def test_removing_a_path_that_is_not_live_is_a_validation_conflict(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    before = metadata_files(env, identifier)
    ghost = f"{env.location(identifier)}/data/ghost.parquet"
    with pytest.raises(ValidationConflictError) as raised:
        env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path, ghost)))
    assert raised.value.paths == (ghost,)
    assert metadata_files(env, identifier) == before
    env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))
    with pytest.raises(ValidationConflictError):
        env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))


# --- conflicts and retries ---------------------------------------------------------------


def test_definite_conflict_is_retried_on_the_new_head(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))

    def concurrent_append() -> None:
        env.append(identifier, rows_on(DAY2, range(10, 12)), day_target(DAY2))

    catalog, committer = scripted(env, concurrent_append)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    before = metadata_files(env, identifier)
    started = env.clock.now_ms()
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert (result.attempts, catalog.commit_calls, result.sequence_number) == (2, 2, 3)
    assert env.clock.now_ms() - started >= 1_100
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5, 10, 11]
    new_files = metadata_files(env, identifier) - before
    assert len(new_files) == 4
    assert set(result.written_metadata_paths) <= new_files
    state = env.state(identifier)
    referenced = {s.manifest_list for s in state.metadata.snapshots} | {m.path for m in env.view(identifier).manifests}
    assert new_files <= referenced
    assert summary_of(env, identifier)["total-data-files"] == "3"


def test_validation_runs_again_on_the_retry(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    change, _replacement = rewrite_change(env, identifier, [first])

    def concurrent_delete() -> None:
        env.delete_positions(identifier, first, [4])

    catalog, committer = scripted(env, concurrent_delete)
    before = metadata_files(env, identifier)
    with pytest.raises(ValidationConflictError) as raised:
        committer.commit(identifier, change, run_id="r")
    assert raised.value.paths == (first.path,)
    assert catalog.commit_calls == 1
    assert len(metadata_files(env, identifier) - before) == 2
    assert all_readers(env, identifier) == [0, 1, 2, 3]


def test_a_retry_keeps_an_equality_delete_that_landed_between_the_attempts(env: Env) -> None:
    """An equality delete applies by sequence number, so it needs no conflict: the retry
    commits, and the replacement file keeps the sequence number that leaves it under the
    delete. A retry that built on the first attempt's view would bring the row back."""
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    change, replacement = rewrite_change(env, identifier, [first])

    def concurrent_delete() -> None:
        env.delete_keys(identifier, [3], day_target(DAY1))

    catalog, committer = scripted(env, concurrent_delete)
    result = committer.commit(identifier, change, run_id="r")

    assert (result.attempts, catalog.commit_calls) == (2, 2)
    view = env.view(identifier)
    assert [file.path for file in view.data_files] == [replacement.path]
    assert len(view.delete_files) == 1
    assert view.data_files[0].data_sequence_number < view.delete_files[0].data_sequence_number
    assert all_readers(env, identifier, equality_deletes=True) == [0, 1, 2, 4]


def test_retry_rebuilds_manifests_on_the_new_head(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(5, 10)), day_target(DAY1))
    change, _replacement = rewrite_change(env, identifier, [first])

    def concurrent_removal() -> None:
        env.commit(identifier, SnapshotChange(operation="delete", remove=(second.path,)))

    _catalog, committer = scripted(env, concurrent_removal)
    result = committer.commit(identifier, change, run_id="r")
    assert result.attempts == 2
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4]
    assert summary_of(env, identifier)["total-data-files"] == "1"


def test_retries_are_bounded_and_failed_attempts_leave_nothing_behind(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    catalog, committer = scripted(env, *["conflict"] * 10)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    before = metadata_files(env, identifier)
    with pytest.raises(RetriesExhaustedError, match="5 attempts"):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert catalog.commit_calls == 5
    assert metadata_files(env, identifier) == before
    assert all_readers(env, identifier) == [0, 1, 2]


def test_total_timeout_stops_the_retries(env: Env) -> None:
    identifier = env.create_table()
    policy = RetryPolicy(max_retries=50, min_wait_ms=100, max_wait_ms=400, total_timeout_ms=1_000)
    catalog, committer = scripted(env, *["conflict"] * 60, retry=policy)
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    started = env.clock.now_ms()
    with pytest.raises(RetriesExhaustedError, match="total timeout"):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert 1 < catalog.commit_calls < 12
    assert env.clock.now_ms() - started <= 1_000


def test_no_retries_policy_fails_on_the_first_conflict(env: Env) -> None:
    identifier = env.create_table()
    catalog, committer = scripted(env, "conflict", retry=RetryPolicy(max_retries=0))
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    with pytest.raises(RetriesExhaustedError):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert catalog.commit_calls == 1


def test_backoff_is_exponential_bounded_and_jittered() -> None:
    policy = RetryPolicy()
    assert [backoff_ms(policy, n, 0.0) for n in (1, 2, 3, 8, 30)] == [100, 100, 100, 100, 100]
    assert [backoff_ms(policy, n, 0.999999) for n in (1, 2, 3, 4)] == [100, 199, 399, 799]
    assert backoff_ms(policy, 8, 0.999999) == 9_999
    assert backoff_ms(policy, 30, 0.999999) == 9_999
    assert backoff_ms(policy, 3, 0.5) == 250
    assert backoff_ms(RetryPolicy(min_wait_ms=500, max_wait_ms=200), 3, 0.9) == 500


def test_stale_sequence_number_from_another_branch_is_retried(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))

    def commit_to_side_branch() -> None:
        side = env.data_file(identifier, rows_on(DAY2, [50]), day_target(DAY2))
        env.commit(identifier, SnapshotChange(operation="append", add=(side,), branch="side"))

    _catalog, committer = scripted(env, commit_to_side_branch)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert (result.attempts, result.sequence_number) == (2, 3)
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4]


# --- ambiguous outcomes ------------------------------------------------------------------


def test_ambiguous_commit_that_landed_reports_success_and_deletes_nothing(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    catalog, committer = scripted(env, "ambiguous-landed")
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    before = metadata_files(env, identifier)
    env.meter.records.clear()
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert (result.attempts, result.resolved_ambiguity, catalog.commit_calls) == (1, True, 1)
    assert env.meter.count(StoreOp.DELETE) == 0
    assert all(env.store.exists(path) for path in result.written_metadata_paths)
    assert metadata_files(env, identifier) - before == set(result.written_metadata_paths)
    state = env.state(identifier)
    assert state.metadata.current_snapshot_id == result.snapshot_id
    assert result.sequence_number == 2
    assert len(state.metadata.snapshots) == 2
    assert summary_of(env, identifier)["tidewater.attempt-id"] == result.attempt_id
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5]


def test_ambiguous_commit_that_did_not_land_is_retried_without_deleting(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    catalog, committer = scripted(env, "ambiguous-lost")
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    before = metadata_files(env, identifier)
    env.meter.records.clear()
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert (result.attempts, result.resolved_ambiguity, catalog.commit_calls) == (2, False, 2)
    assert env.meter.count(StoreOp.DELETE) == 0
    new_files = metadata_files(env, identifier) - before
    assert len(new_files) == 4
    assert set(result.written_metadata_paths) < new_files
    assert len(env.state(identifier).metadata.snapshots) == 2
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5]


def test_ambiguous_commit_that_lands_late_is_found_before_the_retry_commits(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    catalog, committer = scripted(env, "ambiguous-late")
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert (result.attempts, result.resolved_ambiguity, catalog.commit_calls) == (2, True, 1)
    assert len(env.state(identifier).metadata.snapshots) == 2
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5]


def test_ambiguous_then_conflict_never_deletes_the_ambiguous_attempt(env: Env) -> None:
    identifier = env.create_table()
    catalog, committer = scripted(env, "ambiguous-lost", "conflict")
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    before = metadata_files(env, identifier)
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert (result.attempts, catalog.commit_calls) == (3, 3)
    left = metadata_files(env, identifier) - before
    assert len(left) == 4
    assert all_readers(env, identifier) == [0, 1, 2]


def test_reload_failure_after_an_ambiguous_commit_is_ambiguous(env: Env) -> None:
    identifier = env.create_table()
    catalog, committer = scripted(env, "ambiguous-landed")
    catalog.load_faults = [None, ConnectionError("catalog down")]
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    env.meter.records.clear()
    with pytest.raises(AmbiguousCommitError, match="cannot reload"):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert env.meter.count(StoreOp.DELETE) == 0
    assert all_readers(env, identifier) == [0, 1, 2]


def test_unresolved_ambiguity_at_the_end_of_the_budget_stays_ambiguous(env: Env) -> None:
    identifier = env.create_table()
    catalog, committer = scripted(env, *["ambiguous-lost"] * 10)
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    env.meter.records.clear()
    with pytest.raises(AmbiguousCommitError, match="may still land"):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert catalog.commit_calls == 5
    assert env.meter.count(StoreOp.DELETE) == 0
    assert len(metadata_files(env, identifier)) == 10


def held_then(env: Env, store: FaultyStore | None = None) -> tuple[ScriptedCatalog, Committer]:
    catalog = ScriptedCatalog(env.catalog, ["ambiguous-held"])
    return catalog, env.new_committer(catalog, store=store)


@dataclass
class FailSecondManifestPut:
    """A fault policy: the first attempt's manifest is stored, the next attempt's is not."""

    puts: int = 0

    def before(self, op: StoreOp, path: str) -> None:
        if op is StoreOp.PUT and path.endswith("-m0.avro"):
            self.puts += 1
            if self.puts == 2:
                raise TransientStoreError("reset")


def test_a_store_error_after_an_ambiguous_attempt_is_ambiguous_and_the_late_commit_reads(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    catalog, committer = held_then(env, FaultyStore(env.store, FailSecondManifestPut()))
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    before = metadata_files(env, identifier)
    with pytest.raises(AmbiguousCommitError, match="may still land") as raised:
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert isinstance(raised.value.__cause__, TransientStoreError)
    first_attempt = metadata_files(env, identifier) - before
    assert len(first_attempt) == 2
    catalog.deliver()
    assert all(env.store.exists(path) for path in first_attempt)
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5]


def test_a_refusal_after_an_ambiguous_attempt_is_ambiguous(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    catalog, committer = held_then(env)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    before = metadata_files(env, identifier)
    elsewhere = SetPropertiesUpdate(updates={"write.metadata.path": f"file://{env.root}/elsewhere"})
    catalog.script.append(lambda: None)
    catalog._late.append((3, lambda: env.catalog.commit(identifier, (), (elsewhere,))))
    with pytest.raises(AmbiguousCommitError, match="PathSafetyError") as raised:
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert isinstance(raised.value.__cause__, PathSafetyError)
    assert catalog.commit_calls == 1
    first_attempt = metadata_files(env, identifier) - before
    assert len(first_attempt) == 2
    catalog.deliver()
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4, 5]


def test_a_format_refusal_after_an_ambiguous_attempt_is_ambiguous(env: Env) -> None:
    identifier = env.create_table()
    catalog, committer = held_then(env)
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    v3 = empty_v3_state(env.location(identifier))

    @dataclass
    class BecomesV3:
        inner: ScriptedCatalog

        def load(self, name: str) -> TableState:
            state = self.inner.load(name)
            return state if self.inner.load_calls < 3 else replace(v3, identifier=name)

        def commit(
            self, name: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
        ) -> TableState:
            return self.inner.commit(name, requirements, updates)

        def table_locations(self) -> Mapping[str, str]:
            return self.inner.table_locations()

    committer = env.new_committer(BecomesV3(catalog))
    with pytest.raises(AmbiguousCommitError, match="RefusedError") as raised:
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert isinstance(raised.value.__cause__, RefusedError)


def test_errors_without_an_ambiguous_attempt_keep_their_type(env: Env) -> None:
    identifier = env.create_table()
    catalog, committer = scripted(env, "conflict")
    elsewhere = SetPropertiesUpdate(updates={"write.metadata.path": f"file://{env.root}/elsewhere"})
    catalog._late.append((2, lambda: env.catalog.commit(identifier, (), (elsewhere,))))
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    with pytest.raises(PathSafetyError):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")


def test_find_attempt_searches_every_snapshot(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    side = env.data_file(identifier, rows_on(DAY2, [50]), day_target(DAY2))
    on_side = env.commit(identifier, SnapshotChange(operation="append", add=(side,), branch="side"))
    state = env.state(identifier)
    found = find_attempt(state, ["nope", on_side.attempt_id])
    assert found is not None
    assert found.snapshot_id == on_side.snapshot_id
    assert find_attempt(state, ["nope"]) is None
    assert find_attempt(state, []) is None


# --- refusals ----------------------------------------------------------------------------


@dataclass
class FixedCatalog:
    state: TableState

    def load(self, identifier: str) -> TableState:
        return self.state

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        raise AssertionError("a refused change must not reach the catalog")

    def table_locations(self) -> Mapping[str, str]:
        return {self.state.identifier: self.state.metadata.location}


def test_format_v3_is_refused(env: Env) -> None:
    location = f"file://{env.root}/warehouse/db/v3"
    committer = env.new_committer(FixedCatalog(empty_v3_state(location)))
    ref = FileRef(f"{location}/data/a.parquet", FileContent.DATA, 0, (), "", 1, 1, -1)
    env.meter.records.clear()
    with pytest.raises(RefusedError, match="format v3"):
        committer.commit("db.v3", SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert env.meter.count(StoreOp.PUT) == 0


def test_format_v1_is_refused(env: Env) -> None:
    identifier = env.create_table("v1", partitioned=False, format_version=1)
    ref = env.data_file(identifier, rows_on(DAY1, range(2)))
    with pytest.raises(RefusedError, match="format v1"):
        env.commit(identifier, SnapshotChange(operation="append", add=(ref,)))


def test_paths_outside_the_table_are_refused_before_anything_is_written(env: Env) -> None:
    identifier = env.create_table()
    other = env.create_table("other")
    first = env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    foreign = env.data_file(other, rows_on(DAY1, range(2)), day_target(DAY1))
    location = env.location(identifier)
    before = metadata_files(env, identifier)
    env.meter.records.clear()
    bad_changes = [
        SnapshotChange(operation="append", add=(foreign,)),
        SnapshotChange(operation="append", add=(replace(first, path=f"{location}/data/../../other/x.parquet"),)),
        SnapshotChange(operation="append", add=(replace(first, path="s3://bucket/t/x.parquet"),)),
        SnapshotChange(operation="delete", remove=(foreign.path,)),
        SnapshotChange(operation="delete", remove=(f"{location}1/data/x.parquet",)),
    ]
    for change in bad_changes:
        with pytest.raises(PathSafetyError):
            env.commit(identifier, change)
    assert env.meter.count(StoreOp.PUT) == 0
    assert metadata_files(env, identifier) == before


def test_metadata_directory_outside_the_table_is_refused(env: Env) -> None:
    identifier = env.create_table()
    env.catalog.commit(
        identifier, (), (SetPropertiesUpdate(updates={"write.metadata.path": f"file://{env.root}/elsewhere"}),)
    )
    ref = env.data_file(identifier, rows_on(DAY1, range(2)), day_target(DAY1))
    with pytest.raises(PathSafetyError):
        env.commit(identifier, SnapshotChange(operation="append", add=(ref,)))
    assert list((env.root / "elsewhere").rglob("*.avro")) == []


def test_malformed_changes_are_usage_errors_and_leave_nothing_behind(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    before = metadata_files(env, identifier)
    bad_changes = [
        SnapshotChange(operation="append", add=(ref, ref)),
        SnapshotChange(operation="overwrite", add=(ref,), remove=(ref.path,)),
        SnapshotChange(operation="compact", add=(ref,)),
        SnapshotChange(operation="append", add=(replace(ref, data_sequence_number=99),), explicit_sequence=True),
        SnapshotChange(operation="append", add=(replace(ref, spec_id=9),)),
        SnapshotChange(operation="delete", add=(replace(ref, content=FileContent.DELETION_VECTOR),)),
    ]
    for change in bad_changes:
        with pytest.raises((UsageError, RefusedError)):
            env.commit(identifier, change)
    assert metadata_files(env, identifier) == before
    assert all_readers(env, identifier) == [0, 1, 2]
    assert first.path in {f.path for f in env.view(identifier).data_files}


def test_commit_to_a_tag_is_a_usage_error(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    head = env.state(identifier).metadata.current_snapshot_id
    tag = SetSnapshotRefUpdate.model_validate({"ref-name": "v1", "type": "tag", "snapshot-id": head})
    env.catalog.commit(identifier, (), (tag,))
    ref = env.data_file(identifier, rows_on(DAY1, [9]), day_target(DAY1))
    with pytest.raises(UsageError, match="tag"):
        env.commit(identifier, SnapshotChange(operation="append", add=(ref,), branch="v1"))


def test_store_failure_while_building_cleans_up_and_raises(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    faults = ScriptedFaults()
    faulty = FaultyStore(env.store, faults)
    committer = env.new_committer(store=faulty)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    before = metadata_files(env, identifier)
    faults.fail_next(StoreOp.PUT, "/snap-", TransientStoreError("injected"))
    with pytest.raises(TransientStoreError):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert metadata_files(env, identifier) == before
    faults.fail_next(StoreOp.PUT, "/snap-", TransientStoreError("injected"))
    faults.fail_next(StoreOp.DELETE, "-m0.avro", TransientStoreError("injected"))
    with pytest.raises(TransientStoreError):
        committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert len(metadata_files(env, identifier) - before) == 1


# --- manifests, summary, branches --------------------------------------------------------


def test_untouched_manifests_are_carried_and_touched_ones_rewritten(env: Env) -> None:
    identifier = env.create_table()
    first = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    second = env.data_file(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    together = env.commit(identifier, SnapshotChange(operation="append", add=(first, second)))
    env.append(identifier, rows_on(DAY2, range(6, 9)), day_target(DAY2))
    before = env.view(identifier)
    shared_manifest, untouched_manifest = before.manifests
    result = env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))
    after = env.view(identifier)
    assert untouched_manifest in after.manifests
    assert shared_manifest.path not in {m.path for m in after.manifests}
    (rewritten,) = [m for m in after.manifests if m.path != untouched_manifest.path]
    assert (rewritten.added_files, rewritten.existing_files, rewritten.deleted_files) == (0, 1, 1)
    assert rewritten.added_snapshot_id == result.snapshot_id
    assert (rewritten.sequence_number, rewritten.min_sequence_number) == (3, 1)
    survivor = after.data_by_path()[second.path]
    assert (survivor.data_sequence_number, survivor.file_sequence_number) == (1, 1)
    assert survivor.added_snapshot_id == together.snapshot_id
    state = env.state(identifier)
    snapshot = state.metadata.current_snapshot()
    assert snapshot is not None
    reader = MetadataReader(state.metadata, env.store)
    (rewritten_file,) = [m for m in reader.manifest_list(snapshot) if m.manifest_path == rewritten.path]
    statuses = sorted(
        (e.data_file.file_path, int(e.status), e.snapshot_id, e.sequence_number) for e in reader.entries(rewritten_file)
    )
    assert statuses == sorted([(first.path, 2, result.snapshot_id, 1), (second.path, 0, together.snapshot_id, 1)])
    assert all_readers(env, identifier) == [3, 4, 5, 6, 7, 8]


def test_manifests_without_live_files_are_dropped_from_later_snapshots(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))
    assert [(m.existing_files, m.deleted_files) for m in env.view(identifier).manifests] == [(0, 1)]
    env.append(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    assert [(m.added_files, m.deleted_files) for m in env.view(identifier).manifests] == [(1, 0)]
    assert all_readers(env, identifier) == [3, 4]


def test_has_live_files_rule(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    state = env.state(identifier)
    snapshot = state.metadata.current_snapshot()
    assert snapshot is not None
    (manifest,) = MetadataReader(state.metadata, env.store).manifest_list(snapshot)
    assert has_live_files(manifest)


def test_delete_manifests_are_rewritten_when_a_delete_file_is_removed(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(4)), day_target(DAY1))
    target = day_target(DAY1)
    keep = env.position_delete_file(identifier, {first.path: [0]}, target, referenced=first.path)
    drop = env.position_delete_file(identifier, {first.path: [1]}, target, referenced=first.path)
    env.commit(identifier, SnapshotChange(operation="delete", add=(keep, drop)))
    env.meter.records.clear()
    change = SnapshotChange(
        operation="delete",
        remove=(drop.path,),
        validation=RewriteValidation(
            env.state(identifier).metadata.current_snapshot_id or 0, frozenset(), frozenset({drop.path})
        ),
    )
    env.commit(identifier, change)
    view = env.view(identifier)
    assert [f.path for f in view.delete_files] == [keep.path]
    assert view.delete_files[0].referenced_data_file == first.path
    assert view.delete_files[0].data_sequence_number == 2
    assert all_readers(env, identifier) == [1, 2, 3]
    summary = summary_of(env, identifier)
    assert summary["removed-delete-files"] == "1"
    assert summary["removed-position-deletes"] == "1"
    assert "deleted-data-files" not in summary
    assert summary["total-position-deletes"] == "1"


def test_removing_known_delete_files_does_not_read_data_manifests(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(4)), day_target(DAY1))
    delete = env.delete_positions(identifier, first, [0])
    view = env.view(identifier)
    data_manifests = {m.path for m in view.manifests if m.content == "data"}
    start = view.snapshot_id
    assert start is not None
    env.meter.records.clear()
    env.commit(
        identifier,
        SnapshotChange(
            operation="delete",
            remove=(delete.path,),
            validation=RewriteValidation(start, frozenset(), frozenset({delete.path})),
        ),
    )
    fetched = {path for op, path, *_ in env.meter.records if op is StoreOp.GET}
    assert fetched.isdisjoint(data_manifests)
    assert all_readers(env, identifier) == [0, 1, 2, 3]


def test_summary_counts_come_from_the_entries_written(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(4)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(4, 10)), day_target(DAY1))
    position = env.delete_positions(identifier, first, [0, 1])
    equality = env.delete_keys(identifier, [9], day_target(DAY1))
    added_data = env.data_file(identifier, rows_on(DAY1, range(20, 23)), day_target(DAY1))
    added_equality = env.equality_delete_file(identifier, [5, 6], day_target(DAY1))
    change = SnapshotChange(
        operation="overwrite",
        add=(added_data, added_equality),
        remove=(first.path, position.path, first.path, equality.path),
        summary={"tidewater.operation": "compact", "custom": "kept"},
    )
    env.commit(identifier, change)
    summary = summary_of(env, identifier)
    expected = {
        "added-data-files": "1",
        "deleted-data-files": "1",
        "added-records": "3",
        "deleted-records": "4",
        "added-delete-files": "1",
        "removed-delete-files": "2",
        "added-equality-delete-files": "1",
        "removed-equality-delete-files": "1",
        "removed-position-delete-files": "1",
        "added-equality-deletes": "2",
        "removed-equality-deletes": "1",
        "removed-position-deletes": "2",
        "added-files-size": str(added_data.size_bytes + added_equality.size_bytes),
        "removed-files-size": str(first.size_bytes + position.size_bytes + equality.size_bytes),
        "total-data-files": "2",
        "total-delete-files": "1",
        "total-records": "9",
        "total-files-size": str(second.size_bytes + added_data.size_bytes + added_equality.size_bytes),
        "total-position-deletes": "0",
        "total-equality-deletes": "2",
        "custom": "kept",
        "tidewater.operation": "compact",
    }
    assert {key: summary[key] for key in expected} == expected
    assert "added-position-deletes" not in summary
    view = env.view(identifier)
    assert int(summary["total-data-files"]) == len(view.data_files)
    assert int(summary["total-delete-files"]) == len(view.delete_files)
    assert int(summary["total-records"]) == sum(f.record_count for f in view.data_files)


def test_summary_counts_unit() -> None:
    tally = WrittenTally(
        added_data_files=2, added_records=10, added_files_size=100, deleted_data_files=1, deleted_records=4
    )
    first = summary_counts(tally, None, has_parent=False)
    assert first["total-data-files"] == "1"
    assert first["total-records"] == "6"
    assert first["total-delete-files"] == "0"
    assert "added-delete-files" not in first
    parent = {"total-data-files": "5", "total-records": "garbage"}
    later = summary_counts(tally, parent, has_parent=True)
    assert later["total-data-files"] == "6"
    assert "total-records" not in later
    assert "total-files-size" not in later
    assert "total-files-size" not in summary_counts(tally, None, has_parent=True)


def test_totals_are_left_out_when_the_parent_has_none(env: Env) -> None:
    identifier = env.create_table(partitioned=False)
    table = env.raw_catalog.load_table(identifier)
    table.append(arrow_rows(rows_on(DAY1, range(3))).cast(table.schema().as_arrow()))
    env.append(identifier, rows_on(DAY1, range(3, 5)))
    summary = summary_of(env, identifier)
    assert summary["total-data-files"] == "2"
    assert summary["total-records"] == "5"
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4]


def test_snapshot_timestamps_always_increase(env: Env) -> None:
    identifier = env.create_table()
    first = env.data_file(identifier, rows_on(DAY1, range(2)), day_target(DAY1))
    second = env.data_file(identifier, rows_on(DAY1, range(2, 4)), day_target(DAY1))
    env.committer.commit(identifier, SnapshotChange(operation="append", add=(first,)), run_id="r")
    env.committer.commit(identifier, SnapshotChange(operation="append", add=(second,)), run_id="r")
    snapshots = env.state(identifier).metadata.snapshots
    assert [s.timestamp_ms for s in snapshots] == [env.clock.now_ms(), env.clock.now_ms() + 1]
    assert snapshot_timestamp_ms(50, None) == 50
    assert snapshot_timestamp_ms(500, snapshots[0]) == snapshots[0].timestamp_ms + 1


def test_commits_to_a_new_branch_and_keeps_ref_retention(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    side = env.data_file(identifier, rows_on(DAY2, [50, 51]), day_target(DAY2))
    first = env.commit(identifier, SnapshotChange(operation="append", add=(side,), branch="side"))
    state = env.state(identifier)
    assert state.metadata.refs["side"].snapshot_id == first.snapshot_id
    assert branch_head(state, "nope") is None
    snapshot = state.metadata.snapshot_by_id(first.snapshot_id)
    assert snapshot is not None
    assert snapshot.parent_snapshot_id is None
    retention = SetSnapshotRefUpdate.model_validate(
        {
            "ref-name": "side",
            "type": "branch",
            "snapshot-id": first.snapshot_id,
            "min-snapshots-to-keep": 7,
            "max-snapshot-age-ms": 1234,
            "max-ref-age-ms": 99999,
        }
    )
    env.catalog.commit(identifier, (), (retention,))
    more = env.data_file(identifier, rows_on(DAY2, [52]), day_target(DAY2))
    second = env.commit(identifier, SnapshotChange(operation="append", add=(more,), branch="side"))
    ref = env.state(identifier).metadata.refs["side"]
    assert ref.snapshot_id == second.snapshot_id
    assert (ref.min_snapshots_to_keep, ref.max_snapshot_age_ms, ref.max_ref_age_ms) == (7, 1234, 99999)
    assert keys_of(read_view(env.store, env.state(identifier), env.view(identifier, ref="side"))) == [50, 51, 52]
    assert all_readers(env, identifier) == [0, 1, 2]
    assert summary_of(env, identifier, second.snapshot_id)["total-data-files"] == "2"


def test_storage_and_catalog_work_are_metered_by_stage(env: Env) -> None:
    identifier = env.create_table()
    ref = env.data_file(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    env.meter.records.clear()
    env.meter.scopes.clear()
    env.commit(identifier, SnapshotChange(operation="append", add=(ref,), summary={"tidewater.operation": "compact"}))
    assert env.meter.scopes == [("compact", Stage.MANIFEST), ("compact", Stage.COMMIT)]
    avro_puts = [
        (operation, stage)
        for op, path, _n, operation, stage in env.meter.records
        if op is StoreOp.PUT and path.endswith(".avro")
    ]
    assert avro_puts == [("compact", Stage.MANIFEST), ("compact", Stage.MANIFEST)]
    json_puts = [
        (operation, stage)
        for op, path, _n, operation, stage in env.meter.records
        if op is StoreOp.PUT and path.endswith(".json")
    ]
    assert json_puts == [("compact", Stage.COMMIT)]
    env.meter.scopes.clear()
    more = env.data_file(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    env.commit(identifier, SnapshotChange(operation="append", add=(more,)))
    assert env.meter.scopes == [("append", Stage.MANIFEST), ("append", Stage.COMMIT)]


def test_snapshot_id_collisions_are_redrawn(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    current = env.state(identifier).metadata.current_snapshot_id
    assert current is not None
    taken: int = current

    class RepeatingIds(SeededIds):
        def __init__(self) -> None:
            super().__init__(99)
            self.served = 0

        def snapshot_id(self) -> int:
            self.served += 1
            return taken if self.served == 1 else super().snapshot_id()

    ids = RepeatingIds()
    committer = Committer(env.catalog, env.store, env.clock, ids, env.meter)
    ref = env.data_file(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    result = committer.commit(identifier, SnapshotChange(operation="append", add=(ref,)), run_id="r")
    assert ids.served == 2
    assert result.snapshot_id != taken


# --- determinism -------------------------------------------------------------------------


def run_sequence(root: Path) -> tuple[list[CommitResult], dict[str, bytes], list[int]]:
    shutil.rmtree(root, ignore_errors=True)
    env = Env(root, seed=42)
    identifier = env.create_table()
    results: list[CommitResult] = []
    first = env.data_file(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    second = env.data_file(identifier, rows_on(DAY2, range(5, 9)), day_target(DAY2))
    results.append(env.commit(identifier, SnapshotChange(operation="append", add=(first, second))))
    delete = env.position_delete_file(identifier, {first.path: [1]}, day_target(DAY1), referenced=first.path)
    results.append(env.commit(identifier, SnapshotChange(operation="delete", add=(delete,))))
    change, _replacement = rewrite_change(env, identifier, [first])
    catalog, committer = scripted(env, "conflict", "ambiguous-lost")
    results.append(env.commit(identifier, replace(change, remove=(first.path, delete.path)), committer))
    assert catalog.commit_calls == 3
    files = {
        info.path: env.store.get(info.path)
        for info in env.store.list(f"{env.location(identifier)}/metadata/")
        if info.path.endswith(".avro")
    }
    return results, files, keys_of(duckdb_scan(env.state(identifier).metadata_location))


def test_same_seed_gives_byte_identical_manifests_and_paths(tmp_path: Path) -> None:
    root = tmp_path / "fixed"
    first_results, first_files, first_keys = run_sequence(root)
    second_results, second_files, second_keys = run_sequence(root)
    assert first_results == second_results
    assert [r.written_metadata_paths for r in first_results] == [r.written_metadata_paths for r in second_results]
    assert sorted(first_files) == sorted(second_files)
    assert first_files == second_files
    assert len(first_files) >= 7
    assert first_keys == second_keys == [0, 2, 3, 4, 5, 6, 7, 8]


# --- metadata-only commits ---------------------------------------------------------------


def expire(snapshot_id: int) -> Callable[[TableState], MetadataChange | None]:
    def build(state: TableState) -> MetadataChange | None:
        if state.metadata.snapshot_by_id(snapshot_id) is None:
            return None
        return (), (RemoveSnapshotsUpdate.model_validate({"snapshot-ids": [snapshot_id]}),)

    return build


def two_snapshots(env: Env) -> tuple[str, int]:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    oldest = env.state(identifier).metadata.current_snapshot_id
    assert oldest is not None
    env.append(identifier, rows_on(DAY1, range(3, 5)), day_target(DAY1))
    return identifier, oldest


def test_commit_metadata_commits_and_reports_nothing_to_do(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    env.meter.scopes.clear()
    result = env.committer.commit_metadata(identifier, expire(oldest), operation="expire")
    assert (result.attempts, result.committed, result.resolved_ambiguity) == (1, True, False)
    assert result.state.metadata.snapshot_by_id(oldest) is None
    assert env.meter.scopes == [("expire", Stage.MANIFEST), ("expire", Stage.COMMIT)]
    again = env.committer.commit_metadata(identifier, expire(oldest))
    assert (again.attempts, again.committed) == (1, False)
    assert all_readers(env, identifier) == [0, 1, 2, 3, 4]


def test_commit_metadata_retries_conflicts_with_a_fresh_build(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    seen: list[str] = []

    def build(state: TableState) -> MetadataChange | None:
        seen.append(state.metadata_location)
        return expire(oldest)(state)

    def concurrent_append() -> None:
        env.append(identifier, rows_on(DAY2, [9]), day_target(DAY2))

    catalog, committer = scripted(env, "conflict", concurrent_append)
    result = committer.commit_metadata(identifier, build)
    assert (result.attempts, result.committed, catalog.commit_calls) == (2, True, 2)
    assert len(seen) == 2
    exhausted_catalog, exhausted = scripted(env, *["conflict"] * 9)
    with pytest.raises(RetriesExhaustedError):
        exhausted.commit_metadata(identifier, lambda _state: ((), (SetPropertiesUpdate(updates={"a": "b"}),)))
    assert exhausted_catalog.commit_calls == 5


def test_commit_metadata_resolves_ambiguity_by_asking_the_builder(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    catalog, committer = scripted(env, "ambiguous-landed")
    result = committer.commit_metadata(identifier, expire(oldest))
    assert (result.attempts, result.committed, result.resolved_ambiguity, catalog.commit_calls) == (1, True, True, 1)
    assert result.state.metadata.snapshot_by_id(oldest) is None


def test_commit_metadata_retries_a_lost_ambiguous_commit(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    catalog, committer = scripted(env, "ambiguous-lost")
    result = committer.commit_metadata(identifier, expire(oldest))
    assert (result.attempts, result.committed, catalog.commit_calls) == (2, True, 2)
    assert env.state(identifier).metadata.snapshot_by_id(oldest) is None


def test_commit_metadata_late_landing_is_seen_on_the_next_load(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    catalog, committer = scripted(env, "ambiguous-late")
    result = committer.commit_metadata(identifier, expire(oldest))
    assert (result.attempts, result.committed, result.resolved_ambiguity, catalog.commit_calls) == (2, True, True, 1)


def test_commit_metadata_stays_ambiguous_when_it_cannot_tell(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    catalog, committer = scripted(env, *["ambiguous-lost"] * 9)
    with pytest.raises(AmbiguousCommitError, match="may still land"):
        committer.commit_metadata(identifier, expire(oldest))
    assert catalog.commit_calls == 5
    catalog, committer = scripted(env, "ambiguous-landed")
    catalog.load_faults = [None, TransientStoreError("down")]
    with pytest.raises(AmbiguousCommitError, match="cannot reload"):
        committer.commit_metadata(identifier, expire(oldest))


def test_commit_metadata_error_after_an_ambiguous_attempt_is_ambiguous(env: Env) -> None:
    identifier, oldest = two_snapshots(env)
    calls: list[str] = []

    def build(state: TableState) -> MetadataChange | None:
        calls.append(state.metadata_location)
        if len(calls) == 3:
            raise UsageError("the builder cannot go on")
        return expire(oldest)(state)

    _catalog, committer = scripted(env, "ambiguous-held")
    with pytest.raises(AmbiguousCommitError, match="may still land") as raised:
        committer.commit_metadata(identifier, build)
    assert isinstance(raised.value.__cause__, UsageError)

    def failing(_state: TableState) -> MetadataChange | None:
        raise UsageError("no ambiguity was seen")

    with pytest.raises(UsageError):
        env.committer.commit_metadata(identifier, failing)


def located_of(env: Env, identifier: str) -> dict[str, str]:
    """The manifest each live file's entry is in, as a plan reads it."""
    state = env.state(identifier)
    return dict(load_located_view(MetadataReader(state.metadata, env.store), identifier).manifest_of)


def manifest_reads(env: Env) -> list[str]:
    return [path for op, path, *_ in env.meter.records if op is StoreOp.GET and path.endswith("-m0.avro")]


def test_a_located_removal_opens_only_the_manifest_it_names(env: Env) -> None:
    identifier = env.create_table()
    files = [env.append(identifier, rows_on(DAY1, range(n * 5, n * 5 + 5)), day_target(DAY1)) for n in range(4)]
    located = located_of(env, identifier)
    assert len(set(located.values())) == 4
    change = SnapshotChange(operation="delete", remove=(files[2].path,))

    committer = env.new_committer()
    env.meter.records.clear()
    committer.commit(identifier, change, run_id="r", located={files[2].path: located[files[2].path]})

    assert manifest_reads(env) == [located[files[2].path]]
    assert all_readers(env, identifier) == [*range(10), *range(15, 20)]
    assert summary_of(env, identifier)["total-data-files"] == "3"


def test_without_a_location_the_removal_searches_the_manifests_in_list_order(env: Env) -> None:
    identifier = env.create_table()
    files = [env.append(identifier, rows_on(DAY1, range(n * 5, n * 5 + 5)), day_target(DAY1)) for n in range(4)]
    listed = [manifest.path for manifest in env.view(identifier).manifests]
    target = located_of(env, identifier)[files[2].path]

    committer = env.new_committer()
    env.meter.records.clear()
    committer.commit(identifier, SnapshotChange(operation="delete", remove=(files[2].path,)), run_id="r")

    assert manifest_reads(env) == listed[: listed.index(target) + 1]
    assert all_readers(env, identifier) == [*range(10), *range(15, 20)]


def test_a_wrong_location_costs_a_search_and_still_removes_the_file(env: Env) -> None:
    """The hint is advice. A file that is not where the hint says, or whose hint names a
    manifest the head no longer lists, is found by the search."""
    identifier = env.create_table()
    files = [env.append(identifier, rows_on(DAY1, range(n * 5, n * 5 + 5)), day_target(DAY1)) for n in range(3)]
    located = located_of(env, identifier)
    wrong = {files[0].path: located[files[1].path], files[2].path: f"{env.location(identifier)}/metadata/gone-m0.avro"}
    change = SnapshotChange(operation="delete", remove=(files[0].path, files[2].path))

    env.new_committer().commit(identifier, change, run_id="r", located=wrong)

    assert all_readers(env, identifier) == [5, 6, 7, 8, 9]
    assert summary_of(env, identifier)["total-data-files"] == "1"


def test_a_location_follows_the_manifest_an_earlier_commit_of_the_run_rewrote(env: Env) -> None:
    identifier = env.create_table()
    pair = [env.data_file(identifier, rows_on(DAY1, range(n * 5, n * 5 + 5)), day_target(DAY1)) for n in range(2)]
    env.commit(identifier, SnapshotChange(operation="append", add=tuple(pair)))
    for n in range(3):
        env.append(identifier, rows_on(DAY2, [100 + n]), day_target(DAY2))
    located = located_of(env, identifier)
    shared = located[pair[0].path]
    assert located[pair[1].path] == shared

    committer = env.new_committer()
    first = SnapshotChange(operation="delete", remove=(pair[0].path,))
    committer.commit(identifier, first, run_id="r", located={pair[0].path: shared})
    env.meter.records.clear()
    second = SnapshotChange(operation="delete", remove=(pair[1].path,))
    committer.commit(identifier, second, run_id="r", located={pair[1].path: shared})

    # The plan's location is one commit old. The committer knows what it rewrote the
    # manifest into, and opens that one manifest and no other.
    assert len(manifest_reads(env)) <= 1
    assert shared not in manifest_reads(env)
    assert all_readers(env, identifier) == [100, 101, 102]
