"""One test world: a warehouse, a virtual clock, writers, engines under test, readers, a model.

The world applies recorded operations (``harness.ops``) one at a time and checks every
invariant after each. Maintenance runs advance one phase per ``step`` operation, so writer
commits can land between any two phases, and several runs may be in flight at once. Faults
reach only the maintainers' handles; writers and readers use clean handles on the same
warehouse.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

import pyarrow as pa
import sqlalchemy
from pyiceberg.catalog.sql import SqlCatalog

from tidewater.core.deterministic import ManualClock, SeededIds
from tidewater.core.errors import StoreError, TidewaterError, UsageError
from tidewater.core.invariants import InvariantId
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import (
    Catalog,
    Clock,
    DeleteMode,
    IdSource,
    MaintenanceEngine,
    MaintenanceRequest,
    MaintenanceRun,
    Meter,
    ObjectStore,
    Reader,
    StoreOp,
    TableState,
    Writer,
    WriteResult,
)
from tidewater.core.types import MAIN_BRANCH, OpKind
from tidewater.core.units import DAY_MS, MINUTE_MS
from tidewater.harness import history, worldops
from tidewater.harness import ops as more_ops
from tidewater.harness import workloads as op_kinds
from tidewater.harness.canonical import KEY, REV
from tidewater.harness.checker import Checker, by_sequence
from tidewater.harness.faults import (
    AMBIGUOUS_KINDS,
    LATE_AFTER_LOADS,
    ArmedFault,
    FaultInjector,
    FaultKind,
    FaultyCatalog,
    SimulatedCrash,
    SkewedClock,
)
from tidewater.harness.invariants import (
    ObservedRun,
    Violation,
    find_leaks,
    i4_orphan_safety,
    i8_honest_outcome,
    i9_expired,
    i9_reclamation,
    reachable_objects,
)
from tidewater.harness.journal import (
    Deletion,
    JournalCatalog,
    JournalStore,
    Listing,
    OwnCommit,
    RequestTally,
    StorageJournal,
)
from tidewater.harness.manifests import ManifestStore
from tidewater.harness.model import Model
from tidewater.harness.ops import OP_FINISH, VIA_PYICEBERG, Op
from tidewater.harness.placement import VIRTUAL_WAREHOUSE, PlacedStore, Placement
from tidewater.harness.readers import (
    DuckDBReader,
    PlacedDuckDBReader,
    PyIcebergReader,
    ReferenceReader,
    ReferenceScan,
)
from tidewater.harness.rng import derive_seed
from tidewater.harness.testwriter import REASON_NO_ROWS, HarnessWriter, PreparedWrite, find_op_snapshot
from tidewater.harness.timeline import (
    OUTCOME_COMMITTED,
    OUTCOME_CRASHED,
    OUTCOME_FAILED,
    Effect,
    FrameBuilder,
    Lane,
    SnapshotCounts,
    step_document,
)
from tidewater.harness.workloads import (
    BASE_DAY,
    TABLE_PROPERTIES,
    build_rows,
    day_ordinals,
    table_schema,
)
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.days import DAY_SPEC
from tidewater.meter.null import NullMeter
from tidewater.store.decorators import CountingStore, FaultyStore, VirtualClockStore
from tidewater.store.local import LocalStore

TABLE = "db.t"
WRITER_COUNT = 2
INTERLOPER = 1
"""Index of the writer that commits when a conflict fault fires."""
_FAULT_STEP_OPS: Mapping[FaultKind, str] = {
    FaultKind.CRASH_AFTER_DATA: "crash",
    FaultKind.CRASH_AFTER_MANIFESTS: "crash",
    FaultKind.CRASH_AFTER_COMMIT: "crash",
    FaultKind.AMBIGUOUS_COMMIT: "ambiguous-commit",
    FaultKind.AMBIGUOUS_THEN_OUTAGE: "ambiguous-commit",
    FaultKind.AMBIGUOUS_LOST: "ambiguous-commit",
    FaultKind.AMBIGUOUS_LATE: "ambiguous-commit",
    FaultKind.COMMIT_ERROR: "store-fault",
    FaultKind.CONFLICT: "conflict",
    FaultKind.STORE_TRANSIENT: "store-fault",
    FaultKind.STORE_PERMANENT: "store-fault",
    FaultKind.CLOCK_SKEW: "store-fault",
}


@dataclass(frozen=True, slots=True)
class EngineHandles:
    """Everything an engine under test is built from. All of it may inject faults."""

    catalog: Catalog
    store: ObjectStore
    clock: Clock
    ids: IdSource
    meter: Meter


EngineFactory = Callable[[EngineHandles], MaintenanceEngine]


@dataclass(frozen=True, slots=True)
class WorldConfig:
    seed: int = 0
    grace_ms: int = 3 * DAY_MS
    max_skew_ms: int = 5 * MINUTE_MS
    record_frames: bool = False
    full_checks: bool = False
    """Read every retained snapshot after every step, even when nothing stored changed."""
    readers: tuple[str, ...] = ("pyiceberg", "duckdb", "reference")
    sampled_readers: tuple[str, ...] = ("pyiceberg",)
    """Readers that take part only in thorough checks: after every maintenance step that
    changed the table, at every ``read`` operation and at every ``sample_every``-th other
    check (docs/adr/0034). The other readers read every checked state."""
    sample_every: int = 8


@dataclass(frozen=True, slots=True)
class StepResult:
    index: int
    step: Mapping[str, Any]
    violations: tuple[Violation, ...]
    skipped: bool


@dataclass(slots=True)
class Maintainer:
    label: str
    factory: EngineFactory
    handles: EngineHandles
    injector: FaultInjector
    clock: SkewedClock
    tally: RequestTally
    engine: MaintenanceEngine
    conflict_appends: list[_Interloper] = field(default_factory=list)
    listing_actions: list[Op] | None = None
    """What another client does during the next listings; None in a tier that does not see
    when a listing ends."""
    listings: list[Listing] = field(default_factory=list)
    """The complete listings of the current phase."""
    commits: list[OwnCommit] = field(default_factory=list)
    """The applied commits of the current phase. Like the listings, the model tier only."""


@dataclass(slots=True)
class Run:
    run_id: int
    maintainer: Maintainer
    request: MaintenanceRequest
    run: MaintenanceRun
    started_ms: int
    reachable_at_start: frozenset[str]
    created: set[int] = field(default_factory=set)
    removed: set[int] = field(default_factory=set)
    removed_at: dict[int, int] = field(default_factory=dict)
    """The time of the step after which each removed snapshot was first seen gone."""
    deleted: list[Deletion] = field(default_factory=list)
    puts_mark: int = 0
    """Length of the journal's list of written objects when the run started."""
    faults_mark: int = 0
    """How many faults the maintainer's injector had fired when the run started."""
    writer_commits: int = 0
    """How many writer snapshots existed when the run started."""
    overlapped: bool = False
    """Whether a run of another maintainer was in flight at the same time."""
    refs_seen: frozenset[str] = frozenset()
    """Ref names of the table when the run was last observed."""
    removed_refs: set[str] = field(default_factory=set)
    """Refs that were in the table when the run was last observed and are not any more."""
    landed: set[str] = field(default_factory=set)
    """Files of the snapshots the run has committed so far, and the metadata files of those
    commits. They belong to the table from then on, not to work in flight."""
    listings: list[Listing] = field(default_factory=list)
    commits: list[OwnCommit] = field(default_factory=list)
    """The complete listings and the applied commits of the run so far."""
    started_from: str = ""
    """The metadata file that was current when the run started."""
    expirable: frozenset[int] = frozenset()
    """Snapshots an expiry was asked to remove, as the table was when the run started."""


