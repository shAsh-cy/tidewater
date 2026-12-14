import io
from dataclasses import replace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import DoubleType, LongType, NestedField, StringType

from tests.iceberg.support import DAY1, SCHEMA, arrow_rows, keys_of, rows_on
from tests.iceberg.v3_support import write_puffin
from tests.store.recording import RecordingMeter
from tidewater.core.errors import ObjectNotFoundError, RefusedError, UntrustedMetadataError
from tidewater.core.protocols import ObjectStore
from tidewater.core.types import FileContent, FileRef
from tidewater.iceberg.datafile import (
    EqualityDelete,
    write_data_file,
    write_equality_delete_file,
    write_position_delete_file,
)
from tidewater.iceberg.delete_index import position_delete_targets, read_delete_parquet
from tidewater.iceberg.scan import (
    DeleteCounts,
    DeleteFileCache,
    ReadOptions,
    batch_positions,
    equality_mask,
    field_ids,
    position_mask,
    read_data_file,
)
from tidewater.store.decorators import CountingStore
from tidewater.store.memory import InMemoryStore

DATA = "mem://t/data/a.parquet"


def stored_data(store: ObjectStore, keys: list[int], path: str = DATA) -> FileRef:
    return write_data_file(store, path, SCHEMA, [arrow_rows(rows_on(DAY1, keys))])


def read_keys(store: ObjectStore, data_file: FileRef, deletes: list[FileRef], **options: Any) -> list[int]:
    batches = list(read_data_file(store, SCHEMA, data_file, deletes, ReadOptions(**options)))
    return [k for batch in batches for k in batch.column("k").to_pylist()]


def test_batch_positions_start_at_zero() -> None:
    assert batch_positions(0, 3).to_pylist() == [0, 1, 2]
    assert batch_positions(7, 2).to_pylist() == [7, 8]
    assert batch_positions(4, 0).to_pylist() == []


def test_position_mask_matches_positions_within_the_batch() -> None:
    deleted = pa.array([0, 5, 9], pa.int64())
    assert position_mask(0, 4, deleted).to_pylist() == [True, False, False, False]
    assert position_mask(4, 4, deleted).to_pylist() == [False, True, False, False]
    assert position_mask(8, 2, deleted).to_pylist() == [False, True]


def test_read_without_deletes_returns_rows_in_file_order_with_the_table_schema() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, [5, 3, 9])
    batches = list(read_data_file(store, SCHEMA, data_file, []))
    assert [b.column("k").to_pylist() for b in batches] == [[5, 3, 9]]
    assert batches[0].schema.names == ["k", "ts", "v"]
    assert field_ids(batches[0].schema) == {1: "k", 2: "ts", 3: "v"}


def test_position_deletes_are_zero_based_including_first_and_last_row() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(100, 110)))
    delete = write_position_delete_file(store, "mem://t/data/pd.parquet", {DATA: [0, 9, 4]})
    counts = DeleteCounts()
    assert read_keys(store, data_file, [delete], counts=counts) == [101, 102, 103, 105, 106, 107, 108]
    assert counts.removed == {delete.path: 3}
    assert counts.total() == 3


@pytest.mark.parametrize("batch_size", [1, 3, 4, 10, 1000])
def test_positions_are_tracked_across_batches(batch_size: int) -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(10)))
    delete = write_position_delete_file(store, "mem://t/data/pd.parquet", {DATA: [0, 3, 4, 9]})
    assert read_keys(store, data_file, [delete], batch_size=batch_size) == [1, 2, 5, 6, 7, 8]


def test_position_delete_rows_for_other_files_are_ignored() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(5)))
    delete = write_position_delete_file(
        store, "mem://t/data/pd.parquet", {"mem://t/data/other.parquet": [0, 1, 2], DATA: [1]}
    )
    counts = DeleteCounts()
    assert read_keys(store, data_file, [delete], counts=counts) == [0, 2, 3, 4]
    assert counts.removed == {delete.path: 1}


def test_overlapping_delete_files_count_each_row_once() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(6)))
    first = write_position_delete_file(store, "mem://t/data/pd1.parquet", {DATA: [0, 1]})
    second = write_position_delete_file(store, "mem://t/data/pd2.parquet", {DATA: [1, 2]})
    eq = write_equality_delete_file(
        store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1], pa.table({"k": [2, 3, 77]}))
    )
    counts = DeleteCounts()
    assert read_keys(store, data_file, [first, second, eq], counts=counts) == [4, 5]
    assert counts.removed == {first.path: 2, second.path: 1, eq.path: 1}


