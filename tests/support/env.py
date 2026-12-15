"""One warehouse for a test: a SqlCatalog on SQLite over a counted store with a virtual clock."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC

from tests.support.meters import RecordingMeter
from tests.support.tables import SCHEMA, Row, arrow_rows, duckdb_scan
from tidewater.core.deterministic import ManualClock, SeededIds
from tidewater.core.protocols import ObjectStore, TableState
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
from tidewater.iceberg.days import DAY_SPEC
from tidewater.iceberg.metadata import load_view
from tidewater.store.decorators import CountingStore, VirtualClockStore
from tidewater.store.local import LocalStore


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
