import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.support.tables import DAY1, SCHEMA, arrow_rows, rows_on
from tidewater.core.errors import UsageError
from tidewater.core.types import FileContent
from tidewater.iceberg.datafile import (
    POSITION_DELETE_PATH_ID,
    POSITION_DELETE_POS_ID,
    UNASSIGNED_SEQUENCE,
    EqualityDelete,
    write_data_file,
    write_equality_delete_file,
    write_position_delete_file,
)
from tidewater.iceberg.days import day_target
from tidewater.iceberg.scan import field_ids
from tidewater.store.fileio import open_input
from tidewater.store.memory import InMemoryStore


def parquet(store: InMemoryStore, path: str) -> pq.ParquetFile:
    return pq.ParquetFile(open_input(store, path))


def test_data_file_is_zstd_parquet_with_field_ids_and_metrics() -> None:
    store = InMemoryStore()
    target = day_target(DAY1)
    batches = arrow_rows(rows_on(DAY1, [2, 1, 3])).to_batches() + arrow_rows(rows_on(DAY1, [9])).to_batches()
    ref = write_data_file(store, "mem://t/data/a.parquet", SCHEMA, batches, target)
    assert ref.content is FileContent.DATA
    assert (ref.spec_id, ref.partition, ref.partition_path) == (0, target.partition, "ts_day=2026-12-01")
    assert ref.record_count == 4
    assert ref.size_bytes == store.head(ref.path).size_bytes
    assert ref.data_sequence_number == UNASSIGNED_SEQUENCE
    assert ref.metrics is not None
    assert ref.metrics.value_counts == {1: 4, 2: 4, 3: 4}
    assert ref.metrics.null_value_counts == {1: 0, 2: 0, 3: 0}
    assert ref.metrics.lower_bounds[1] == (1).to_bytes(8, "little")
    assert ref.metrics.upper_bounds[1] == (9).to_bytes(8, "little")
    assert ref.metrics.lower_bounds[3] == b"v1"
    assert ref.metrics.sort_order_id is None
    file = parquet(store, ref.path)
    assert field_ids(file.schema_arrow) == {1: "k", 2: "ts", 3: "v"}
    assert file.metadata.row_group(0).column(0).compression == "ZSTD"
    assert file.read().column("k").to_pylist() == [2, 1, 3, 9]


def test_data_file_options_are_recorded() -> None:
    store = InMemoryStore()
    ref = write_data_file(
        store,
        "mem://t/data/a.parquet",
        SCHEMA,
        [arrow_rows(rows_on(DAY1, [1]))],
        compression="snappy",
        properties={"write.metadata.metrics.default": "counts"},
        data_sequence_number=7,
        sort_order_id=3,
    )
    assert ref.data_sequence_number == 7
    assert ref.metrics is not None
    assert ref.metrics.sort_order_id == 3
    assert ref.metrics.lower_bounds == {}
    assert ref.metrics.value_counts == {1: 1, 2: 1, 3: 1}
    assert parquet(store, ref.path).metadata.row_group(0).column(0).compression == "SNAPPY"


def test_empty_data_file_has_zero_records() -> None:
    store = InMemoryStore()
    ref = write_data_file(store, "mem://t/data/empty.parquet", SCHEMA, [])
    assert ref.record_count == 0
    assert parquet(store, ref.path).read().num_rows == 0


def test_failed_write_stores_nothing() -> None:
    store = InMemoryStore()
    wrong = pa.table({"unrelated": [1]})
    with pytest.raises((ValueError, KeyError)):
        write_data_file(store, "mem://t/data/bad.parquet", SCHEMA, [wrong])
    assert not store.exists("mem://t/data/bad.parquet")