def test_equality_delete_on_one_column() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(8)))
    eq = write_equality_delete_file(
        store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1], pa.table({"k": [6, 2, 2, 40]}))
    )
    assert read_keys(store, data_file, [eq], batch_size=3) == [0, 1, 3, 4, 5, 7]


def test_equality_delete_null_matches_null() -> None:
    store = InMemoryStore()
    rows = [(1, None, "a"), (2, None, None), (3, None, "c"), (4, None, None)]
    data_file = write_data_file(store, DATA, SCHEMA, [arrow_rows(rows)])
    eq = write_equality_delete_file(
        store,
        "mem://t/data/eq.parquet",
        SCHEMA,
        EqualityDelete([3], pa.table({"v": pa.array(["a", None], pa.large_string())})),
    )
    assert read_keys(store, data_file, [eq]) == [3]


def test_equality_delete_on_two_columns_is_null_safe() -> None:
    store = InMemoryStore()
    rows = [(1, None, "a"), (1, None, "b"), (2, None, None), (3, None, None), (4, None, "a")]
    data_file = write_data_file(store, DATA, SCHEMA, [arrow_rows(rows)])
    delete_rows = pa.table({"k": pa.array([1, 2, 4], pa.int64()), "v": pa.array(["b", None, None], pa.large_string())})
    eq = write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1, 3], delete_rows))
    counts = DeleteCounts()
    batches = list(read_data_file(store, SCHEMA, data_file, [eq], ReadOptions(counts=counts)))
    assert [
        (k, v) for b in batches for k, v in zip(b.column("k").to_pylist(), b.column("v").to_pylist(), strict=True)
    ] == [
        (1, "a"),
        (3, None),
        (4, "a"),
    ]
    assert counts.removed == {eq.path: 2}


def test_equality_mask_handles_all_null_columns() -> None:
    nulls = pa.nulls(3, pa.int64())
    keys = pa.array([1, 2, 3], pa.int64())
    mask = equality_mask([keys, nulls], [pa.array([2, 3], pa.int64()), pa.array([None, 5], pa.int64())])
    assert mask.to_pylist() == [False, True, False]
    chunked = pa.chunked_array([pa.array([1], pa.int64()), pa.array([3], pa.int64())])
    assert equality_mask([keys], [chunked]).to_pylist() == [True, False, True]


def test_equality_delete_column_missing_from_an_older_data_file_reads_as_null() -> None:
    store = InMemoryStore()
    old_schema = Schema(NestedField(1, "k", LongType(), required=True))
    new_schema = Schema(
        NestedField(1, "k", LongType(), required=True), NestedField(4, "score", DoubleType(), required=False)
    )
    data_file = write_data_file(store, DATA, old_schema, [pa.table({"k": pa.array([1, 2], pa.int64())})])
    matches_null = write_equality_delete_file(
        store,
        "mem://t/data/eq1.parquet",
        new_schema,
        EqualityDelete([4], pa.table({"score": pa.array([None], pa.float64())})),
    )
    matches_value = write_equality_delete_file(
        store,
        "mem://t/data/eq2.parquet",
        new_schema,
        EqualityDelete([4], pa.table({"score": pa.array([1.5], pa.float64())})),
    )
    kept = list(read_data_file(store, new_schema, data_file, [matches_value]))
    assert kept[0].column("k").to_pylist() == [1, 2]
    assert kept[0].column("score").to_pylist() == [None, None]
    assert list(read_data_file(store, new_schema, data_file, [matches_null])) == []


def test_projection_reorders_by_field_id_and_casts() -> None:
    store = InMemoryStore()
    file_schema = pa.schema(
        [
            pa.field("renamed_v", pa.string(), metadata={b"PARQUET:field_id": b"3"}),
            pa.field("k", pa.int32(), nullable=False, metadata={b"PARQUET:field_id": b"1"}),
            pa.field("extra", pa.int64(), metadata={b"PARQUET:field_id": b"99"}),
        ]
    )
    sink = io.BytesIO()
    pq.write_table(pa.table({"renamed_v": ["x", "y"], "k": [1, 2], "extra": [7, 8]}).cast(file_schema), sink)
    store.put(DATA, sink.getvalue())
    data_file = FileRef(DATA, FileContent.DATA, 0, (), "", 2, len(sink.getvalue()), 1)
    (batch,) = list(read_data_file(store, SCHEMA, data_file, []))
    assert batch.schema.names == ["k", "ts", "v"]
    assert batch.schema.field("k").type == pa.int64()
    assert batch.to_pydict() == {"k": [1, 2], "ts": [None, None], "v": ["x", "y"]}


