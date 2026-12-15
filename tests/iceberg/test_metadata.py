from dataclasses import replace

import pytest
from pyiceberg.table.update import SetSnapshotRefUpdate

from tests.support.env import Env
from tests.support.tables import DAY1, DAY2, SCHEMA, arrow_rows, keys_of, read_view, rows_on
from tests.support.v3 import add_v3_snapshot, deletion_vector_ref, empty_v3_state, write_puffin
from tidewater.core.errors import UntrustedMetadataError, UsageError, ValidationConflictError
from tidewater.core.protocols import StoreOp
from tidewater.core.types import FileContent, SnapshotChange
from tidewater.iceberg.datafile import write_data_file
from tidewater.iceberg.days import day_target
from tidewater.iceberg.metadata import (
    MetadataLimits,
    MetadataReader,
    added_since,
    lineage_since,
    load_view,
    resolve_snapshot,
)


def set_ref(env: Env, identifier: str, name: str, snapshot_id: int, kind: str = "tag") -> None:
    update = SetSnapshotRefUpdate.model_validate({"ref-name": name, "type": kind, "snapshot-id": snapshot_id})
    env.catalog.commit(identifier, (), (update,))


def test_view_of_an_empty_table(env: Env) -> None:
    identifier = env.create_table()
    view = env.view(identifier)
    assert view.snapshot_id is None
    assert view.manifest_list is None
    assert (view.format_version, view.sequence_number) == (2, 0)
    assert view.data_files == ()
    assert view.delete_files == ()
    assert view.location == env.location(identifier)


def test_view_lists_live_files_with_inherited_sequence_numbers(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(5)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY2, range(5, 9)), day_target(DAY2))
    position = env.delete_positions(identifier, first, [0])
    equality = env.delete_keys(identifier, [6], day_target(DAY2))
    view = env.view(identifier)
    state = env.state(identifier)
    assert view.identifier == identifier
    assert view.snapshot_id == state.metadata.current_snapshot_id
    assert view.sequence_number == 4
    assert [(f.path, f.data_sequence_number, f.file_sequence_number, f.partition_path) for f in view.data_files] == [
        (first.path, 1, 1, "ts_day=2026-12-01"),
        (second.path, 2, 2, "ts_day=2026-12-02"),
    ]
    assert [(f.path, f.content, f.data_sequence_number, f.referenced_data_file) for f in view.delete_files] == [
        (position.path, FileContent.POSITION_DELETES, 3, first.path),
        (equality.path, FileContent.EQUALITY_DELETES, 4, None),
    ]
    assert view.delete_files[1].equality_ids == (1,)
    assert view.data_files[0].partition == day_target(DAY1).partition
    assert view.data_files[0].record_count == 5
    assert view.data_files[0].metrics == first.metrics
    assert view.data_by_path()[second.path].added_snapshot_id is not None
    assert [
        (m.content, m.sequence_number, m.added_files, m.existing_files, m.deleted_files) for m in view.manifests
    ] == [
        ("data", 1, 1, 0, 0),
        ("data", 2, 1, 0, 0),
        ("deletes", 3, 1, 0, 0),
        ("deletes", 4, 1, 0, 0),
    ]
    assert all(m.size_bytes == env.store.head(m.path).size_bytes for m in view.manifests)
    assert all(m.spec_id == 0 and m.min_sequence_number == m.sequence_number for m in view.manifests)


def test_view_of_an_unpartitioned_table(env: Env) -> None:
    identifier = env.create_table(partitioned=False)
    ref = env.append(identifier, rows_on(DAY1, range(3)))
    view = env.view(identifier)
    assert [(f.path, f.partition, f.partition_path) for f in view.data_files] == [(ref.path, (), "")]


