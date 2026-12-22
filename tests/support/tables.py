"""The table of the Iceberg and engine tests: its schema, its rows, and two ways to read it back."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from functools import cache
from typing import Any

import duckdb
import pyarrow as pa
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField, StringType, TimestampType

from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import TableView
from tidewater.iceberg import compat
from tidewater.iceberg.delete_index import DeleteIndex
from tidewater.iceberg.scan import DeleteCounts, DeleteFileCache, ReadOptions, read_data_file

SCHEMA = Schema(
    NestedField(1, "k", LongType(), required=True),
    NestedField(2, "ts", TimestampType(), required=False),
    NestedField(3, "v", StringType(), required=False),
)
DAY1 = dt.date(2026, 12, 1)
DAY2 = dt.date(2026, 12, 2)
Row = tuple[int, dt.datetime | None, str | None]


def rows_on(day: dt.date, keys: Sequence[int], tag: str = "v") -> list[Row]:
    return [
        (k, dt.datetime(day.year, day.month, day.day, 1, 0, 0) + dt.timedelta(seconds=k), f"{tag}{k}") for k in keys
    ]


def arrow_rows(rows: Sequence[Row]) -> pa.Table:
    return pa.table(
        {
            "k": pa.array([r[0] for r in rows], pa.int64()),
            "ts": pa.array([r[1] for r in rows], pa.timestamp("us")),
            "v": pa.array([r[2] for r in rows], pa.large_string()),
        }
    )


def keys_of(table: pa.Table) -> list[int]:
    return sorted(table.column("k").to_pylist())


def as_rows(table: pa.Table) -> list[tuple[Any, ...]]:
    return sorted(zip(*(table.column(name).to_pylist() for name in ("k", "ts", "v")), strict=True))


@cache
def _iceberg_session() -> duckdb.DuckDBPyConnection:
    """One session for the whole run: loading the extension takes 0.4 s of CPU, a scan far less."""
    session = duckdb.connect()
    session.execute("INSTALL iceberg")
    session.execute("LOAD iceberg")
    # A path of a table is written once, but no scan may answer from what an earlier one read.
    session.execute("SET enable_external_file_cache = false")
    return session


def duckdb_scan(metadata_location: str) -> pa.Table:
    """Read a table through DuckDB's iceberg extension, an independent reader."""
    relation = _iceberg_session().sql("SELECT k, ts, v FROM iceberg_scan($1)", params=[metadata_location])
    return relation.to_arrow_table()


def read_view(
    store: ObjectStore, state: TableState, view: TableView, *, counts: DeleteCounts | None = None
) -> pa.Table:
    """Every live row of a snapshot view as one table, read by Tidewater's own reader."""
    schema = state.metadata.schema()
    index = DeleteIndex(view)
    options = ReadOptions(counts=counts, cache=DeleteFileCache(store))
    batches: list[pa.RecordBatch] = []
    for data_file in view.data_files:
        batches.extend(read_data_file(store, schema, data_file, index.deletes_for(data_file), options))
    return pa.Table.from_batches(batches, schema=compat.arrow_schema(schema))
