from __future__ import annotations

from dataclasses import replace

from tests.engine.support import Env, finish, step_through
from tests.support.tables import DAY1, DAY2, rows_on
from tidewater.core.outcome import OutcomeKind
from tidewater.core.types import FileRef, OpKind, Phase, SnapshotChange
from tidewater.engine.dangling import dangling_files, exact_index
from tidewater.iceberg import compat
from tidewater.iceberg.datafile import PartitionTarget, write_position_delete_file
from tidewater.iceberg.days import day_target
from tidewater.iceberg.delete_index import DeleteIndex


def remove_data(env: Env, identifier: str, *files: FileRef) -> None:
    env.commit(identifier, SnapshotChange(operation="delete", remove=tuple(file.path for file in files)))


def delete_paths(env: Env, identifier: str) -> list[str]:
    return sorted(delete.path for delete in env.view(identifier).delete_files)


def test_a_dangling_position_delete_is_dropped_from_the_metadata(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY1, range(5, 10))
    dangling = env.delete_positions(identifier, gone, [0, 1])
    remove_data(env, identifier, gone)
    assert delete_paths(env, identifier) == [dangling.path]

    phases, outcome = finish(env.start(identifier, OpKind.DANGLING))

    assert phases == [Phase.PLAN, Phase.VALIDATE, Phase.COMMIT]
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.planned_actions == 1
    assert outcome.files_removed == (dangling.path,)
    assert outcome.files_deleted == ()
    assert delete_paths(env, identifier) == []
    assert dangling.path in env.stored(identifier)
    snapshot = env.state(identifier).metadata.snapshot_by_id(outcome.snapshot_ids[0])
    assert snapshot is not None
    summary = compat.summary_properties(snapshot)
    assert summary["tidewater.operation"] == "dangling"
    assert summary["removed-delete-files"] == "1"
    env.check_readers(identifier, range(5, 10))
    assert ['"action":"remove-manifest-entry"' in line for line in env.audit.lines(identifier)] == [True]

    assert env.run(identifier, OpKind.DANGLING).kind is OutcomeKind.NOTHING_TO_DO


def test_a_partially_dangling_delete_manifest_is_rewritten(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    stays = env.append_day(identifier, DAY1, range(5, 10))
    target = day_target(DAY1)
    for_gone = write_position_delete_file(
        env.store, env.new_path(identifier, "posdel", target), {gone.path: [0]}, target, referenced_data_file=gone.path
    )
    for_stays = write_position_delete_file(
        env.store,
        env.new_path(identifier, "posdel", target),
        {stays.path: [0, 4]},
        target,
        referenced_data_file=stays.path,
    )
    env.commit(identifier, SnapshotChange(operation="delete", add=(for_gone, for_stays)))
    delete_manifests = [manifest for manifest in env.view(identifier).manifests if manifest.content == "deletes"]
    assert len(delete_manifests) == 1
    remove_data(env, identifier, gone)

    outcome = env.run(identifier, OpKind.DANGLING)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.files_removed == (for_gone.path,)
    assert delete_paths(env, identifier) == [for_stays.path]
    after = [manifest for manifest in env.view(identifier).manifests if manifest.content == "deletes"]
    assert len(after) == 1
    assert after[0].path != delete_manifests[0].path
    assert (after[0].existing_files, after[0].deleted_files) == (1, 1)
    env.check_readers(identifier, [6, 7, 8])


def test_a_position_delete_that_still_applies_to_one_live_file_stays(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    stays = env.append_day(identifier, DAY1, range(5, 10))
    shared = env.delete_positions_in(identifier, {gone.path: [0], stays.path: [1]}, gone)
    remove_data(env, identifier, gone)
    head = env.head(identifier)

    phases, outcome = finish(env.start(identifier, OpKind.DANGLING))

    assert phases == [Phase.PLAN]
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert env.head(identifier) == head
    assert delete_paths(env, identifier) == [shared.path]
    env.check_readers(identifier, [5, 7, 8, 9])


def test_a_delete_that_applies_only_to_a_later_data_file_stays(env: Env) -> None:
    """The delete file names no row of the first live data file in manifest order. A pass
    that looked at the first file only would call it dangling and bring its row back."""
    identifier = env.create_table()
    first = env.append_day(identifier, DAY1, range(0, 5))
    later = env.append_day(identifier, DAY1, range(5, 10))
    applied = env.delete_positions(identifier, later, [2], referenced=False)
    assert env.view(identifier).data_files[0].path == first.path
    head = env.head(identifier)

    phases, outcome = finish(env.start(identifier, OpKind.DANGLING))

    assert phases == [Phase.PLAN]
    assert outcome.kind is OutcomeKind.NOTHING_TO_DO
    assert env.head(identifier) == head
    assert delete_paths(env, identifier) == [applied.path]
    env.check_readers(identifier, [0, 1, 2, 3, 4, 5, 6, 8, 9])


def test_only_the_exact_index_sees_a_delete_file_whose_targets_are_all_gone(env: Env) -> None:
    identifier = env.create_table()
    gone = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY1, range(5, 10))
    unscoped = env.delete_positions(identifier, gone, [0], referenced=False)
    remove_data(env, identifier, gone)
    view = env.view(identifier)
    assert dangling_files(DeleteIndex(view)) == ()
    assert [delete.path for delete in dangling_files(exact_index(view, env.store))] == [unscoped.path]
    assert env.run(identifier, OpKind.DANGLING).files_removed == (unscoped.path,)
    env.check_readers(identifier, range(5, 10))


def test_a_dangling_equality_delete_is_dropped_and_a_live_one_stays(env: Env) -> None:
    identifier = env.create_table()
    old = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY2, range(20, 25))
    dangling = env.delete_keys(identifier, [1], day_target(DAY1))
    live = env.delete_keys(identifier, [21], day_target(DAY2))
    remove_data(env, identifier, old)
    env.append_day(identifier, DAY1, range(5, 8))

    outcome = env.run(identifier, OpKind.DANGLING)

    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.files_removed == (dangling.path,)
    assert delete_paths(env, identifier) == [live.path]
    env.check_readers(identifier, [5, 6, 7, 20, 22, 23, 24], equality_deletes=True)