def test_missing_required_column_is_an_error() -> None:
    store = InMemoryStore()
    only_v = Schema(NestedField(3, "v", StringType(), required=False))
    data_file = write_data_file(store, DATA, only_v, [pa.table({"v": pa.array(["x"], pa.large_string())})])
    with pytest.raises(UntrustedMetadataError, match="required field k"):
        list(read_data_file(store, SCHEMA, data_file, []))


def test_data_file_without_field_ids_is_refused() -> None:
    store = InMemoryStore()
    sink = io.BytesIO()
    pq.write_table(pa.table({"k": [1]}), sink)
    store.put(DATA, sink.getvalue())
    data_file = FileRef(DATA, FileContent.DATA, 0, (), "", 1, 10, 1)
    with pytest.raises(RefusedError):
        list(read_data_file(store, SCHEMA, data_file, []))


def vector_ref(store: InMemoryStore, positions: list[int]) -> FileRef:
    path = "mem://t/data/dv.puffin"
    offset, length = write_puffin(store, path, {"mem://t/data/zzz.parquet": [1], DATA: positions})[DATA]
    return FileRef(
        path,
        FileContent.DELETION_VECTOR,
        0,
        (),
        "",
        len(positions),
        store.head(path).size_bytes,
        2,
        referenced_data_file=DATA,
        content_offset=offset,
        content_size_bytes=length,
        file_format="PUFFIN",
    )


def test_deletion_vector_is_applied_by_position() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(10)))
    vector = vector_ref(store, [0, 9, 5])
    counts = DeleteCounts()
    assert read_keys(store, data_file, [vector], counts=counts, batch_size=4) == [1, 2, 3, 4, 6, 7, 8]
    assert counts.removed == {vector.path: 3}


def test_malformed_deletion_vectors_are_untrusted_metadata() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(3)))
    vector = vector_ref(store, [1])
    with pytest.raises(UntrustedMetadataError, match="offset"):
        read_keys(store, data_file, [replace(vector, content_offset=None)])
    with pytest.raises(UntrustedMetadataError, match="decode"):
        read_keys(store, data_file, [replace(vector, content_offset=0, content_size_bytes=30)])


def test_equality_delete_file_without_its_columns_is_untrusted_metadata() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(3)))
    eq = write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1], pa.table({"k": [1]})))
    with pytest.raises(UntrustedMetadataError, match="field ids"):
        read_keys(store, data_file, [replace(eq, equality_ids=(3,))])
    with pytest.raises(UntrustedMetadataError):
        read_keys(store, data_file, [replace(eq, equality_ids=())])


def test_delete_file_cache_reads_each_delete_file_once() -> None:
    store = InMemoryStore()
    first = stored_data(store, list(range(4)), "mem://t/data/a.parquet")
    second = stored_data(store, list(range(4, 8)), "mem://t/data/b.parquet")
    delete = write_position_delete_file(
        store, "mem://t/data/pd.parquet", {"mem://t/data/a.parquet": [0], "mem://t/data/b.parquet": [3]}
    )
    eq = write_equality_delete_file(
        store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1], pa.table({"k": [1, 5]}))
    )
    cache = DeleteFileCache(store)
    assert read_keys(store, first, [delete, eq], cache=cache) == [2, 3]
    store.delete(delete.path)
    store.delete(eq.path)
    assert read_keys(store, second, [delete, eq], cache=cache) == [4, 6]


def test_fully_deleted_file_yields_no_batches() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, [1, 2])
    delete = write_position_delete_file(store, "mem://t/data/pd.parquet", {DATA: [0, 1]})
    assert list(read_data_file(store, SCHEMA, data_file, [delete])) == []
    assert keys_of(pa.Table.from_batches([], schema=pa.schema([pa.field("k", pa.int64())]))) == []


