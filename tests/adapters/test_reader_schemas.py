"""The model-tier PyIceberg reader keeps the converted schema of a file layout (ADR 0131).

It is an independent judge (ADR 0034), so a schema that belongs to another layout would hide lost
rows or values. Each test gives it layouts that are easy to confuse and compares its rows with
those of the reader that converts the schema of every file again.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pyiceberg.catalog import load_catalog
from pyiceberg.schema import Schema
from pyiceberg.table import Table
from pyiceberg.table.update.schema import UpdateSchema
from pyiceberg.types import IntegerType, LongType, NestedField, StringType, StructType

from tests.adapters.conftest import Local
from tidewater.adapters.readers import PyIcebergReader
from tidewater.core.errors import ReadFailedError
from tidewater.core.protocols import TableState
from tidewater.harness import readers as harness_readers
from tidewater.store.fileio import StoreFileIO
from tidewater.store.local import LocalStore, local_fs_path


def state_of(table: Table) -> TableState:
    return TableState(".".join(table.name()), table.metadata, table.metadata_location)


def assert_read_alike(*tables: Table) -> None:
    """Every snapshot of every table, twice and in turns, so that each layout is kept when the next comes."""
    kept = harness_readers.PyIcebergReader(LocalStore())
    fresh = PyIcebergReader.for_io(StoreFileIO(LocalStore()))
    for _ in range(2):
        for table in tables:
            state = state_of(table)
            for snapshot in table.metadata.snapshots:
                expected = fresh.read(state, snapshot.snapshot_id)
                found = kept.read(state, snapshot.snapshot_id)
                assert found.schema.equals(expected.schema, check_metadata=True)
                assert found.equals(expected)


def optional_longs(*names: str) -> Schema:
    return Schema(*(NestedField(number, name, LongType()) for number, name in enumerate(names, start=1)))


def longs(**columns: list[int]) -> pa.Table:
    return pa.table({name: pa.array(values, pa.int64()) for name, values in columns.items()})


def append(table: Table, value: int) -> None:
    """One row with ``value`` in every column, whatever the columns are by now."""
    schema = table.schema().as_arrow()
    table.append(pa.Table.from_pylist([dict.fromkeys(schema.names, value)], schema=schema))


def test_a_column_dropped_and_added_again_under_its_name_is_empty_in_the_old_files(local: Local) -> None:
    table = local.catalog.create_table("ns.t", schema=optional_longs("k", "v"))
    append(table, 1)
    assert_read_alike(table)
    with table.update_schema(allow_incompatible_changes=True) as update:
        update.delete_column("v")
    with table.update_schema() as update:
        update.add_column("v", LongType())
    append(table, 2)
    read = harness_readers.PyIcebergReader(LocalStore()).read(state_of(table))
    assert sorted(read.to_pylist(), key=lambda row: row["k"]) == [{"k": 1, "v": None}, {"k": 2, "v": 2}]
    assert_read_alike(table)


@pytest.mark.parametrize(
    "change",
    [
        lambda update: update.rename_column("v", "w"),
        lambda update: update.add_column("w", StringType()),
        lambda update: update.move_first("v"),
        lambda update: update.update_column("v", LongType()),
    ],
    ids=["renamed", "added", "reordered", "widened"],
)
def test_files_from_before_and_after_a_change_of_the_schema_read_alike(
    local: Local, change: Callable[[UpdateSchema], object]
) -> None:
    schema = Schema(NestedField(1, "k", LongType()), NestedField(2, "v", IntegerType()))
    table = local.catalog.create_table("ns.t", schema=schema)
    for value in (1, 2):
        table.append(pa.table({"k": pa.array([value], pa.int64()), "v": pa.array([value], pa.int32())}))
    assert_read_alike(table)
    with table.update_schema() as update:
        change(update)
    after = table.schema().as_arrow()
    row = {name: "3" if pa.types.is_large_string(after.field(name).type) else 3 for name in after.names}
    table.append(pa.Table.from_pylist([row], schema=after))
    assert_read_alike(table)


def test_two_tables_whose_equal_names_have_exchanged_field_ids_are_kept_apart(local: Local) -> None:
    first = local.catalog.create_table("ns.first", schema=optional_longs("a", "b"))
    second = local.catalog.create_table("ns.second", schema=optional_longs("b", "a"))
    with second.update_schema() as reorder:
        reorder.move_first("a")
    for table in (first, second):
        assert table.schema().column_names == ["a", "b"]
        table.append(longs(a=[1], b=[2]))
        with table.update_schema() as update:
            update.rename_column("a", "c")
    assert_read_alike(first, second, first)


def test_an_inner_field_with_another_id_is_another_layout(local: Local) -> None:
    def with_struct(*names: str) -> Schema:
        inner = StructType(*(NestedField(number, name, LongType()) for number, name in enumerate(names, start=2)))
        return Schema(NestedField(1, "s", inner))

    tables = []
    for name, inner in (("first", ("a", "b")), ("second", ("b", "a"))):
        table = local.catalog.create_table(f"ns.{name}", schema=with_struct(*inner))
        with table.update_schema() as reorder:
            reorder.move_first(("s", "a"))
        assert [field.name for field in table.schema().as_arrow().field("s").type] == ["a", "b"]
        table.append(pa.Table.from_pylist([{"s": {"a": 1, "b": 2}}], schema=table.schema().as_arrow()))
        with table.update_schema() as update:
            update.rename_column(("s", "a"), "c")
        tables.append(table)
    assert_read_alike(*tables)


def test_a_file_replaced_under_its_path_is_read_with_its_own_field_ids(local: Local) -> None:
    table = local.catalog.create_table("ns.t", schema=optional_longs("a", "b"))
    table.append(longs(a=[1], b=[2]))
    reader = harness_readers.PyIcebergReader(LocalStore())
    assert reader.read(state_of(table)).to_pylist() == [{"a": 1, "b": 2}]
    path = Path(local_fs_path(next(iter(table.scan().plan_files())).file.file_path))
    written = pq.read_table(path)
    exchanged = [field.with_metadata({"PARQUET:field_id": str(3 - at)}) for at, field in enumerate(written.schema, 1)]
    pq.write_table(written.cast(pa.schema(exchanged)), path)
    assert reader.read(state_of(table)).to_pylist() == [{"a": 2, "b": 1}]
    assert_read_alike(table)


def test_files_without_field_ids_follow_the_name_mapping_of_their_own_table(local: Local, tmp_path: Path) -> None:
    bare = tmp_path / "bare.parquet"
    pq.write_table(longs(a=[1], b=[2]), bare)
    tables = []
    for name, columns in (("first", ("a", "b")), ("second", ("b", "a"))):
        table = local.catalog.create_table(f"ns.{name}", schema=optional_longs(*columns))
        table.add_files([f"file://{bare}"])
        tables.append(table)
    assert_read_alike(*tables)
    unmapped = tables[0]
    with unmapped.transaction() as change:
        change.remove_properties("schema.name-mapping.default")
    for _ in range(2):
        with pytest.raises(ReadFailedError, match="does not have field-ids"):
            harness_readers.PyIcebergReader(LocalStore()).read(state_of(unmapped))


CHANGES = st.lists(st.tuples(st.sampled_from(["add", "drop", "rename", "move"]), st.integers(0, 7)), max_size=5)
NAMES = ("a", "b", "c", "d")


def change_schema(table: Table, kind: str, pick: int) -> None:
    present = table.schema().column_names
    absent = [name for name in NAMES if name not in present]
    column = present[pick % len(present)]
    with table.update_schema(allow_incompatible_changes=True) as update:
        if kind == "add" and absent:
            update.add_column(absent[pick % len(absent)], LongType())
        elif kind == "drop" and len(present) > 1:
            update.delete_column(column)
        elif kind == "rename" and absent:
            update.rename_column(column, absent[pick % len(absent)])
        elif kind == "move":
            update.move_first(column)


# Eight seconds of CPU: more than a fast test may take.
@pytest.mark.model
@settings(max_examples=12, deadline=None, derandomize=True, database=None)
@given(histories=st.lists(CHANGES, min_size=2, max_size=2))
def test_any_history_of_schemas_reads_as_without_the_kept_ones(histories: list[list[tuple[str, int]]]) -> None:
    with tempfile.TemporaryDirectory() as root:
        catalog = load_catalog("p", type="sql", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
        catalog.create_namespace("ns")
        tables = []
        for index, history in enumerate(histories):
            table = catalog.create_table(f"ns.t{index}", schema=optional_longs("a", "b"))
            append(table, 0)
            for step, (kind, pick) in enumerate(history, start=1):
                change_schema(table, kind, pick)
                append(table, step)
            tables.append(table)
        assert_read_alike(*tables)
        catalog.close()