def test_time_travel_by_snapshot_id_and_by_ref(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    first_snapshot = env.state(identifier).metadata.current_snapshot_id
    assert first_snapshot is not None
    env.append(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    set_ref(env, identifier, "v1", first_snapshot)
    set_ref(env, identifier, "side", first_snapshot, "branch")
    assert len(env.view(identifier).data_files) == 2
    assert len(env.view(identifier, snapshot_id=first_snapshot).data_files) == 1
    assert env.view(identifier, ref="v1").snapshot_id == first_snapshot
    assert env.view(identifier, ref="side").sequence_number == 1
    state = env.state(identifier)
    assert keys_of(read_view(env.store, state, env.view(identifier, ref="v1"))) == [0, 1, 2]


def test_unknown_snapshot_or_ref_is_a_usage_error(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    with pytest.raises(UsageError):
        env.view(identifier, snapshot_id=12345)
    with pytest.raises(UsageError):
        env.view(identifier, ref="nope")
    assert resolve_snapshot(env.state(env.create_table("empty")).metadata) is None


def test_removed_files_are_not_in_the_view(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    second = env.append(identifier, rows_on(DAY1, range(3, 6)), day_target(DAY1))
    env.commit(identifier, SnapshotChange(operation="delete", remove=(first.path,)))
    assert [f.path for f in env.view(identifier).data_files] == [second.path]


def test_limits_reject_oversized_or_overlong_metadata(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    env.append(identifier, rows_on(DAY2, range(3, 6)), day_target(DAY2))
    state = env.state(identifier)
    generous = MetadataLimits()
    assert len(load_view(state, env.store, limits=generous).data_files) == 2
    cases = [
        (replace(generous, max_manifest_list_bytes=100), "manifest list"),
        (replace(generous, max_manifests_per_list=1), "manifest list .* holds more than 1 entries"),
        (replace(generous, max_manifest_bytes=100), "manifest "),
        (replace(generous, max_entries_per_manifest=0), "manifest .* holds more than 0 entries"),
        (replace(generous, max_decoded_block_bytes=10), "decodes to more than 10 bytes"),
    ]
    for limits, message in cases:
        with pytest.raises(UntrustedMetadataError, match=message):
            load_view(state, env.store, limits=limits)


def test_limits_bound_what_is_fetched(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    state = env.state(identifier)
    env.meter.records.clear()
    with pytest.raises(UntrustedMetadataError):
        load_view(state, env.store, limits=MetadataLimits(max_manifest_list_bytes=64))
    assert [(op, nbytes) for op, _path, nbytes, *_ in env.meter.records] == [(StoreOp.GET, 65)]


def test_malformed_metadata_is_untrusted(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    state = env.state(identifier)
    view = load_view(state, env.store)
    manifest_path = view.manifests[0].path
    original = env.store.get(manifest_path)
    env.store.put(manifest_path, original[: len(original) // 2])
    with pytest.raises(UntrustedMetadataError, match="cannot read"):
        load_view(state, env.store)
    env.store.put(manifest_path, original)
    assert view.manifest_list is not None
    env.store.put(view.manifest_list, b"not avro at all")
    with pytest.raises(UntrustedMetadataError, match="cannot read"):
        load_view(state, env.store)


def test_one_get_per_manifest_list_and_manifest(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(3)), day_target(DAY1))
    env.append(identifier, rows_on(DAY2, range(3, 6)), day_target(DAY2))
    state = env.state(identifier)
    env.meter.records.clear()
    load_view(state, env.store)
    assert env.meter.ops() == [StoreOp.GET, StoreOp.GET, StoreOp.GET]


def test_added_since_reports_each_snapshot_and_reads_only_new_manifests(env: Env) -> None:
    identifier = env.create_table()
    first = env.append(identifier, rows_on(DAY1, range(4)), day_target(DAY1))
    start = env.state(identifier).metadata.current_snapshot_id
    assert start is not None
    old_manifests = {m.path for m in env.view(identifier).manifests}
    second = env.append(identifier, rows_on(DAY2, range(4, 8)), day_target(DAY2))
    position = env.delete_positions(identifier, first, [1])
    replacement = env.data_file(identifier, rows_on(DAY1, [0, 2, 3]), day_target(DAY1))
    env.commit(
        identifier,
        SnapshotChange(operation="replace", add=(replacement,), remove=(first.path, position.path)),
    )
    state = env.state(identifier)
    head = state.metadata.current_snapshot_id
    assert head is not None
    env.meter.records.clear()
    deltas = added_since(MetadataReader(state.metadata, env.store), start, head)
    assert [(d.sequence_number, d.operation) for d in deltas] == [(2, "append"), (3, "delete"), (4, "replace")]
    assert [[f.path for f in d.added] for d in deltas] == [[second.path], [position.path], [replacement.path]]
    assert [sorted(d.removed) for d in deltas] == [[], [], sorted([first.path, position.path])]
    assert deltas[1].added[0].content is FileContent.POSITION_DELETES
    assert deltas[1].added[0].data_sequence_number == 3
    assert [d.snapshot_id for d in deltas][-1] == head
    fetched = {path for op, path, *_ in env.meter.records if op is StoreOp.GET}
    assert fetched.isdisjoint(old_manifests)


def test_added_since_with_nothing_new_is_empty(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(4)), day_target(DAY1))
    state = env.state(identifier)
    head = state.metadata.current_snapshot_id
    assert head is not None
    assert added_since(MetadataReader(state.metadata, env.store), head, head) == []
    assert lineage_since(state.metadata, head, head) == []


def test_added_since_needs_the_start_to_be_an_ancestor(env: Env) -> None:
    identifier = env.create_table()
    env.append(identifier, rows_on(DAY1, range(4)), day_target(DAY1))
    main_head = env.state(identifier).metadata.current_snapshot_id
    assert main_head is not None
    side = env.data_file(identifier, rows_on(DAY1, [50]), day_target(DAY1))
    result = env.commit(identifier, SnapshotChange(operation="append", add=(side,), branch="side"))
    state = env.state(identifier)
    with pytest.raises(ValidationConflictError) as raised:
        added_since(MetadataReader(state.metadata, env.store), result.snapshot_id, main_head)
    assert raised.value.conflicting_snapshot_id == main_head
    with pytest.raises(ValidationConflictError):
        added_since(MetadataReader(state.metadata, env.store), 424242, main_head)


def test_v1_table_reads_with_sequence_number_zero(env: Env) -> None:
    identifier = env.create_table("v1", partitioned=False, format_version=1)
    table = env.raw_catalog.load_table(identifier)
    table.append(arrow_rows(rows_on(DAY1, range(3))).cast(table.schema().as_arrow()))
    view = env.view(identifier)
    assert view.format_version == 1
    assert [(f.data_sequence_number, f.file_sequence_number, f.record_count) for f in view.data_files] == [(0, 0, 3)]
    assert keys_of(read_view(env.store, env.state(identifier), view)) == [0, 1, 2]


def test_v3_table_with_a_deletion_vector_reads(env: Env) -> None:
    location = f"file://{env.root}/warehouse/db/v3"
    state = empty_v3_state(location)
    data = write_data_file(env.store, f"{location}/data/a.parquet", SCHEMA, [arrow_rows(rows_on(DAY1, range(8)))])
    puffin = f"{location}/data/dv.puffin"
    placed = write_puffin(env.store, puffin, {data.path: [0, 7, 3]})
    state = add_v3_snapshot(env, state, [data], [deletion_vector_ref(env, puffin, data, placed[data.path], 3)])
    view = load_view(state, env.store)
    assert view.format_version == 3
    (vector,) = view.delete_files
    assert vector.content is FileContent.DELETION_VECTOR
    assert vector.file_format == "PUFFIN"
    assert vector.referenced_data_file == data.path
    assert (vector.content_offset, vector.content_size_bytes) == placed[data.path]
    assert vector.data_sequence_number == 1
    assert keys_of(read_view(env.store, state, view)) == [1, 2, 4, 5, 6]


def test_commit_with_an_unknown_spec_is_a_usage_error(env: Env) -> None:
    identifier = env.create_table()
    ref = env.data_file(identifier, rows_on(DAY1, range(2)), day_target(DAY1))
    with pytest.raises(UsageError, match="partition spec 9"):
        env.commit(identifier, SnapshotChange(operation="append", add=(replace(ref, spec_id=9),)))
