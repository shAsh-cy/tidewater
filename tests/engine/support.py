"""Shared setup for the engine tests: a real SqlCatalog on SQLite, a local store with a
virtual clock, seeded ids, and two independent readers for cross-checks."""

from __future__ import annotations

__all__ = [
    "DAY1",
    "DAY2",
    "DAY_MS",
    "DAY_SPEC",
    "HOUR_MS",
    "SCHEMA",
    "Env",
    "FailNth",
    "Row",
    "ScriptedCatalog",
    "SimulatedCrash",
    "arrow_rows",
    "day_target",
    "duckdb_scan",
    "finish",
    "keys_of",
    "rows_on",
    "step_through",
]

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tests.iceberg.support import (
    DAY1,
    DAY2,
    DAY_SPEC,
    SCHEMA,
    Row,
    ScriptedCatalog,
    arrow_rows,
    day_target,
    duckdb_scan,
    keys_of,
    read_view,
    rows_on,
)
from tests.iceberg.support import Env as TableEnv
from tidewater.core.deterministic import SeededIds
from tidewater.core.outcome import Outcome
from tidewater.core.protocols import Catalog, MaintenanceRequest, ObjectStore, StoreOp, drive
from tidewater.core.types import FileRef, OpKind, Phase, SnapshotChange
from tidewater.core.units import DAY_MS, HOUR_MS
from tidewater.engine.audit import MemoryAuditLog
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import TidewaterEngine
from tidewater.engine.run import PhasedRun
from tidewater.harness.faults import SimulatedCrash
from tidewater.iceberg.committer import Committer
from tidewater.iceberg.datafile import (
    UNPARTITIONED,
    PartitionTarget,
)
from tidewater.iceberg.metadata import load_view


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
class Env(TableEnv):
    """The table environment of the Iceberg tests, with an engine on top.

    Test tables are written by a committer with its own id source (``writer_ids``), so the
    ids the engine draws do not depend on how the fixture was built.
    """

    audit: MemoryAuditLog = field(default_factory=MemoryAuditLog)

    RUN_ID = "writer"
    PLAN_SHA256 = ""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.writer_ids = SeededIds(self.seed + 1000)
        self.committer = Committer(self.catalog, self.store, self.clock, self.writer_ids, self.meter)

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

    def head(self, identifier: str) -> int:
        snapshot_id = self.state(identifier).metadata.current_snapshot_id
        assert snapshot_id is not None
        return snapshot_id

    def append(self, identifier: str, rows: Sequence[Row], target: PartitionTarget = UNPARTITIONED) -> FileRef:
        ref = super().append(identifier, rows, target)
        return self.view(identifier).data_by_path()[ref.path]

    def append_day(self, identifier: str, day: dt.date, keys: Sequence[int]) -> FileRef:
        return self.append(identifier, rows_on(day, keys), day_target(day))

    def delete_positions_in(
        self, identifier: str, positions: dict[str, list[int]], like: FileRef, *, referenced: bool = False
    ) -> FileRef:
        target = PartitionTarget(like.spec_id, like.partition, like.partition_path)
        ref = self.position_delete_file(identifier, positions, target, referenced=like.path if referenced else None)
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