@dataclass(frozen=True, slots=True)
class _Staged:
    prepared: PreparedWrite
    rows: pa.Table
    at_ms: int


_Interloper = tuple[int, int, tuple[int, ...], Op | None]
_WORK_OUTCOMES = frozenset(
    {OutcomeKind.COMMITTED.value, OutcomeKind.CONFLICT.value, OutcomeKind.VALIDATION.value, OUTCOME_CRASHED}
)
"""Outcomes of a run that found work, whether or not the work reached the table."""
_CLEAN_OUTCOMES = frozenset({OutcomeKind.COMMITTED.value, OutcomeKind.NOTHING_TO_DO.value})


def _relax_sqlite(connection: Any, _record: Any) -> None:
    """The catalog database lives in a temp directory and needs no durability; fsync per
    commit is most of the cost of a step otherwise."""
    cursor = connection.cursor()
    cursor.execute("PRAGMA synchronous=OFF")
    cursor.execute("PRAGMA journal_mode=MEMORY")
    cursor.close()


def open_catalog(root: Path, store: ObjectStore, clock: Clock, ids: IdSource) -> SqlCatalog:
    """A SqlCatalog on SQLite under ``root`` whose table I/O goes through ``store`` and whose
    times, table UUIDs and metadata file names come from ``clock`` and ``ids``, whoever commits.
    Its tables are located under the fixed root, not under ``root`` (docs/adr/0097)."""
    catalog = compat.sql_catalog(
        "harness",
        f"sqlite:///{root}/catalog.db",
        VIRTUAL_WAREHOUSE,
        store,
        compat.Stamps(clock, ids),
        init_catalog_tables="false",
    )
    sqlalchemy.event.listen(catalog.engine, "connect", _relax_sqlite)
    catalog.create_tables()
    return catalog


def _rows_of(args: Mapping[str, Any]) -> pa.Table:
    first_key, count = int(args["first_key"]), int(args["rows"])
    offsets = list(args.get("days") or [0])
    days = [BASE_DAY + int(offsets[index % len(offsets)]) for index in range(count)]
    return build_rows(list(range(first_key, first_key + count)), [0] * count, days)


def create_table(raw_catalog: Any) -> None:
    """The namespace and the table under test, the same in both tiers."""
    raw_catalog.create_namespace("db")
    raw_catalog.create_table(TABLE, table_schema(), partition_spec=DAY_SPEC, properties=dict(TABLE_PROPERTIES))


def _sequence_in(state: TableState, snapshot_id: int) -> int:
    snapshot = state.metadata.snapshot_by_id(snapshot_id)
    return (snapshot.sequence_number or 0) if snapshot is not None else 0


def _snapshot_ids(state: TableState) -> set[int]:
    return {snapshot.snapshot_id for snapshot in state.metadata.snapshots}


class TableLostError(TidewaterError):
    """The current metadata file is missing or unreadable: the table is gone."""


