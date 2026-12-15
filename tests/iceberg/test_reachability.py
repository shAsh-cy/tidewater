import pytest
from pyiceberg.table.statistics import BlobMetadata, PartitionStatisticsFile, StatisticsFile
from pyiceberg.table.update import (
    RemoveSnapshotRefUpdate,
    SetPartitionStatisticsUpdate,
    SetSnapshotRefUpdate,
    SetStatisticsUpdate,
)

from tests.support.env import Env
from tests.support.tables import DAY1, DAY2, SCHEMA, arrow_rows, rows_on
from tests.support.v3 import add_v3_snapshot, deletion_vector_ref, empty_v3_state, write_puffin
from tidewater.core.errors import UsageError
from tidewater.core.types import SnapshotChange
from tidewater.iceberg.datafile import write_data_file
from tidewater.iceberg.days import day_target
from tidewater.iceberg.paths import normalize_location
from tidewater.iceberg.reachability import ReachableSet, reachable, snapshot_reachable, snapshots_to_walk


def set_ref(env: Env, identifier: str, name: str, snapshot_id: int, kind: str) -> None:
    update = SetSnapshotRefUpdate.model_validate({"ref-name": name, "type": kind, "snapshot-id": snapshot_id})
    env.catalog.commit(identifier, (), (update,))


def test_reachable_set_of_an_empty_table_is_its_metadata_file(env: Env) -> None:
    identifier = env.create_table()
    state = env.state(identifier)
    found = reachable(state, env.store)
    assert found == ReachableSet(metadata_files=frozenset({state.metadata_location}))
    assert found.all_paths() == frozenset({state.metadata_location})


def test_reachability_covers_tags_branches_and_unreferenced_snapshots(env: Env) -> None:
    identifier = env.create_table()
    main_file = env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    main_delete = env.delete_positions(identifier, main_file, [0])

    side_first = env.data_file(identifier, rows_on(DAY2, [10, 11]), day_target(DAY2))
    tagged = env.commit(identifier, SnapshotChange(operation="append", add=(side_first,), branch="side"))
    side_second = env.data_file(identifier, rows_on(DAY2, [10]), day_target(DAY2))
    dropped = env.commit(
        identifier,
        SnapshotChange(operation="overwrite", add=(side_second,), remove=(side_first.path,), branch="side"),
    )
    set_ref(env, identifier, "keep", tagged.snapshot_id, "tag")
    env.catalog.commit(identifier, (), (RemoveSnapshotRefUpdate.model_validate({"ref-name": "side"}),))

    state = env.state(identifier)
    assert set(state.metadata.refs) == {"main", "keep"}
    assert len(snapshots_to_walk(state)) == 4
    found = reachable(state, env.store)
    assert found.data_files == {main_file.path, side_first.path, side_second.path}
    assert found.delete_files == {main_delete.path}
    assert len(found.manifest_lists) == 4
    assert {s.manifest_list for s in state.metadata.snapshots} == found.manifest_lists
    assert set(tagged.written_metadata_paths + dropped.written_metadata_paths) <= found.manifests | found.manifest_lists
    assert found.metadata_files == {state.metadata_location} | {e.metadata_file for e in state.metadata.metadata_log}
    assert len(found.metadata_files) == len(state.metadata.metadata_log) + 1
    every_file = {f"file://{p}" for p in (env.root / "warehouse").rglob("*") if p.is_file()}
    assert found.all_paths() == every_file

    main_only = snapshot_reachable(state, env.store, [state.metadata.refs["main"].snapshot_id])
    assert main_only.data_files == {main_file.path}
    assert main_only.metadata_files == frozenset()
    tag_only = snapshot_reachable(state, env.store, [tagged.snapshot_id])
    assert tag_only.data_files == {side_first.path}
    unreferenced = snapshot_reachable(state, env.store, [dropped.snapshot_id])
    assert unreferenced.data_files == {side_second.path}
    assert side_first.path not in unreferenced.data_files
    assert unreferenced.manifest_lists == {dropped.written_metadata_paths[-1]}