def test_a_table_without_snapshots_or_deletes_has_nothing_to_do(env: Env) -> None:
    identifier = env.create_table()
    assert env.run(identifier, OpKind.DANGLING).kind is OutcomeKind.NOTHING_TO_DO
    env.append_day(identifier, DAY1, range(3))
    assert env.run(identifier, OpKind.DANGLING).kind is OutcomeKind.NOTHING_TO_DO


def dangling_setup(env: Env) -> tuple[str, FileRef, FileRef]:
    identifier = env.create_table()
    old = env.append_day(identifier, DAY1, range(0, 5))
    env.append_day(identifier, DAY2, range(20, 25))
    dangling = env.delete_keys(identifier, [1], day_target(DAY1))
    remove_data(env, identifier, old)
    return identifier, old, dangling


def test_a_concurrent_removal_of_the_delete_file_is_a_validation_outcome(env: Env) -> None:
    identifier, _old, dangling = dangling_setup(env)
    run = env.start(identifier, OpKind.DANGLING)
    step_through(run, Phase.PLAN)
    env.commit(identifier, SnapshotChange(operation="delete", remove=(dangling.path,)))
    phases, outcome = finish(run)

    assert phases == [Phase.VALIDATE]
    assert outcome.kind is OutcomeKind.VALIDATION
    assert outcome.planned_actions == 1
    assert outcome.snapshot_ids == ()
    env.check_readers(identifier, range(20, 25))


def revive(env: Env, identifier: str, old: FileRef) -> None:
    """A writer adds data with the old file's sequence number, as a rewrite that started earlier would."""
    target = PartitionTarget(old.spec_id, old.partition, old.partition_path)
    late = env.data_file(identifier, rows_on(DAY1, [1, 2]), target)
    late = replace(late, data_sequence_number=old.data_sequence_number)
    env.commit(identifier, SnapshotChange(operation="append", add=(late,), explicit_sequence=True))


def test_a_commit_that_makes_the_delete_apply_again_is_a_conflict_at_validate(env: Env) -> None:
    identifier, old, dangling = dangling_setup(env)
    run = env.start(identifier, OpKind.DANGLING)
    step_through(run, Phase.PLAN)
    revive(env, identifier, old)
    phases, outcome = finish(run)

    assert phases == [Phase.VALIDATE]
    assert outcome.kind is OutcomeKind.VALIDATION
    assert "apply to again" in outcome.reason
    assert delete_paths(env, identifier) == [dangling.path]
    env.check_readers(identifier, [2, *range(20, 25)], equality_deletes=True)


def test_a_commit_that_makes_the_delete_apply_again_is_a_conflict_at_commit(env: Env) -> None:
    identifier, old, dangling = dangling_setup(env)
    run = env.start(identifier, OpKind.DANGLING)
    step_through(run, Phase.VALIDATE)
    revive(env, identifier, old)
    phases, outcome = finish(run)

    assert phases == [Phase.COMMIT]
    assert outcome.kind is OutcomeKind.VALIDATION
    assert delete_paths(env, identifier) == [dangling.path]
    env.check_readers(identifier, [2, *range(20, 25)], equality_deletes=True)


def test_a_concurrent_append_is_not_a_conflict(env: Env) -> None:
    identifier, _old, _dangling = dangling_setup(env)
    run = env.start(identifier, OpKind.DANGLING)
    step_through(run, Phase.VALIDATE)
    env.append_day(identifier, DAY1, [1, 2])
    _phases, outcome = finish(run)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert delete_paths(env, identifier) == []
    env.check_readers(identifier, [1, 2, *range(20, 25)])