class World:
    """A warehouse under test. Create one per run; call ``close`` when done.

    This class is the model tier. Another tier subclasses it and overrides the methods named
    in ``EXTENSION_POINTS`` and no others (docs/adr/0095); a test holds the engine tier to it.
    """

    EXTENSION_POINTS: ClassVar[frozenset[str]] = frozenset(
        {
            "_open",  # the catalog, stores, readers and writers
            "_maintainer",  # the handles of one engine under test
            "close",
            "_before_check",  # bring the journal up to date
            "_writer_for",  # who performs a writer step
            "_append_parts",  # how an append is split into commits
            "committed",  # how a writer's answer becomes a snapshot id
            "_advance",  # what else moves with the clock
            "_arm_fault",  # how a fault is injected
            "_faults_fired",  # where fired faults are counted
            "_fired_since",
            "_written_by",  # whether a run's writes are known by name
            "_settle",  # what ends with a run
            "_launch",  # how a request reaches the engine
            "_observe",  # what a phase is compared with
            "_lists_snapshots",  # whether outcomes name their snapshots
            "_abandon",
            "_finished",
        }
    )

    def __init__(
        self,
        root: Path,
        engines: Sequence[EngineFactory],
        config: WorldConfig | None = None,
        *,
        duckdb_reader: DuckDBReader | None = None,
        extra_readers: Sequence[Reader] = (),
    ) -> None:
        if not engines:
            raise UsageError("a world needs at least one engine under test")
        self.config = config if config is not None else WorldConfig()
        self.root = root
        self.clock = ManualClock()
        self.journal = StorageJournal()
        self.model = Model()
        self.steps: list[dict[str, Any]] = []
        self.frames: list[dict[str, Any]] = []
        self.ops: list[Op] = []
        self.on_step: Callable[[Mapping[str, Any]], None] | None = None
        """Hears of each step once it has been checked."""
        self.violations: list[Violation] = []
        self.table = TABLE
        self.refs: dict[str, worldops.TrackedRef] = {}
        self.ref_times: dict[int, int] = {}
        self.planted: dict[str, int] = {}
        """Files the harness wrote that nothing references: path and the time of writing."""
        self.neighbours: list[worldops.Neighbour] = []
        self.hostile_variants: set[str] = set()
        self.foreign_files: set[str] = set()
        self.facts: dict[str, int] = {}
        """What happened in this run that a scenario's subject may require (docs/adr/0037)."""
        self.observations: list[str] = []
        self._open(root, duckdb_reader, extra_readers)
        self._maintainers = [self._maintainer(index, factory) for index, factory in enumerate(engines)]
        self._begin_tracking()
        self._handlers = self._handler_table()

    def _begin_tracking(self) -> None:
        """What the world keeps between steps, as it is before the first one."""
        self._checks = 0
        self._runs: dict[int, Run] = {}
        self._staged: dict[int, _Staged] = {}
        self._writer_snapshots: set[int] = set()
        self._snapshot_order: dict[int, int] = {}
        self._frames = FrameBuilder()
        self._checked: tuple[str, int] | None = None
        self._next_key = 1
        self.step_index = 0
        self._notes: list[str] = []

    def _handler_table(self) -> dict[str, Callable[[Mapping[str, Any]], Effect]]:
        """The handler of every operation kind."""
        return {
            more_ops.OP_MOVE_REF: partial(worldops.move_ref, self),
            more_ops.OP_DROP_REF: partial(worldops.drop_ref, self),
            more_ops.OP_ROLLBACK: partial(worldops.rollback, self),
            more_ops.OP_PLANT: partial(worldops.plant, self),
            more_ops.OP_DROP_FILES: partial(worldops.drop_files, self),
            more_ops.OP_NEIGHBOUR: partial(worldops.neighbour, self),
            more_ops.OP_HOSTILE: partial(worldops.hostile, self),
            more_ops.OP_DURING_LISTING: self._arm_listing,
            op_kinds.OP_APPEND: self._append,
            op_kinds.OP_STAGE: self._stage,
            op_kinds.OP_COMMIT_STAGED: self._commit_staged,
            op_kinds.OP_DELETE: self._delete,
            op_kinds.OP_UPSERT: self._upsert,
            op_kinds.OP_START: self._start,
            op_kinds.OP_STEP: self._step,
            OP_FINISH: self._finish_run,
            op_kinds.OP_ADVANCE: self._advance,
            op_kinds.OP_TAG: self._tag,
            op_kinds.OP_BRANCH: self._branch,
            op_kinds.OP_ARM: self._arm,
            op_kinds.OP_READ: self._read,
        }

    # --- construction --------------------------------------------------------------------

    def _open(self, root: Path, duckdb_reader: DuckDBReader | None, extra_readers: Sequence[Reader]) -> None:
        """Create the warehouse, the table, the readers and the writers."""
        root.mkdir(parents=True, exist_ok=True)
        placement = Placement.at(root)
        self._base: ObjectStore = VirtualClockStore(PlacedStore(LocalStore(), placement), self.clock)
        self.store: ObjectStore = JournalStore(self._base, self.journal, "harness", self.clock)
        self.raw_catalog: Any = open_catalog(
            root, self.store, self.clock, SeededIds(derive_seed(self.config.seed, "catalog"))
        )
        create_table(self.raw_catalog)
        self.catalog = PyIcebergCatalog(self.raw_catalog, self.store)
        self.manifests = ManifestStore(self.store)
        self.reference_scan = ReferenceScan(self.store)
        duck = duckdb_reader if duckdb_reader is not None else DuckDBReader()
        self._owned_duckdb = duck if duckdb_reader is None else None
        available: Mapping[str, Reader] = {
            "pyiceberg": PyIcebergReader(self.store),
            "duckdb": PlacedDuckDBReader(duck, placement),
            "reference": ReferenceReader(self.store, self.manifests),
        }
        unknown = sorted(set(self.config.readers) - set(available))
        if unknown:
            raise UsageError(f"unknown readers {unknown}; known: {sorted(available)}")
        panel = [*(available[name] for name in self.config.readers), *extra_readers]
        sampled = frozenset(self.config.sampled_readers) if self.config.sample_every > 1 else frozenset()
        self.checker = Checker(self.store, panel, self.model, self.manifests, sampled)
        self.writers = [self._writer(index) for index in range(WRITER_COUNT)]

    def _writer(self, index: int) -> HarnessWriter:
        ids = SeededIds(derive_seed(self.config.seed, f"writer{index}"))
        return HarnessWriter(f"w{index}", self.catalog, self.store, self.clock, ids)

    def _maintainer(self, index: int, factory: EngineFactory) -> Maintainer:
        label = f"engine{index}"
        tally = RequestTally()
        conflict_appends: list[_Interloper] = []
        injector = FaultInjector(interloper=lambda: self._interlope(conflict_appends))
        actions: list[Op] = []
        listings: list[Listing] = []
        commits: list[OwnCommit] = []
        listed = partial(self._listing_ended, actions, listings)
        journaled = JournalStore(CountingStore(self._base, tally), self.journal, label, self.clock, listed)
        clock = SkewedClock(self.clock, self.config.max_skew_ms)
        handles = EngineHandles(
            catalog=JournalCatalog(
                self.catalog, partial(FaultyCatalog, injector=injector), commits, lambda: self.step_index
            ),
            store=FaultyStore(journaled, injector),
            clock=clock,
            ids=SeededIds(derive_seed(self.config.seed, label)),
            meter=NullMeter(),
        )
        engine = factory(handles)
        recorded = (conflict_appends, actions, listings, commits)
        return Maintainer(label, factory, handles, injector, clock, tally, engine, *recorded)

    def close(self) -> None:
        if self._owned_duckdb is not None:
            self._owned_duckdb.close()
        self.raw_catalog.close()

    # --- what generators and scenarios may look at ---------------------------------------

    @property
    def next_key(self) -> int:
        """The smallest key no append has used yet."""
        return self._next_key

    @property
    def engine_count(self) -> int:
        return len(self._maintainers)

    def engine_name(self, index: int = 0) -> str:
        return self._maintainers[index % len(self._maintainers)].engine.name

    def engine_version(self, index: int = 0) -> str:
        return self._maintainers[index % len(self._maintainers)].engine.version

    def runs_in_flight(self) -> list[int]:
        return sorted(self._runs)

    def staged_ids(self) -> list[int]:
        return sorted(self._staged)

    def state(self) -> TableState:
        """The table as the catalog has it now, loaded through the clean handle."""
        try:
            return self.catalog.load(TABLE)
        except (OSError, StoreError, ValueError) as err:
            raise TableLostError(f"the table can no longer be loaded: {type(err).__name__}: {err}") from err

    def partitions(self) -> list[str]:
        """Partition paths that hold live data files at the head of main."""
        snapshot = self.state().metadata.snapshot_by_name(MAIN_BRANCH)
        if snapshot is None:
            return []
        return sorted({entry.partition_path for entry in self.manifests.snapshot(snapshot).data_files})

    # --- applying operations -------------------------------------------------------------

    def apply(self, op: Op) -> StepResult:
        """Run one operation, record its step and check every invariant."""
        index = len(self.steps)
        self.step_index = index
        self._notes = []
        state: TableState | None = None
        try:
            effect = self._handlers[op.kind](op.args)
            by_maintainer = effect.lane == Lane.MAINTAINER
            self._before_check()
            state = self.state()
            found = self._check(index, state, force=effect.force_check, thorough=by_maintainer)
            violations = [*effect.violations, *found]
            counts = self._counts(state, effect.snapshot_id)
        except TableLostError as err:
            effect = Effect(Lane.STORAGE, "read", "harness", outcome=OUTCOME_FAILED, reason=str(err))
            violations = [Violation(InvariantId.I3.value, index, str(err))]
            counts = SnapshotCounts()
        if self._notes:
            effect.reason = "; ".join(filter(None, [effect.reason, *self._notes]))
        document = step_document(
            index,
            effect,
            sim_time_ms=self.clock.now_ms(),
            snapshot_seq=self._snapshot_order.get(effect.snapshot_id) if effect.snapshot_id is not None else None,
            counts=counts,
            violation=bool(violations),
        )
        self.ops.append(op)
        self.steps.append(document)
        self.violations.extend(violations)
        if self.on_step is not None:
            self.on_step(document)
        changed = effect.snapshot_id is not None or effect.deleted_objects or index == 0
        if self.config.record_frames and state is not None and changed:
            self.frames.append(self._frame(state, document))
        return StepResult(index=index, step=document, violations=tuple(violations), skipped=effect.skipped)

    def _before_check(self) -> None:
        """Extension point: bring what the harness knows of storage up to date before a check."""

    def _check(self, step: int, state: TableState, *, force: bool, thorough: bool) -> list[Violation]:
        for snapshot in by_sequence(state):
            self._snapshot_order.setdefault(snapshot.snapshot_id, len(self._snapshot_order) + 1)
        for snapshot_id in self.checker.adopt(state, step):
            self._intermediate_seen(snapshot_id, step)
        fingerprint = (state.metadata_location, self.journal.mutations)
        mutated = self._checked is not None and self._checked[1] != self.journal.mutations
        reread_all = force or self.config.full_checks or mutated
        if fingerprint == self._checked and not reread_all:
            return []
        self._checks += 1
        sampled_in = self._checks % max(self.config.sample_every, 1) == 0
        violations = self.checker.check(
            state, step, reread_all=reread_all, thorough_new=thorough or sampled_in, thorough_all=force
        )
        violations.extend(worldops.check_refs(self, state, step))
        if self.neighbours and (mutated or force or self._checked is None):
            violations.extend(worldops.check_neighbours(self, step))
        self._checked = fingerprint
        return violations

    def _intermediate_seen(self, snapshot_id: int, step: int) -> None:
        """Record once per engine that it leaves intermediate snapshots in the metadata."""
        self.facts["intermediate-snapshots"] = self.facts.get("intermediate-snapshots", 0) + 1
        if self.facts["intermediate-snapshots"] == 1:
            self.observations.append(
                f"step {step}: snapshot {snapshot_id} was committed together with a later snapshot of the same "
                "catalog commit and never headed a ref; its rows are not compared with the model"
            )

    def _counts(self, state: TableState, snapshot_id: int | None) -> SnapshotCounts:
        snapshot = state.metadata.snapshot_by_id(snapshot_id) if snapshot_id is not None else None
        if snapshot is None or snapshot.summary is None:
            return SnapshotCounts()
        summary = snapshot.summary.additional_properties
        return SnapshotCounts(
            added_data_files=int(summary.get("added-data-files", 0)),
            added_delete_files=int(summary.get("added-delete-files", 0)),
            removed_data_files=int(summary.get("deleted-data-files", 0)),
            removed_delete_files=int(summary.get("removed-delete-files", 0)),
        )

    def _frame(self, state: TableState, document: dict[str, Any]) -> dict[str, Any]:
        snapshot = state.metadata.snapshot_by_name(MAIN_BRANCH)
        tallies = [maintainer.tally for maintainer in self._maintainers]
        if snapshot is None:
            return self._frames.frame(document, None, [], tallies)
        try:
            files = self.manifests.snapshot(snapshot)
            return self._frames.frame(document, files, self.reference_scan.scan(files), tallies)
        except (TidewaterError, pa.ArrowException, KeyError, ValueError):
            # The table is broken; the invariant checks report why. The frame shows it empty.
            return self._frames.frame(document, None, [], tallies)

    # --- writer operations ---------------------------------------------------------------

    def _writer_for(self, kind: str, args: Mapping[str, Any]) -> Writer:
        """Extension point: the writer that performs a writer step of ``kind``."""
        del kind
        return self._harness_writer(args)

    def _harness_writer(self, args: Mapping[str, Any]) -> HarnessWriter:
        return self.writers[int(args.get("writer", 0)) % WRITER_COUNT]

    def _append_parts(
        self, writer: Writer, args: Mapping[str, Any], rows: pa.Table
    ) -> Iterator[tuple[pa.Table, WriteResult]]:
        """Extension point: append ``rows`` in one or more commits; each part with its answer."""
        del writer
        harness = self._harness_writer(args)
        if args.get("via") == VIA_PYICEBERG:
            yield rows, harness.append_pyiceberg(TABLE, rows)
        else:
            yield rows, harness.append_files(TABLE, rows, int(args.get("files", 1)))

    def _snapshot_of(self, writer: Writer, result: WriteResult) -> int | None:
        """The snapshot a writer's operation left in the table. A harness writer's operation is
        looked for by its marker, whatever the commit answered; another writer's answer is taken."""
        if isinstance(writer, HarnessWriter):
            return find_op_snapshot(self.state(), writer.last_op_id)
        return result.snapshot_id if result.committed else None

    def committed(self, writer: Writer, result: WriteResult, effect: Effect) -> int | None:
        """Record on ``effect`` whether the writer's operation is in the table; its snapshot id."""
        snapshot_id = self._snapshot_of(writer, result)
        if snapshot_id is None:
            effect.outcome = result.reason or OUTCOME_FAILED
            return None
        self._writer_snapshots.add(snapshot_id)
        effect.outcome = OUTCOME_COMMITTED
        effect.snapshot_id = snapshot_id
        return snapshot_id

    def _append(self, args: Mapping[str, Any]) -> Effect:
        writer = self._writer_for(op_kinds.OP_APPEND, args)
        effect = Effect(Lane.WRITER, "append", writer.name)
        rows = _rows_of(args)
        if set(rows.column(KEY).to_pylist()) & set(self.model.live_keys()):
            return effect.skip("keys already live")
        self._next_key = max(self._next_key, rows.column(KEY).to_pylist()[-1] + 1)
        for part, result in self._append_parts(writer, args, rows):
            snapshot_id = self.committed(writer, result, effect)
            if snapshot_id is None:
                break
            self.model.apply_append(part, snapshot_id, self.step_index)
        return effect

    def _appended(self, writer: HarnessWriter, result: WriteResult, rows: pa.Table, effect: Effect) -> None:
        self._next_key = max(self._next_key, rows.column(KEY).to_pylist()[-1] + 1)
        snapshot_id = self.committed(writer, result, effect)
        if snapshot_id is not None:
            self.model.apply_append(rows, snapshot_id, self.step_index)

    def _stage(self, args: Mapping[str, Any]) -> Effect:
        writer = self.writers[0]
        effect = Effect(Lane.WRITER, "append", writer.name, reason="staged: files written, commit pending")
        staged_id = int(args["id"])
        rows = _rows_of(args)
        if staged_id in self._staged or set(rows.column(KEY).to_pylist()) & set(self.model.live_keys()):
            return effect.skip("already staged or keys already live")
        prepared = writer.prepare_append(TABLE, rows, int(args.get("files", 1)))
        self._next_key = max(self._next_key, rows.column(KEY).to_pylist()[-1] + 1)
        self._staged[staged_id] = _Staged(prepared, rows, self.clock.now_ms())
        return effect

    def _commit_staged(self, args: Mapping[str, Any]) -> Effect:
        writer = self.writers[0]
        effect = Effect(Lane.WRITER, "append", writer.name)
        staged = self._staged.pop(int(args["id"]), None)
        if staged is None:
            return effect.skip("nothing staged under this id")
        self._appended(writer, writer.commit_prepared(TABLE, staged.prepared), staged.rows, effect)
        return effect

    def _live(self, args: Mapping[str, Any]) -> list[int]:
        live = set(self.model.live_keys())
        return sorted(key for key in {int(key) for key in args["keys"]} if key in live)

    def _delete(self, args: Mapping[str, Any]) -> Effect:
        writer = self._writer_for(op_kinds.OP_DELETE, args)
        effect = Effect(Lane.WRITER, "delete", writer.name)
        keys = self._live(args)
        if not keys:
            return effect.skip("no live key to delete")
        result = writer.delete(TABLE, keys, DeleteMode(args.get("mode", DeleteMode.POSITION.value)))
        if result.reason == REASON_NO_ROWS:
            # The model holds the keys and the table does not: the content check reports it.
            effect.outcome = REASON_NO_ROWS
            return effect
        snapshot_id = self.committed(writer, result, effect)
        if snapshot_id is not None:
            self.model.apply_delete(keys, snapshot_id, self.step_index)
        return effect

    def _upsert(self, args: Mapping[str, Any]) -> Effect:
        writer = self._writer_for(op_kinds.OP_UPSERT, args)
        effect = Effect(Lane.WRITER, "upsert", writer.name)
        keys = self._live(args)
        if not keys:
            return effect.skip("no live key to upsert")
        rows = self._next_revisions(keys)
        result = writer.upsert(TABLE, rows, DeleteMode(args.get("mode", DeleteMode.POSITION.value)))
        snapshot_id = self.committed(writer, result, effect)
        if snapshot_id is not None:
            self.model.apply_upsert(rows, snapshot_id, self.step_index)
        return effect

    def _next_revisions(self, keys: Sequence[int]) -> pa.Table:
        """The rows of ``keys`` as the model has them, one revision later."""
        current = self.model.rows_for(keys)
        revs = [rev + 1 for rev in current.column(REV).to_pylist()]
        return build_rows(current.column(KEY).to_pylist(), revs, day_ordinals(current).to_pylist())

    def _interlope(self, conflict_appends: list[_Interloper]) -> None:
        """Another client acts first: called by the injector inside the maintainer's commit."""
        if not conflict_appends:
            return
        first_key, count, delete_keys, action = conflict_appends.pop(0)
        if action is not None:
            self._interloping_action(action, "between load and commit")
            return
        writer = self.writers[INTERLOPER]
        if delete_keys:
            self._interloping_delete(writer, delete_keys)
            return
        rows = _rows_of({"first_key": first_key, "rows": count})
        if set(rows.column(KEY).to_pylist()) & set(self.model.live_keys()):
            return
        effect = Effect(Lane.WRITER, "append", writer.name)
        self._appended(writer, writer.append_files(TABLE, rows, 1), rows, effect)
        self._notes.append(f"conflict injected: {writer.name} committed snapshot {effect.snapshot_id} first")

    def _listing_ended(self, actions: list[Op], listings: list[Listing], paths: tuple[str, ...]) -> None:
        """A maintainer's listing has returned everything: the other client acts, then the
        maintainer learns that the listing is complete."""
        if actions:
            self._interloping_action(actions.pop(0), "during the listing")
        listings.append(Listing(paths, self.state().metadata_location))

    def _interloping_action(self, action: Op, when: str) -> None:
        """Any writer or ref operation, done by the other client; the model follows as usual."""
        args = {**action.args, "writer": INTERLOPER} if "writer" in action.args else action.args
        effect = self._handlers[action.kind](args)
        what = effect.reason or effect.outcome
        self._notes.append(f"{when}, another client did {action.kind}: {what}")

    def _interloping_delete(self, writer: HarnessWriter, delete_keys: tuple[int, ...]) -> None:
        keys = self._live({"keys": delete_keys})
        if not keys:
            return
        effect = Effect(Lane.WRITER, "delete", writer.name)
        result = writer.delete(TABLE, keys, DeleteMode.POSITION)
        snapshot_id = self.committed(writer, result, effect) if result.reason != REASON_NO_ROWS else None
        if snapshot_id is not None:
            self.model.apply_delete(keys, snapshot_id, self.step_index)
            self._notes.append(f"conflict injected: {writer.name} deleted {len(keys)} row(s) in snapshot {snapshot_id}")

    # --- refs, clock, faults, reads ------------------------------------------------------

    def _advance(self, args: Mapping[str, Any]) -> Effect:
        amount = int(args["ms"])
        effect = Effect(Lane.STORAGE, "advance-clock", "harness", amount_ms=amount)
        started = [run.started_ms for run in self._runs.values()] + [staged.at_ms for staged in self._staged.values()]
        too_long = bool(started) and self.clock.now_ms() + amount - min(started) > self.config.grace_ms // 2
        if too_long and not args.get("force"):
            effect.amount_ms = 0
            return effect.skip("work in flight would outlive half the grace window")
        self.clock.advance(amount)
        return effect

    def _tag(self, args: Mapping[str, Any]) -> Effect:
        return worldops.set_ref(self, args, "tag")

    def _branch(self, args: Mapping[str, Any]) -> Effect:
        return worldops.set_ref(self, args, "branch")

    def _arm(self, args: Mapping[str, Any]) -> Effect:
        kind = FaultKind(args["fault"])
        maintainer = self._maintainers[int(args.get("engine", 0)) % len(self._maintainers)]
        effect = Effect(Lane.STORAGE, _FAULT_STEP_OPS[kind], maintainer.engine.name)
        return self._arm_fault(kind, maintainer, args, effect)

    def _arm_fault(self, kind: FaultKind, maintainer: Maintainer, args: Mapping[str, Any], effect: Effect) -> Effect:
        """Extension point: arm ``kind`` for ``maintainer`` and say on ``effect`` what was armed."""
        effect.reason = f"armed: {kind.value}"
        if kind is FaultKind.CLOCK_SKEW:
            bound = self.config.max_skew_ms
            maintainer.clock.set_skew(max(-bound, min(bound, int(args.get("skew_ms", 0)))))
            effect.reason = f"clock skew set to {maintainer.clock.skew_ms} ms"
            return effect
        then = tuple(FaultKind(name) for name in args.get("then") or ())
        for _ in range((kind, *then).count(FaultKind.CONFLICT)):
            deletes = tuple(int(key) for key in args.get("delete_keys") or ())
            action = Op.from_json(args["action"]) if args.get("action") else None
            first_key = int(args.get("first_key", self._next_key))
            maintainer.conflict_appends.append((first_key, int(args.get("rows", 1)), deletes, action))
            self._next_key = max(self._next_key, first_key + int(args.get("rows", 1)))
        store_op = StoreOp(args["store_op"]) if args.get("store_op") else None
        maintainer.injector.arm(
            ArmedFault(
                kind,
                int(args.get("count", 1)),
                store_op,
                str(args.get("path_part", "")),
                then,
                int(args.get("late_loads", LATE_AFTER_LOADS)),
            )
        )
        if then:
            effect.reason += ", then " + ", ".join(name.value for name in then)
        return effect

    def _arm_listing(self, args: Mapping[str, Any]) -> Effect:
        maintainer = self._maintainers[int(args.get("engine", 0)) % len(self._maintainers)]
        effect = Effect(Lane.STORAGE, "conflict", maintainer.engine.name)
        if maintainer.listing_actions is None:
            return effect.skip("model tier only: this tier does not see when a listing ends")
        action = Op.from_json(args["action"])
        maintainer.listing_actions.append(action)
        effect.reason = f"armed: {action.kind} by another client during the next listing"
        return effect

    def _read(self, args: Mapping[str, Any]) -> Effect:
        del args
        return Effect(Lane.STORAGE, "read", "harness", force_check=True)

    # --- maintenance ---------------------------------------------------------------------

    def _start(self, args: Mapping[str, Any]) -> Effect:
        maintainer = self._maintainers[int(args.get("engine", 0)) % len(self._maintainers)]
        kind = OpKind(args["op"])
        effect = Effect(Lane.MAINTAINER, kind.value, maintainer.engine.name, reason="started")
        run_id = int(args["run"])
        if run_id in self._runs:
            return effect.skip("a run with this id is in flight")
        if kind not in maintainer.engine.capabilities():
            effect.outcome = OutcomeKind.UNSUPPORTED.value
            effect.reason = f"{maintainer.engine.name} does not offer {kind.value}"
            return effect
        partitions = tuple(args["partitions"]) if args.get("partitions") is not None else None
        request = MaintenanceRequest(TABLE, kind, partitions, dict(args.get("options") or {}))
        try:
            run = self._launch(maintainer, request)
        except Exception as err:  # noqa: BLE001 - the engine under test may raise anything; it is recorded
            effect.outcome = OUTCOME_FAILED
            effect.reason = f"start raised {type(err).__name__}: {err}"
            return effect
        state = self.state()
        started = Run(
            run_id,
            maintainer,
            request,
            run,
            self.clock.now_ms(),
            self._reachable(state) if kind is OpKind.ORPHANS else frozenset(),
            puts_mark=len(self.journal.puts),
            faults_mark=self._faults_fired(maintainer),
            writer_commits=len(self._writer_snapshots),
            refs_seen=frozenset(state.metadata.refs),
            started_from=state.metadata_location,
            expirable=self._expirable(request, state, self.clock.now_ms()),
        )
        for other in self._runs.values():
            if other.maintainer is not maintainer:
                other.overlapped = started.overlapped = True
        self._runs[run_id] = started
        return effect

    def _expirable(self, request: MaintenanceRequest, state: TableState, at_ms: int) -> frozenset[int]:
        """The snapshots of ``state`` an expiry started at ``at_ms`` was asked to remove."""
        if request.op is not OpKind.EXPIRE:
            return frozenset()
        return history.expirable(state, request.options, at_ms - self.config.max_skew_ms)

    def _faults_fired(self, maintainer: Maintainer) -> int:
        return len(maintainer.injector.fired)

    def _fired_since(self, run: Run) -> list[FaultKind]:
        """The faults that fired on the run's maintainer since the run started."""
        return list(run.maintainer.injector.fired[run.faults_mark :])

    def _written_by(self, run: Run) -> frozenset[str] | None:
        """Objects the run's maintainer wrote since the run started; None when writes are not seen."""
        label = run.maintainer.label
        return frozenset(path for path, by in self.journal.puts[run.puts_mark :] if by == label)

    def _settle(self, run: Run) -> None:
        """The run is over: what its faults still hold is resolved before the run is observed."""
        run.maintainer.injector.run_ended()

    def _launch(self, maintainer: Maintainer, request: MaintenanceRequest) -> MaintenanceRun:
        """Hand the request to the engine under test."""
        return maintainer.engine.start(request)

    def _reachable(self, state: TableState) -> frozenset[str]:
        files, _violations = self.checker.files(state, self.step_index)
        return frozenset(reachable_objects(state, files.values()))

    def _step(self, args: Mapping[str, Any]) -> Effect:
        return self._drive(args, to_end=False)

    def _finish_run(self, args: Mapping[str, Any]) -> Effect:
        return self._drive(args, to_end=True)

    def _drive(self, args: Mapping[str, Any], *, to_end: bool) -> Effect:
        run = self._runs.get(int(args["run"]))
        if run is None:
            return Effect(Lane.MAINTAINER, "read", "harness").skip("no such run in flight")
        effect = Effect(Lane.MAINTAINER, run.request.op.value, run.maintainer.engine.name)
        seen = _snapshot_ids(self.state())
        while not self._one_phase(run, effect, seen) and to_end:
            pass
        return effect

    def _one_phase(self, run: Run, effect: Effect, seen: set[int]) -> bool:
        """Run one phase. True when the run is over (finished, crashed or failed). ``seen`` holds
        the snapshots of the table before the phase and, on return, those after it."""
        before = set(seen)
        mark = len(self.journal.deletions)
        try:
            phase = run.run.step()
            outcome = run.run.outcome() if phase is None else None
        except SimulatedCrash as crash:
            self._settle(run)
            self._ended(run, effect, self._observe(run, before, mark, effect), OUTCOME_CRASHED)
            self._abandon(run, effect, OUTCOME_CRASHED, str(crash))
            return True
        except Exception as err:  # noqa: BLE001 - the engine under test may raise anything; it is recorded
            self._settle(run)
            self._ended(run, effect, self._observe(run, before, mark, effect), OUTCOME_FAILED)
            self._abandon(run, effect, OUTCOME_FAILED, f"{type(err).__name__}: {err}")
            return True
        finally:
            run.maintainer.injector.end_outage()
        if phase is None:
            self._settle(run)
        state = self._observe(run, before, mark, effect)
        seen.clear()
        seen.update(_snapshot_ids(state))
        if phase is not None:
            effect.phase = phase.value
            return False
        if outcome is not None:
            self._finished(run, outcome, effect, state)
        return True

    def _observe(self, run: Run, before: set[int], mark: int, effect: Effect) -> TableState:
        """Attribute new snapshots, removed snapshots and deletes of this phase to the run.
        Returns the table as it is after the phase, loaded once."""
        state = self.state()
        now = _snapshot_ids(state)
        created = now - before - self._writer_snapshots
        run.created |= created
        run.removed |= before - now
        for snapshot_id in before - now:
            run.removed_at.setdefault(snapshot_id, self.clock.now_ms())
        refs_now = frozenset(state.metadata.refs)
        run.removed_refs |= run.refs_seen - refs_now
        run.refs_seen = refs_now
        mine = [d for d in self.journal.deletions[mark:] if d.by == run.maintainer.label]
        run.deleted.extend(mine)
        effect.deleted_objects += sum(1 for d in mine if d.created_ms is not None)
        if created:
            effect.snapshot_id = max(created, key=partial(_sequence_in, state))
            self._note_landed(run, state, created)
        effect.violations.extend(
            i4_orphan_safety(
                self.step_index,
                mine,
                orphan_run=run.request.op is OpKind.ORPHANS,
                grace_ms=self._grace(run) - self.config.max_skew_ms,
                in_flight=self._in_flight(run),
            )
        )
        self._take_journal(run)
        location = state.metadata.location
        effect.violations.extend(
            worldops.outside_deletes(self.step_index, mine, location, frozenset(self.foreign_files))
        )
        return state

    def _take_journal(self, run: Run) -> None:
        """What the maintainer listed and committed in this phase belongs to the run."""
        run.listings.extend(run.maintainer.listings)
        run.commits.extend(run.maintainer.commits)
        run.maintainer.listings.clear()
        run.maintainer.commits.clear()

    def _named_while_referenced(self, run: Run, outcome: Outcome, state: TableState) -> frozenset[str]:
        """Files the outcome names for removal although the table has referenced them ever
        since the metadata the run had to judge them by."""
        named = (*outcome.files_removed, *(path for group in outcome.groups for path in group.files_removed))
        judge = history.NamedFiles(self.store, state, self._reachable)
        wrong: frozenset[str] = frozenset()
        if run.request.op is OpKind.EXPIRE:
            wrong = judge.after_commit(named, run.commits)
        elif run.request.op is OpKind.ORPHANS:
            wrong = judge.after_listing(named, run.listings)
        if judge.unread:
            worldops.note_unjudged(self, "the files it named for removal (I8)")
        return wrong

    def _left_behind(self, run: Run, state: TableState) -> frozenset[int]:
        """Snapshots the expiry had to remove by every version of the table from its start to
        its last commit, or to its end when it committed nothing, and that are still there."""
        left = run.expirable & _snapshot_ids(state)
        if not left:
            return left
        seen = history.versions(self.store, state, run.started_from)
        if not seen:
            worldops.note_unjudged(self, "the snapshots it left (I9)")
            return frozenset()
        locations = [version.metadata_location for version in seen]
        own = run.commits[-1].after.metadata_location if run.commits else None
        for version in seen[: locations.index(own) if own in locations else None]:
            left &= self._expirable(run.request, version, run.started_ms)
        return left

    def window_open(self, name: str, tracked: worldops.TrackedRef) -> bool:
        """Whether an expiry in flight removed the ref unseen and has yet to say how it ended."""
        return any(self._dropped_unseen(run, name, tracked) for run in self._runs.values())

    def _dropped_unseen(self, run: Run, name: str, tracked: worldops.TrackedRef) -> bool:
        return run.request.op is OpKind.EXPIRE and any(
            history.dropped_unseen(self.store, commit, name, tracked.snapshot_id, tracked.step)
            for commit in run.commits
        )

    def _ended(self, run: Run, effect: Effect, state: TableState, outcome: str) -> None:
        """The run is over, one way or another: what it did is counted, and the refs it removed
        unseen are judged by how it ended."""
        self._note_facts(run, outcome)
        lost = [name for name in sorted(self.refs) if name not in state.metadata.refs]
        unseen = [name for name in lost if self._dropped_unseen(run, name, self.refs[name])]
        effect.violations.extend(worldops.judge_unseen_losses(self, unseen, run.deleted, outcome))

    def _note_landed(self, run: Run, state: TableState, created: set[int]) -> None:
        """Record the files of the snapshots the run has just committed.

        A run may commit more than once (a compaction commits group by group) and go on. A
        snapshot it committed is a snapshot of the table like any other: once it is old
        enough another run may expire it and delete its manifest list. Only what the run
        has written and not yet committed is work in flight.
        """
        if self._written_by(run) is None:
            return
        run.landed.add(state.metadata_location)
        for snapshot_id in created:
            snapshot = state.metadata.snapshot_by_id(snapshot_id)
            if snapshot is None:
                continue
            files = self.manifests.snapshot(snapshot)
            run.landed.add(files.manifest_list)
            run.landed.update(manifest.path for manifest in files.manifests)
            run.landed.update(entry.path for entry in files.entries)

    def _in_flight(self, run: Run) -> dict[str, int]:
        """Files of work that has not committed yet: staged appends, and what the other
        maintenance runs in flight have written and not committed (docs/adr/0032)."""
        in_flight = {path: staged.at_ms for staged in self._staged.values() for path in staged.prepared.paths}
        for other in self._runs.values():
            if other is run or other.maintainer is run.maintainer:
                continue
            for path in self._written_by(other) or ():
                if path not in other.landed:
                    in_flight.setdefault(path, other.started_ms)
        return in_flight

    def _grace(self, run: Run) -> int:
        return int(run.request.options.get("grace_ms", self.config.grace_ms))

    def _abandon(self, run: Run, effect: Effect, outcome: str, reason: str) -> None:
        """The process is gone: forget the run and start a fresh engine, as a restart would."""
        effect.outcome = outcome
        effect.reason = reason
        self._runs.pop(run.run_id, None)
        maintainer = run.maintainer
        maintainer.engine = maintainer.factory(maintainer.handles)

    def _finished(self, run: Run, outcome: Any, effect: Effect, state: TableState) -> None:
        self._runs.pop(run.run_id, None)
        effect.outcome = outcome.kind.value
        effect.reason = outcome.reason
        written = self._written_by(run)
        existing = frozenset(d.path for d in run.deleted if d.created_ms is not None)
        owns_files = run.request.op in (OpKind.COMPACT, OpKind.DANGLING)
        observed = ObservedRun(
            op=run.request.op,
            created_snapshots=frozenset(run.created),
            removed_snapshots=frozenset(run.removed),
            removed_refs=frozenset(run.removed_refs),
            deleted_paths=frozenset(d.path for d in run.deleted),
            still_present=frozenset(path for path in outcome.files_deleted if self.store.exists(path)),
            lists_snapshots=self._lists_snapshots(run.maintainer.engine),
            foreign_deletes=(existing - written) if written is not None else (frozenset() if owns_files else existing),
            ambiguous_fired=any(kind in AMBIGUOUS_KINDS for kind in self._fired_since(run)),
            named_while_referenced=self._named_while_referenced(run, outcome, state),
        )
        self._ended(run, effect, state, outcome.kind.value)
        if run.request.op is OpKind.EXPIRE:
            gone = {snapshot_id: run.removed_at.get(snapshot_id, run.started_ms) for snapshot_id in run.removed}
            effect.violations.extend(worldops.young_expired(self, gone, run.request.options))
        effect.violations.extend(i8_honest_outcome(self.step_index, outcome, observed))
        cleaned = outcome.kind in (OutcomeKind.COMMITTED, OutcomeKind.NOTHING_TO_DO)
        if cleaned:
            effect.violations.extend(i9_expired(self.step_index, self._left_behind(run, state)))
        if run.request.op is OpKind.ORPHANS and cleaned and run.request.options.get("allow_delete", True):
            effect.violations.extend(self._reclamation(run, state))

    def _note_facts(self, run: Run, outcome: str) -> None:
        """Count what the finished run did, for the subject checks of scenarios."""
        op = run.request.op.value
        worked = bool(run.created) or outcome in _WORK_OUTCOMES
        names = [f"fault:{kind.value}" for kind in self._fired_since(run)]
        names += [f"{op}:committed"] if run.created else []
        names += [f"{op}:removed-snapshot"] if run.removed else []
        names += [f"{op}:deleted"] if any(d.created_ms is not None for d in run.deleted) else []
        names += [f"{op}:raced"] if worked and len(self._writer_snapshots) > run.writer_commits else []
        names += ["maintainers:overlapped"] if worked and run.overlapped else []
        if run.request.op is OpKind.ORPHANS:
            gone = {d.path for d in run.deleted if d.created_ms is not None}
            names += ["orphans:removed-planted"] if gone & set(self.planted) else []
            grace = self._grace(run) - self.config.max_skew_ms
            young = [path for path, at_ms in self.planted.items() if run.started_ms - at_ms < grace]
            kept = [path for path in young if path not in gone and self.store.exists(path)]
            names += ["orphans:kept-planted"] if kept and outcome in _CLEAN_OUTCOMES else []
        for name in names:
            self.facts[name] = self.facts.get(name, 0) + 1

    def _lists_snapshots(self, engine: MaintenanceEngine) -> bool:
        """Whether the engine's outcomes name the snapshots a run committed."""
        del engine
        return True

    def _reclamation(self, run: Run, state: TableState) -> list[Violation]:
        """I9: nothing unreachable and old enough at the start of the cleanup is left behind."""
        cutoff = run.started_ms - self._grace(run) - self.config.max_skew_ms
        location = state.metadata.location.rstrip("/") + "/"
        reachable = self._reachable(state) | run.reachable_at_start
        in_flight = frozenset(path for staged in self._staged.values() for path in staged.prepared.paths)
        leaks = find_leaks(self.store.list(location), reachable, cutoff, in_flight)
        return i9_reclamation(self.step_index, leaks)
