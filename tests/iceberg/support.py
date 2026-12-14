"""Shared setup for the Iceberg layer tests: a SqlCatalog on SQLite with deterministic sources."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC, PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table.update import TableRequirement, TableUpdate
from pyiceberg.transforms import DayTransform
from pyiceberg.types import LongType, NestedField, StringType, TimestampType

from tests.store.recording import RecordingMeter
from tidewater.core.deterministic import ManualClock, SeededIds
from tidewater.core.errors import AmbiguousCommitError, CommitConflictError
from tidewater.core.protocols import Catalog, ObjectStore, TableState
from tidewater.core.types import CommitResult, FileRef, SnapshotChange, TableView
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.committer import CommitSettings, Committer, RetryPolicy
from tidewater.iceberg.datafile import (
    UNPARTITIONED,
    EqualityDelete,
    PartitionTarget,
    write_data_file,
    write_equality_delete_file,
    write_position_delete_file,
)
from tidewater.iceberg.delete_index import DeleteIndex
from tidewater.iceberg.metadata import load_view
from tidewater.iceberg.scan import DeleteCounts, DeleteFileCache, ReadOptions, read_data_file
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
    """One warehouse in a temp directory with a counted, virtual-clock store.

    The engine tests extend it (``tests.engine.support.Env``) with the engine context.
    """

    root: Path
    seed: int = 7
    clock: ManualClock = field(default_factory=ManualClock)
    meter: RecordingMeter = field(default_factory=RecordingMeter)

    RUN_ID = "run-1"
    PLAN_SHA256 = "abc"

    def __post_init__(self) -> None:
        self.ids = SeededIds(self.seed)
        self.inner = LocalStore()
        self.virtual = VirtualClockStore(self.inner, self.clock)
        self.store: ObjectStore = CountingStore(self.virtual, self.meter)
        self.root.mkdir(parents=True, exist_ok=True)
        self.raw_catalog: SqlCatalog = compat.sql_catalog(
            "test",
            f"sqlite:///{self.root}/catalog.db",
            f"file://{self.root}/warehouse",
            self.store,
            compat.Stamps(self.clock),
        )
        self.raw_catalog.create_namespace("db")
        self.catalog = PyIcebergCatalog(self.raw_catalog, self.store)
        self.committer = self.new_committer()
        self._file_counter = 0

    def new_committer(
        self, catalog: Any = None, retry: RetryPolicy | None = None, store: ObjectStore | None = None
    ) -> Committer:
        settings = CommitSettings(retry=retry) if retry is not None else CommitSettings()
        return Committer(catalog or self.catalog, store or self.store, self.clock, self.ids, self.meter, settings)

    def create_table(
        self,
        name: str = "t",
        *,
        partitioned: bool = True,
        format_version: int = 2,
        properties: Mapping[str, str] | None = None,
    ) -> str:
        spec = DAY_SPEC if partitioned else UNPARTITIONED_PARTITION_SPEC
        merged = {"format-version": str(format_version), **(properties or {})}
        self.raw_catalog.create_table(f"db.{name}", SCHEMA, partition_spec=spec, properties=merged)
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
            [arrow_rows(rows)],
            target,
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
        return write_equality_delete_file(self.store, path, SCHEMA, EqualityDelete([1], rows), target)

    def commit(self, identifier: str, change: SnapshotChange, committer: Committer | None = None) -> CommitResult:
        self.clock.advance(1000)
        writer = committer or self.committer
        return writer.commit(identifier, change, run_id=self.RUN_ID, plan_sha256=self.PLAN_SHA256)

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


Script = str | Callable[[], None]


@dataclass
class ScriptedCatalog:
    """Wraps a Catalog and plays one scripted action per commit call.

    A callable runs first (a concurrent writer) and the commit then goes through;
    ``"conflict"`` rejects; ``"ambiguous-landed"`` commits and then reports an unknown
    outcome; ``"ambiguous-lost"`` reports an unknown outcome without committing;
    ``"ambiguous-late"`` does the same but applies the commit just before the load after
    next; ``"ambiguous-held"`` reports an unknown outcome and keeps the request in flight
    until ``deliver`` applies it.

    Loads can be scripted too. ``load_faults`` are raised by the next loads in order (None
    lets one through). With ``fail_loads_after_commit`` every load after the first commit
    call fails, so an unknown outcome cannot be resolved. ``after_commit`` actions run once
    each, one per load that follows a commit call (a concurrent change between attempts).
    """

    inner: Catalog
    script: list[Script] = field(default_factory=list)
    load_faults: list[Exception | None] = field(default_factory=list)
    fail_loads_after_commit: bool = False
    after_commit: list[Callable[[], None]] = field(default_factory=list)
    commit_calls: int = 0
    load_calls: int = 0
    _late: list[tuple[int, Callable[[], object]]] = field(default_factory=list)
    _held: list[Callable[[], object]] = field(default_factory=list)

    def deliver(self) -> None:
        """The catalog now applies the request it was holding."""
        self._held.pop(0)()

    def load(self, identifier: str) -> TableState:
        self.load_calls += 1
        if self.fail_loads_after_commit and self.commit_calls > 0:
            raise ConnectionError("scripted: catalog unreachable")
        if self.load_faults:
            fault = self.load_faults.pop(0)
            if fault is not None:
                raise fault
        for entry in list(self._late):
            if self.load_calls >= entry[0]:
                self._late.remove(entry)
                entry[1]()
        if self.after_commit and self.commit_calls > 0:
            self.after_commit.pop(0)()
        return self.inner.load(identifier)

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        self.commit_calls += 1
        action = self.script.pop(0) if self.script else "pass"
        if callable(action):
            action()
        elif action == "conflict":
            raise CommitConflictError("scripted conflict")
        elif action == "ambiguous-landed":
            self.inner.commit(identifier, requirements, updates)
            raise AmbiguousCommitError("scripted timeout after the commit landed")
        elif action == "ambiguous-lost":
            raise AmbiguousCommitError("scripted timeout, commit lost")
        elif action == "ambiguous-late":
            self._late.append((self.load_calls + 2, lambda: self.inner.commit(identifier, requirements, updates)))
            raise AmbiguousCommitError("scripted timeout, commit lands later")
        elif action == "ambiguous-held":
            self._held.append(lambda: self.inner.commit(identifier, requirements, updates))
            raise AmbiguousCommitError("scripted timeout, request still in flight")
        return self.inner.commit(identifier, requirements, updates)

    def table_locations(self) -> Mapping[str, str]:
        return self.inner.table_locations()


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
