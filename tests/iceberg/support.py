"""Shared setup for the Iceberg layer tests: a SqlCatalog on SQLite with deterministic sources."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC, PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform
from pyiceberg.types import LongType, NestedField, StringType, TimestampType

from tests.store.recording import RecordingMeter
from tidewater.core.fakes import ManualClock, SeededIds
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import CommitResult, FileRef, SnapshotChange, TableView
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.committer import Committer, RetryPolicy
from tidewater.iceberg.datafile import (
    UNPARTITIONED,
    PartitionTarget,
    write_data_file,
    write_equality_delete_file,
    write_position_delete_file,
)
from tidewater.iceberg.metadata import load_view
from tidewater.store.decorators import CountingStore, VirtualClockStore
from tidewater.store.local import LocalStore

SCHEMA = Schema(
    NestedField(1, "k", LongType(), required=True),
    NestedField(2, "ts", TimestampType(), required=False),
    NestedField(3, "v", StringType(), required=False),
)
DAY_SPEC = PartitionSpec(PartitionField(source_id=2, field_id=1000, transform=DayTransform(), name="ts_day"))
EPOCH = dt.date(1970, 1, 1)
DAY1 = dt.date(2026, 12, 1)
DAY2 = dt.date(2026, 12, 2)
Row = tuple[int, dt.datetime | None, str | None]


def day_target(day: dt.date) -> PartitionTarget:
    return PartitionTarget(spec_id=0, partition=((day - EPOCH).days,), partition_path=f"ts_day={day.isoformat()}")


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


@dataclass
class Env:
    """One warehouse in a temp directory with a counted, virtual-clock store."""

    root: Path
    seed: int = 7
    clock: ManualClock = field(default_factory=ManualClock)
    meter: RecordingMeter = field(default_factory=RecordingMeter)

    def __post_init__(self) -> None:
        self.ids = SeededIds(self.seed)
        self.inner = LocalStore()
        self.store: ObjectStore = CountingStore(VirtualClockStore(self.inner, self.clock), self.meter)
        self.root.mkdir(parents=True, exist_ok=True)
        self.raw_catalog: SqlCatalog = compat.sql_catalog(
            "test", f"sqlite:///{self.root}/catalog.db", f"file://{self.root}/warehouse", self.store, self.clock
        )
        self.raw_catalog.create_namespace("db")
        self.catalog = PyIcebergCatalog(self.raw_catalog, self.store)
        self.committer = self.new_committer()
        self._file_counter = 0

    def new_committer(
        self, catalog: Any = None, retry: RetryPolicy | None = None, store: ObjectStore | None = None
    ) -> Committer:
        return Committer(catalog or self.catalog, store or self.store, self.clock, self.ids, self.meter, retry)

    def create_table(self, name: str = "t", *, partitioned: bool = True, format_version: int = 2) -> str:
        spec = DAY_SPEC if partitioned else UNPARTITIONED_PARTITION_SPEC
        self.raw_catalog.create_table(
            f"db.{name}", SCHEMA, partition_spec=spec, properties={"format-version": str(format_version)}
        )
        return f"db.{name}"

    def state(self, identifier: str) -> TableState:
        return self.catalog.load(identifier)

    def view(self, identifier: str, snapshot_id: int | None = None, ref: str = "main") -> TableView:
        return load_view(self.state(identifier), self.store, snapshot_id, ref)

    def location(self, identifier: str) -> str:
        return self.state(identifier).metadata.location

    def new_path(self, identifier: str, kind: str, target: PartitionTarget = UNPARTITIONED) -> str:
        self._file_counter += 1
        middle = f"{target.partition_path}/" if target.partition_path else ""
        return f"{self.location(identifier)}/data/{middle}{kind}-{self._file_counter:04d}.parquet"

    def data_file(self, identifier: str, rows: Sequence[Row], target: PartitionTarget = UNPARTITIONED) -> FileRef:
        return write_data_file(
            self.store,
            self.new_path(identifier, "data", target),
            SCHEMA,
            target.spec_id,
            target.partition,
            target.partition_path,
            [arrow_rows(rows)],
        )

    def position_delete_file(
        self,
        identifier: str,
        positions: dict[str, list[int]],
        target: PartitionTarget = UNPARTITIONED,
        *,
        referenced: str | None = None,
    ) -> FileRef:
        path = self.new_path(identifier, "posdel", target)
        return write_position_delete_file(self.store, path, positions, target, referenced_data_file=referenced)

    def equality_delete_file(
        self, identifier: str, keys: Sequence[int], target: PartitionTarget = UNPARTITIONED
    ) -> FileRef:
        path = self.new_path(identifier, "eqdel", target)
        rows = pa.table({"k": pa.array(list(keys), pa.int64())})
        return write_equality_delete_file(self.store, path, SCHEMA, [1], rows, target)

    def commit(self, identifier: str, change: SnapshotChange, committer: Committer | None = None) -> CommitResult:
        self.clock.advance(1000)
        return (committer or self.committer).commit(identifier, change, run_id="run-1", plan_sha256="abc")

    def append(self, identifier: str, rows: Sequence[Row], target: PartitionTarget = UNPARTITIONED) -> FileRef:
        ref = self.data_file(identifier, rows, target)
        self.commit(identifier, SnapshotChange(operation="append", add=(ref,)))
        return ref

    def delete_positions(
        self, identifier: str, data_file: FileRef, positions: list[int], *, referenced: bool = True
    ) -> FileRef:
        target = PartitionTarget(data_file.spec_id, data_file.partition, data_file.partition_path)
        ref = self.position_delete_file(
            identifier, {data_file.path: positions}, target, referenced=data_file.path if referenced else None
        )
        self.commit(identifier, SnapshotChange(operation="delete", add=(ref,)))
        return ref

    def delete_keys(self, identifier: str, keys: Sequence[int], target: PartitionTarget = UNPARTITIONED) -> FileRef:
        ref = self.equality_delete_file(identifier, keys, target)
        self.commit(identifier, SnapshotChange(operation="delete", add=(ref,)))
        return ref

    def read_pyiceberg(self, identifier: str) -> pa.Table:
        return self.raw_catalog.load_table(identifier).scan().to_arrow()

    def read_duckdb(self, identifier: str) -> pa.Table:
        return duckdb_scan(self.state(identifier).metadata_location)


def duckdb_scan(metadata_location: str) -> pa.Table:
    """Read a table through DuckDB's iceberg extension, an independent reader."""
    connection = duckdb.connect()
    try:
        connection.execute("INSTALL iceberg")
        connection.execute("LOAD iceberg")
        relation = connection.sql("SELECT k, ts, v FROM iceberg_scan($1)", params=[metadata_location])
        return relation.to_arrow_table()
    finally:
        connection.close()
