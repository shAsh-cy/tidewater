"""Shared setup for the engine tests: a real SqlCatalog on SQLite, a local store with a
virtual clock, seeded ids, and two independent readers for cross-checks."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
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

from tidewater.core.errors import AmbiguousCommitError, CommitConflictError
from tidewater.core.fakes import ManualClock, SeededIds
from tidewater.core.outcome import Outcome
from tidewater.core.protocols import Catalog, MaintenanceRequest, ObjectStore, Stage, StoreOp, TableState
from tidewater.core.types import CommitResult, FileRef, OpKind, Phase, SnapshotChange, TableView
from tidewater.engine.audit import MemoryAuditLog
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import TidewaterEngine
from tidewater.engine.run import PhasedRun, drive
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.committer import Committer
from tidewater.iceberg.datafile import (
    UNPARTITIONED,
    PartitionTarget,
    write_data_file,
    write_equality_delete_file,
    write_position_delete_file,
)
from tidewater.iceberg.metadata import load_view
from tidewater.iceberg.scan import read_view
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
HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
Row = tuple[int, dt.datetime | None, str | None]


class SimulatedCrash(BaseException):
    """A process death injected by a store wrapper. Not an Exception on purpose."""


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


@dataclass
class CountingMeter:
    """A Meter that counts requests by operation kind."""

    counts: dict[StoreOp, int] = field(default_factory=dict)
    paths: list[tuple[StoreOp, str]] = field(default_factory=list)

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        del operation, stage
        yield

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        del nbytes, latency_ns
        self.counts[op] = self.counts.get(op, 0) + 1
        self.paths.append((op, path))

    def reset(self) -> None:
        self.counts.clear()
        self.paths.clear()


Script = str | Callable[[], None]


@dataclass
class ScriptedCatalog:
    """Wraps a Catalog and plays one scripted action per commit call.

    A callable runs first (a concurrent writer) and the commit then goes through;
    ``"conflict"`` rejects; ``"ambiguous-landed"`` commits and then reports an unknown
    outcome; ``"ambiguous-lost"`` reports an unknown outcome without committing;
    ``"ambiguous-held"`` reports an unknown outcome and keeps the request in flight until
    ``deliver`` applies it. With
    ``fail_loads_after_commit`` every load after the first commit call fails, so an unknown
    outcome cannot be resolved. ``after_commit`` actions run once each, one per load that
    follows a commit call (a concurrent change between two attempts).
    """

    inner: Catalog
    script: list[Script] = field(default_factory=list)
    fail_loads_after_commit: bool = False
    commit_calls: int = 0
    held: list[Callable[[], object]] = field(default_factory=list)
    after_commit: list[Callable[[], None]] = field(default_factory=list)

    def deliver(self) -> None:
        """The catalog now applies the request it was holding."""
        self.held.pop(0)()

    def load(self, identifier: str) -> TableState:
        if self.fail_loads_after_commit and self.commit_calls > 0:
            raise ConnectionError("scripted: catalog unreachable")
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
        elif action == "ambiguous-held":
            self.held.append(lambda: self.inner.commit(identifier, requirements, updates))
            raise AmbiguousCommitError("scripted timeout, request still in flight")
        return self.inner.commit(identifier, requirements, updates)

    def table_locations(self) -> Mapping[str, str]:
        return self.inner.table_locations()


@dataclass
class FailNth:
    """A fault policy that fails the nth request matching the operation and path part, once."""

    op: StoreOp
    path_part: str
    error: BaseException
    nth: int = 1
    seen: int = 0

    def before(self, op: StoreOp, path: str) -> None:
        if op is self.op and self.path_part in path:
            self.seen += 1
            if self.seen == self.nth:
                raise self.error


@dataclass
class Env:
    """One warehouse in a temp directory."""

    root: Path
    seed: int = 7
    clock: ManualClock = field(default_factory=ManualClock)
    meter: CountingMeter = field(default_factory=CountingMeter)
    audit: MemoryAuditLog = field(default_factory=MemoryAuditLog)

    def __post_init__(self) -> None:
        self.ids = SeededIds(self.seed)
        self.writer_ids = SeededIds(self.seed + 1000)
        self.inner = LocalStore()
        self.virtual = VirtualClockStore(self.inner, self.clock)
        self.store: ObjectStore = CountingStore(self.virtual, self.meter)
        self.root.mkdir(parents=True, exist_ok=True)
        self.raw_catalog: SqlCatalog = compat.sql_catalog(
            "test", f"sqlite:///{self.root}/catalog.db", f"file://{self.root}/warehouse", self.store, self.clock
        )
        self.raw_catalog.create_namespace("db")
        self.catalog = PyIcebergCatalog(self.raw_catalog, self.store)
        self.committer = Committer(self.catalog, self.store, self.clock, self.writer_ids, self.meter)
        self._file_counter = 0

    # --- engine ----------------------------------------------------------------------------

    def ctx(self, *, catalog: Catalog | None = None, store: ObjectStore | None = None, **options: Any) -> EngineContext:
        return EngineContext(
            catalog=catalog or self.catalog,
            store=store or self.store,
            clock=self.clock,
            ids=self.ids,
            meter=self.meter,
            config=EngineConfig.from_options(options),
            audit=self.audit,
        )

    def start(
        self,
        identifier: str,
        op: OpKind,
        ctx: EngineContext | None = None,
        partitions: tuple[str, ...] | None = None,
        **options: Any,
    ) -> PhasedRun:
        engine = TidewaterEngine(ctx or self.ctx())
        return engine.start(MaintenanceRequest(table=identifier, op=op, partitions=partitions, options=options))

    def run(
        self,
        identifier: str,
        op: OpKind,
        ctx: EngineContext | None = None,
        partitions: tuple[str, ...] | None = None,
        **options: Any,
    ) -> Outcome:
        return drive(self.start(identifier, op, ctx, partitions, **options))

    # --- table setup -----------------------------------------------------------------------

    def create_table(
        self, name: str = "t", *, partitioned: bool = True, properties: Mapping[str, str] | None = None
    ) -> str:
        spec = DAY_SPEC if partitioned else UNPARTITIONED_PARTITION_SPEC
        self.raw_catalog.create_table(
            f"db.{name}", SCHEMA, partition_spec=spec, properties={"format-version": "2", **(properties or {})}
        )
        return f"db.{name}"

    def unpartitioned_spec(self, identifier: str) -> PartitionTarget:
        """Evolve the table to an unpartitioned spec and return the target for global deletes."""
        table = self.raw_catalog.load_table(identifier)
        with table.update_spec() as update:
            for partition_field in table.spec().fields:
                update.remove_field(partition_field.name)
        spec = self.raw_catalog.load_table(identifier).spec()
        assert not spec.fields
        return PartitionTarget(spec_id=spec.spec_id, partition=(), partition_path="")

    def tag(self, identifier: str, snapshot_id: int, name: str, max_ref_age_ms: int | None = None) -> None:
        table = self.raw_catalog.load_table(identifier)
        table.manage_snapshots().create_tag(snapshot_id, name, max_ref_age_ms).commit()

    def branch(self, identifier: str, snapshot_id: int, name: str, **retention: int) -> None:
        table = self.raw_catalog.load_table(identifier)
        table.manage_snapshots().create_branch(snapshot_id, name, **retention).commit()

    def set_properties(self, identifier: str, properties: Mapping[str, str]) -> None:
        with self.raw_catalog.load_table(identifier).transaction() as transaction:
            transaction.set_properties(dict(properties))

    def snapshot_ids(self, identifier: str) -> list[int]:
        return [snapshot.snapshot_id for snapshot in self.state(identifier).metadata.snapshots]

    def state(self, identifier: str) -> TableState:
        return self.catalog.load(identifier)

    def view(self, identifier: str, snapshot_id: int | None = None, ref: str = "main") -> TableView:
        return load_view(self.state(identifier), self.store, snapshot_id, ref)

    def location(self, identifier: str) -> str:
        return self.state(identifier).metadata.location

    def head(self, identifier: str) -> int:
        snapshot_id = self.state(identifier).metadata.current_snapshot_id
        assert snapshot_id is not None
        return snapshot_id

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

    def commit(self, identifier: str, change: SnapshotChange) -> CommitResult:
        self.clock.advance(1000)
        return self.committer.commit(identifier, change, run_id="writer", plan_sha256="")

    def append(self, identifier: str, rows: Sequence[Row], target: PartitionTarget = UNPARTITIONED) -> FileRef:
        ref = self.data_file(identifier, rows, target)
        self.commit(identifier, SnapshotChange(operation="append", add=(ref,)))
        return self.view(identifier).data_by_path()[ref.path]

    def append_day(self, identifier: str, day: dt.date, keys: Sequence[int]) -> FileRef:
        return self.append(identifier, rows_on(day, keys), day_target(day))

    def delete_positions(
        self, identifier: str, data_file: FileRef, positions: list[int], *, referenced: bool = True
    ) -> FileRef:
        return self.delete_positions_in(identifier, {data_file.path: positions}, data_file, referenced=referenced)

    def delete_positions_in(
        self, identifier: str, positions: dict[str, list[int]], like: FileRef, *, referenced: bool = False
    ) -> FileRef:
        target = PartitionTarget(like.spec_id, like.partition, like.partition_path)
        path = self.new_path(identifier, "posdel", target)
        ref = write_position_delete_file(
            self.store, path, positions, target, referenced_data_file=like.path if referenced else None
        )
        self.commit(identifier, SnapshotChange(operation="delete", add=(ref,)))
        return ref

    def delete_keys(self, identifier: str, keys: Sequence[int], target: PartitionTarget = UNPARTITIONED) -> FileRef:
        path = self.new_path(identifier, "eqdel", target)
        rows = pa.table({"k": pa.array(list(keys), pa.int64())})
        ref = write_equality_delete_file(self.store, path, SCHEMA, [1], rows, target)
        self.commit(identifier, SnapshotChange(operation="delete", add=(ref,)))
        return ref

    # --- readers ---------------------------------------------------------------------------

    def own_keys(self, identifier: str, snapshot_id: int | None = None) -> list[int]:
        state = self.state(identifier)
        return keys_of(read_view(self.store, state, load_view(state, self.store, snapshot_id)))

    def check_readers(self, identifier: str, expected: Sequence[int], *, equality_deletes: bool = False) -> None:
        """The table reads as ``expected`` through Tidewater's reader, DuckDB and PyIceberg.

        PyIceberg cannot read equality deletes; it is left out while any is live.
        """
        wanted = sorted(expected)
        assert self.own_keys(identifier) == wanted
        assert keys_of(duckdb_scan(self.state(identifier).metadata_location)) == wanted
        if not equality_deletes:
            assert keys_of(self.raw_catalog.load_table(identifier).scan().to_arrow()) == wanted

    def stored(self, identifier: str) -> set[str]:
        """Every object under the table location."""
        return {info.path for info in self.store.list(self.location(identifier).rstrip("/") + "/")}


def step_through(run: PhasedRun, phase: Phase, *, occurrence: int = 1) -> list[Phase]:
    """Step until ``phase`` has run ``occurrence`` times; returns the phases stepped."""
    seen: list[Phase] = []
    while seen.count(phase) < occurrence:
        stepped = run.step()
        assert stepped is not None, f"run finished before {phase}; saw {seen}"
        seen.append(stepped)
    return seen


def finish(run: PhasedRun) -> tuple[list[Phase], Outcome]:
    seen: list[Phase] = []
    while (stepped := run.step()) is not None:
        seen.append(stepped)
    return seen, run.outcome()