def test_snapshot_reachable_diff_finds_what_expiry_frees(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))
    state = env.state(identifier)
    snapshots = [s.snapshot_id for s in state.metadata.snapshots]
    expired = snapshot_reachable(state, env.store, snapshots[:2])
    kept = snapshot_reachable(state, env.store, snapshots[2:])
    freed = expired.all_paths() - kept.all_paths()
    assert first.path in freed
    assert second.path not in freed
    assert kept.data_files == {second.path}
    assert snapshot_reachable(state, env.store, []) == ReachableSet()
    with pytest.raises(UsageError):
        snapshot_reachable(state, env.store, [1234])


def test_statistics_files_are_reachable(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    first_snapshot = env.state(identifier).metadata.current_snapshot_id
    env.append(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    second_snapshot = env.state(identifier).metadata.current_snapshot_id
    assert first_snapshot is not None
    assert second_snapshot is not None
    location = env.location(identifier)
    blob = BlobMetadata.model_validate(
        {"type": "apache-datasketches-theta-v1", "snapshot-id": first_snapshot, "sequence-number": 1, "fields": [1]}
    )
    statistics = StatisticsFile.model_validate(
        {
            "snapshot-id": first_snapshot,
            "statistics-path": f"{location}/metadata/stats-1.puffin",
            "file-size-in-bytes": 10,
            "file-footer-size-in-bytes": 4,
            "blob-metadata": [blob],
        }
    )
    partition_statistics = PartitionStatisticsFile.model_validate(
        {
            "snapshot-id": second_snapshot,
            "statistics-path": f"{location}/metadata/partition-stats-2.parquet",
            "file-size-in-bytes": 10,
        }
    )
    env.catalog.commit(
        identifier,
        (),
        (
            SetStatisticsUpdate.model_validate({"statistics": statistics}),
            SetPartitionStatisticsUpdate.model_validate({"partition-statistics": partition_statistics}),
        ),
    )
    state = env.state(identifier)
    found = reachable(state, env.store)
    assert found.statistics_files == {
        f"{location}/metadata/stats-1.puffin",
        f"{location}/metadata/partition-stats-2.parquet",
    }
    assert found.statistics_files <= found.all_paths()
    assert snapshot_reachable(state, env.store, [first_snapshot]).statistics_files == {
        f"{location}/metadata/stats-1.puffin"
    }
    assert snapshot_reachable(state, env.store, [second_snapshot]).statistics_files == {
        f"{location}/metadata/partition-stats-2.parquet"
    }


def test_paths_are_normalized(env: Env) -> None:
    identifier = env.create_table(partitioned=False)
    bare = env.location(identifier).removeprefix("file://") + "/data/bare.parquet"
    ref = write_data_file(env.store, bare, SCHEMA, [arrow_rows(rows_on(DAY1, [1]))])
    env.commit(identifier, SnapshotChange(operation="append", add=(ref,)))
    found = reachable(env.state(identifier), env.store)
    assert found.data_files == {normalize_location(bare)}
    assert next(iter(found.data_files)).startswith("file:///")


def test_puffin_files_of_a_v3_table_are_reachable_as_delete_files(env: Env) -> None:
    location = f"file://{env.root}/warehouse/db/v3"
    state = empty_v3_state(location)
    data = write_data_file(env.store, f"{location}/data/a.parquet", SCHEMA, [arrow_rows(rows_on(DAY1, range(4)))])
    puffin = f"{location}/data/dv.puffin"
    placed = write_puffin(env.store, puffin, {data.path: [1]})
    state = add_v3_snapshot(env, state, [data], [deletion_vector_ref(env, puffin, data, placed[data.path], 1)])
    found = reachable(state, env.store)
    assert found.data_files == {data.path}
    assert found.delete_files == {puffin}
    assert len(found.manifests) == 2