# --- limits on delete files (security review M2) -------------------------------------------


def test_a_delete_file_larger_than_the_limit_is_refused_before_it_is_read() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(4)))
    delete = write_position_delete_file(store, "mem://t/data/pd.parquet", {DATA: [0]})
    eq = write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1], pa.table({"k": [1]})))
    assert read_keys(store, data_file, [delete, eq]) == [2, 3]
    # The size the manifest entry states.
    declared = DeleteFileCache(store, max_delete_file_bytes=delete.size_bytes - 1)
    with pytest.raises(UntrustedMetadataError, match="the limit is"):
        read_keys(store, data_file, [delete], cache=declared)
    # The size the file's own footer states, when the manifest entry understates it.
    for understated in (replace(delete, size_bytes=1), replace(eq, size_bytes=1)):
        with pytest.raises(UntrustedMetadataError, match=r"decodes to \d+ bytes; the limit is 10"):
            read_keys(store, data_file, [understated], cache=DeleteFileCache(store, max_delete_file_bytes=10))
    with pytest.raises(UntrustedMetadataError, match="decodes to"):
        read_delete_parquet(store, replace(delete, size_bytes=1), None, 10)


def test_a_delete_file_arrow_cannot_read_is_untrusted_metadata() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(4)))
    delete = write_position_delete_file(store, "mem://t/data/pd.parquet", {DATA: [0]})
    eq = write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1], pa.table({"k": [1]})))
    wrong_columns = replace(eq, content=FileContent.POSITION_DELETES)
    with pytest.raises(UntrustedMetadataError, match=r"cannot read delete file mem://t/data/eq\.parquet"):
        read_keys(store, data_file, [wrong_columns])
    store.put(delete.path, b"PAR1 this is not a parquet file PAR1")
    store.put(eq.path, b"neither is this")
    for broken in (delete, eq):
        with pytest.raises(UntrustedMetadataError, match="cannot read delete file"):
            read_keys(store, data_file, [broken])
    with pytest.raises(UntrustedMetadataError, match="cannot read delete file"):
        position_delete_targets(store, delete)


def test_a_missing_delete_file_stays_a_store_error() -> None:
    store = InMemoryStore()
    data_file = stored_data(store, list(range(4)))
    delete = write_position_delete_file(store, "mem://t/data/pd.parquet", {DATA: [0]})
    store.delete(delete.path)
    with pytest.raises(ObjectNotFoundError):
        read_keys(store, data_file, [delete])


def test_a_deletion_vector_larger_than_the_limit_is_refused_before_it_is_fetched() -> None:
    store = InMemoryStore()
    vector = FileRef(
        "mem://t/data/dv.puffin",
        FileContent.DELETION_VECTOR,
        0,
        (),
        "",
        1,
        100,
        1,
        referenced_data_file=DATA,
        content_offset=4,
        content_size_bytes=2**40,
        file_format="PUFFIN",
    )
    with pytest.raises(UntrustedMetadataError, match=r"dv\.puffin is 1099511627776 bytes"):
        DeleteFileCache(store).positions(vector, DATA)
    with pytest.raises(UntrustedMetadataError, match="the limit is 8"):
        DeleteFileCache(store, max_deletion_vector_bytes=8).positions(replace(vector, content_size_bytes=9), DATA)


def test_the_cache_names_the_targets_of_a_position_delete_from_the_one_read() -> None:
    """Compaction asks which data files a delete file names and then which positions it
    deletes in them. Both answers come from one read of the file."""
    meter = RecordingMeter()
    store = CountingStore(InMemoryStore(), meter)
    first = stored_data(store, list(range(4)), "mem://t/data/a.parquet")
    delete = write_position_delete_file(
        store, "mem://t/data/pd.parquet", {"mem://t/data/a.parquet": [0, 2], "mem://t/data/b.parquet": [3]}
    )
    cache = DeleteFileCache(store)
    meter.records.clear()

    assert cache.targets(delete) == frozenset({"mem://t/data/a.parquet", "mem://t/data/b.parquet"})
    assert read_keys(store, first, [delete], cache=cache) == [1, 3]
    assert cache.targets(delete) == frozenset({"mem://t/data/a.parquet", "mem://t/data/b.parquet"})

    assert [path for op, path, *_ in meter.records if path == delete.path] == [delete.path]