def test_position_delete_file_is_sorted_deduplicated_and_carries_bounds() -> None:
    store = InMemoryStore()
    target = day_target(DAY1)
    ref = write_position_delete_file(
        store,
        "mem://t/data/pd.parquet",
        {"mem://t/data/b.parquet": [7, 2, 7], "mem://t/data/a.parquet": pa.array([9, 0], pa.int64())},
        target,
    )
    assert ref.content is FileContent.POSITION_DELETES
    assert ref.record_count == 4
    assert ref.partition == target.partition
    assert ref.referenced_data_file is None
    assert ref.metrics is not None
    assert ref.metrics.lower_bounds[POSITION_DELETE_PATH_ID] == b"mem://t/data/a.parquet"
    assert ref.metrics.upper_bounds[POSITION_DELETE_PATH_ID] == b"mem://t/data/b.parquet"
    assert ref.metrics.lower_bounds[POSITION_DELETE_POS_ID] == (0).to_bytes(8, "little")
    assert ref.metrics.upper_bounds[POSITION_DELETE_POS_ID] == (9).to_bytes(8, "little")
    file = parquet(store, ref.path)
    assert field_ids(file.schema_arrow) == {POSITION_DELETE_PATH_ID: "file_path", POSITION_DELETE_POS_ID: "pos"}
    assert not file.schema_arrow.field("file_path").nullable
    assert not file.schema_arrow.field("pos").nullable
    assert file.read().to_pydict() == {
        "file_path": [
            "mem://t/data/a.parquet",
            "mem://t/data/a.parquet",
            "mem://t/data/b.parquet",
            "mem://t/data/b.parquet",
        ],
        "pos": [0, 9, 2, 7],
    }


def test_referenced_data_file_must_be_the_only_target() -> None:
    store = InMemoryStore()
    ref = write_position_delete_file(
        store, "mem://t/data/pd.parquet", {"mem://t/a": [1]}, referenced_data_file="mem://t/a"
    )
    assert ref.referenced_data_file == "mem://t/a"
    with pytest.raises(UsageError):
        write_position_delete_file(
            store, "mem://t/data/pd2.parquet", {"mem://t/a": [1], "mem://t/b": [1]}, referenced_data_file="mem://t/a"
        )
    with pytest.raises(UsageError):
        write_position_delete_file(
            store, "mem://t/data/pd3.parquet", {"mem://t/b": [1]}, referenced_data_file="mem://t/a"
        )


def test_position_delete_file_needs_positions() -> None:
    store = InMemoryStore()
    with pytest.raises(UsageError):
        write_position_delete_file(store, "mem://t/data/pd.parquet", {})
    with pytest.raises(UsageError):
        write_position_delete_file(store, "mem://t/data/pd.parquet", {"mem://t/a": []})
    assert not store.exists("mem://t/data/pd.parquet")


def test_equality_delete_file_holds_only_the_delete_columns_with_field_ids() -> None:
    store = InMemoryStore()
    rows = pa.table({"v": pa.array(["x", None], pa.large_string()), "k": pa.array([4, 5], pa.int64()), "noise": [0, 0]})
    ref = write_equality_delete_file(
        store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([1, 3], rows), day_target(DAY1)
    )
    assert ref.content is FileContent.EQUALITY_DELETES
    assert ref.equality_ids == (1, 3)
    assert ref.record_count == 2
    assert ref.partition_path == "ts_day=2026-12-01"
    assert ref.metrics is not None
    assert ref.metrics.null_value_counts == {1: 0, 3: 1}
    file = parquet(store, ref.path)
    assert field_ids(file.schema_arrow) == {1: "k", 3: "v"}
    assert file.read().to_pydict() == {"k": [4, 5], "v": ["x", None]}


def test_equality_delete_file_rejects_unknown_columns() -> None:
    store = InMemoryStore()
    with pytest.raises(UsageError):
        write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([], pa.table({"k": [1]})))
    with pytest.raises(UsageError):
        write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([42], pa.table({"k": [1]})))
    with pytest.raises(UsageError):
        write_equality_delete_file(store, "mem://t/data/eq.parquet", SCHEMA, EqualityDelete([3], pa.table({"k": [1]})))
