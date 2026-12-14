"""The engine tier: the same operations and checks as ``harness.world``, on the local stack.

The table lives in a REST catalog and an S3 store behind the counting proxies
(``tidewater.stack``). Writers are the adapters (DuckDB for appends and position deletes,
PyIceberg for appends of the second writer) and the harness writer for equality deletes.
Every engine runs as a black box in its own thread, Tidewater included:

- A run is started and parked at the S3 proxy's hold gate on its first write (a data file
  PUT for compaction, the first delete for the other operations). ``step`` operations leave
  it parked, so writer commits land while the engine holds a stale plan; ``finish`` releases
  it.
- Faults come from the catalog proxy: a 409 on the commit, a 5xx after the commit was
  applied, a dropped connection after the commit was applied. A black box cannot be killed
  between two of its own steps, so the crash faults become "every commit attempt is
  refused", which leaves the same thing behind: written files and no commit.
- Engines run on the wall clock. ``advance`` moves only the harness's own clock; the age
  thresholds handed to an engine are shortened by the time advanced so far.
- Deletes are taken from the S3 proxy's records and attributed to the run that was driven
  in that step.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import pyarrow as pa
from pyiceberg.catalog import load_catalog

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.iceberg_go import IcebergGoEngine
from tidewater.adapters.pyiceberg_engine import PyIcebergEngine
from tidewater.adapters.readers import DuckDBReader as StackDuckDBReader
from tidewater.adapters.readers import PyIcebergReader as StackPyIcebergReader
from tidewater.adapters.writers import DuckDBWriter, PyIcebergWriter
from tidewater.adapters.zamboni import ZamboniEngine
from tidewater.core.errors import EnvironmentProblemError, ReaderUnsupportedError, ReadFailedError, UsageError
from tidewater.core.fakes import NullMeter, SeededIds
from tidewater.core.outcome import Outcome
from tidewater.core.protocols import (
    OPTION_OLDER_THAN_AGE_MS,
    OPTION_OLDER_THAN_TIMESTAMP_MS,
    Clock,
    DeleteMode,
    MaintenanceEngine,
    MaintenanceRequest,
    MaintenanceRun,
    Reader,
    TableState,
    Writer,
    WriteResult,
)
from tidewater.core.types import ObjectInfo, OpKind, Phase
from tidewater.harness import ops as more_ops
from tidewater.harness.canonical import KEY
from tidewater.harness.checker import Checker
from tidewater.harness.faults import FaultInjector, FaultKind, SkewedClock
from tidewater.harness.invariants import Violation
from tidewater.harness.journal import Deletion, RequestTally
from tidewater.harness.manifests import ManifestStore
from tidewater.harness.ops import VIA_PYICEBERG
from tidewater.harness.readers import DuckDBReader, ReferenceReader, ReferenceScan
from tidewater.harness.reference import reference_engine
from tidewater.harness.rng import derive_seed
from tidewater.harness.run import RunResult, Script, result_of
from tidewater.harness.testwriter import HarnessWriter
from tidewater.harness.timeline import LANE_STORAGE, LANE_WRITER, OUTCOME_COMMITTED, OUTCOME_FAILED, Effect
from tidewater.harness.workloads import MS_PER_DAY, TABLE_PROPERTIES, partition_spec, table_schema
from tidewater.harness.world import (
    _FAULT_STEP_OPS,
    TABLE,
    WRITER_COUNT,
    EngineFactory,
    EngineHandles,
    World,
    WorldConfig,
    _Maintainer,
    _rows_of,
    _Run,
)
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.stack.catalog_proxy import Fault
from tidewater.stack.catalog_proxy import FaultKind as ProxyFault
from tidewater.stack.forward import ProxiedRequest
from tidewater.stack.proxy import Hold, split_path
from tidewater.stack.stack import Endpoints, Stack, Warehouse
from tidewater.store.clock import SystemClock
from tidewater.store.s3 import S3Store

ENGINE_CLIENT = "engine"
WRITER_CLIENT = "writer"
READER_CLIENT = "reader"
TIDEWATER = "tidewater"
TIMESTAMP_ONLY = frozenset({"pyiceberg"})
"""Engines whose adapter takes the expiry cutoff as an absolute time only."""
HELD_STEPS = 8
"""How many ``step`` calls leave a parked run parked. The next call releases it."""
HOLD_TIMEOUT_S = 600.0
PARK_WAIT_S = 300.0
RUN_TIMEOUT_S = 900.0
REFUSE_EVERY_COMMIT = 1000
READ_ATTEMPTS = 2
UNKNOWN_STATE_STATUS = 500
"""The REST specification's "commit state is unknown" answers are 500, 502 and 504 (docs/adr/0039)."""
FACT_CRASH_AS_CONFLICT = "engine-tier:crash-as-conflict"
_CRASH_KINDS = frozenset({FaultKind.CRASH_AFTER_DATA, FaultKind.CRASH_AFTER_MANIFESTS, FaultKind.CRASH_AFTER_COMMIT})
_REQUIRED = ("k", "ts", "rev")
_COMMIT_FAULTS: Mapping[FaultKind, tuple[ProxyFault, int, str]] = {
    FaultKind.CONFLICT: (ProxyFault.DEFINITE_CONFLICT, 1, "the next commit is answered 409"),
    FaultKind.AMBIGUOUS_COMMIT: (ProxyFault.AMBIGUOUS_STATUS, 1, "the next commit is applied and answered"),
    FaultKind.AMBIGUOUS_THEN_OUTAGE: (
        ProxyFault.AMBIGUOUS_DROP,
        1,
        "the next commit is applied and the connection is dropped",
    ),
    FaultKind.CRASH_AFTER_DATA: (
        ProxyFault.DEFINITE_CONFLICT,
        REFUSE_EVERY_COMMIT,
        "every commit of the next run is answered 409, so its files stay uncommitted",
    ),
    FaultKind.CRASH_AFTER_MANIFESTS: (
        ProxyFault.DEFINITE_CONFLICT,
        REFUSE_EVERY_COMMIT,
        "every commit of the next run is answered 409, so its files stay uncommitted",
    ),
    FaultKind.CRASH_AFTER_COMMIT: (
        ProxyFault.AMBIGUOUS_DROP,
        1,
        "the next commit is applied and the connection is dropped",
    ),
}


@dataclass(frozen=True, slots=True)
class EngineSetup:
    """What an engine adapter is built from in the engine tier."""

    handles: EngineHandles
    config: CatalogConfig
    sandbox: Path
    clock: Clock


EngineBuilder = Callable[[EngineSetup], MaintenanceEngine]
ENGINES: Mapping[str, EngineBuilder] = {
    TIDEWATER: lambda setup: reference_engine(setup.handles),
    "zamboni": lambda setup: ZamboniEngine.discover(setup.config, setup.sandbox, setup.clock),
    "pyiceberg": lambda setup: PyIcebergEngine.discover(setup.config, setup.sandbox),
    "iceberg-go": lambda setup: IcebergGoEngine.discover(setup.config, setup.sandbox, setup.clock),
}


class GuardedReader:
    """A stack reader whose failures are reported the way the panel expects them.

    A failed read is tried once more before it is reported: a read through the proxy can
    time out on a busy machine, and a file that is really gone fails both times.
    """

    def __init__(self, inner: Reader) -> None:
        self._inner = inner
        self.name = inner.name

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        failure: Exception | None = None
        for _attempt in range(READ_ATTEMPTS):
            try:
                return self._inner.read(state, snapshot_id)
            except ReaderUnsupportedError:
                raise
            except Exception as err:  # noqa: BLE001 - a third-party reader may raise anything; the panel records it
                failure = err
        raise ReadFailedError(f"{self.name}: {type(failure).__name__}: {failure}") from failure


def first_write(op: OpKind) -> Callable[[ProxiedRequest], bool]:
    """The request an engine is parked at: its first data file PUT, or its first delete."""

    def data_put(request: ProxiedRequest) -> bool:
        return request.method == "PUT" and "/data/" in split_path(request.path)[1]

    def delete(request: ProxiedRequest) -> bool:
        return request.method == "DELETE" or (request.method == "POST" and "delete" in request.query)

    return data_put if op is OpKind.COMPACT else delete


class GatedRun:
    """One black-box run in a thread, parked at the hold gate until it is released.

    ``step`` answers with a phase while the run is parked and the caller has stepped fewer
    than ``HELD_STEPS`` times; after that it releases the gate, waits for the engine and
    returns None. An exception of the engine is raised from ``step``.
    """

    def __init__(
        self, execute: Callable[[], Outcome], hold: Hold, parked_phase: Phase, snapshots_before: frozenset[int]
    ) -> None:
        self.snapshots_before = snapshots_before
        """Snapshot ids of the table when the run was launched: it may commit before it parks."""
        self._hold = hold
        self._phase = parked_phase
        self._calls = 0
        self._outcome: Outcome | None = None
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._work, args=(execute,), daemon=True)
        self._thread.start()
        waited = 0.0
        while self._thread.is_alive() and not hold.wait_reached(0.05) and waited < PARK_WAIT_S:
            waited += 0.05

    def _work(self, execute: Callable[[], Outcome]) -> None:
        try:
            self._outcome = execute()
        except BaseException as err:  # noqa: BLE001 - carried to the stepping thread and raised there
            self._error = err

    @property
    def parked(self) -> bool:
        return self._thread.is_alive()

    def step(self) -> Phase | None:
        self._calls += 1
        if self.parked and self._calls <= HELD_STEPS:
            return self._phase
        self._hold.release()
        self._thread.join(RUN_TIMEOUT_S)
        if self._thread.is_alive():
            raise EnvironmentProblemError(f"the engine did not finish within {RUN_TIMEOUT_S:g} s of its release")
        if self._error is not None:
            raise self._error
        return None

    def outcome(self) -> Outcome:
        if self._outcome is None:
            raise EnvironmentProblemError("the run has no outcome yet")
        return self._outcome


def run_to_end(engine: MaintenanceEngine, request: MaintenanceRequest) -> Outcome:
    run = engine.start(request)
    while run.step() is not None:
        pass
    return run.outcome()


def _s3_store(endpoints: Endpoints) -> S3Store:
    return S3Store(endpoints.s3_endpoint, endpoints.access_key_id, endpoints.secret_access_key, endpoints.region)


def _required(rows: pa.Table) -> pa.Table:
    """PyIceberg checks nullability: mark the table's required columns as not null."""
    return rows.cast(pa.schema([item.with_nullable(item.name not in _REQUIRED) for item in rows.schema]))


@dataclass(slots=True)
class _Links:
    """The engine world's connections to the stack."""

    stack: Stack
    warehouse: Warehouse
    engine_config: CatalogConfig
    sandbox: Path
    duckdb_writer: DuckDBWriter
    pyiceberg_writer: PyIcebergWriter
    duckdb_reader: StackDuckDBReader
    faults: list[tuple[FaultKind, Fault]] = field(default_factory=list)
    fired: list[FaultKind] = field(default_factory=list)
    """The armed faults that changed at least one exchange, read before each is cancelled."""
    born: dict[str, ObjectInfo] = field(default_factory=dict)
    records_seen: int = 0
    active: _Maintainer | None = None
    offset_ms: int = 0
    deletes_seen: dict[int, int] = field(default_factory=dict)
    """Per launched run: how many journal deletions had been attributed when it was last observed."""
    attributed: set[int] = field(default_factory=set)
    """Snapshots already attributed to a maintenance run."""


class EngineWorld(World):
    """A warehouse on the local stack. One per run; ``close`` drops the warehouse."""

    def __init__(
        self,
        stack: Stack,
        warehouse_name: str,
        engines: Sequence[str],
        config: WorldConfig | None = None,
        *,
        sandbox: Path,
    ) -> None:
        unknown = sorted(set(engines) - set(ENGINES))
        if unknown:
            raise UsageError(f"unknown engine(s) {unknown}; known: {', '.join(ENGINES)}")
        self._stack = stack
        self._warehouse_name = warehouse_name
        self._sandbox = sandbox
        self._real = SystemClock()
        self._names = tuple(engines)
        self._opened: _Links | None = None
        factories: list[EngineFactory] = [self._factory(name) for name in engines]
        try:
            super().__init__(sandbox, factories, config)
        except BaseException:
            if self._opened is not None:
                stack.drop_warehouse(warehouse_name)
            raise
        for op in (more_ops.OP_NEIGHBOUR, more_ops.OP_HOSTILE):
            self._handlers[op] = partial(self._other_tier, op)

    @property
    def _links(self) -> _Links:
        if self._opened is None:
            raise UsageError("the engine world is not open yet")
        return self._opened

    # --- construction --------------------------------------------------------------------

    def _open(self, root: Path, duckdb_reader: DuckDBReader | None, extra_readers: Sequence[Reader]) -> None:
        del duckdb_reader
        root.mkdir(parents=True, exist_ok=True)
        stack = self._stack
        warehouse = stack.create_warehouse(self._warehouse_name)
        configs = {
            client: CatalogConfig.for_stack(stack.endpoints(client), warehouse.name)
            for client in (ENGINE_CLIENT, WRITER_CLIENT, READER_CLIENT)
        }
        self._tick()
        self._base = _s3_store(stack.endpoints(READER_CLIENT))
        self.store = self._base
        reader_config = configs[READER_CLIENT]
        self._raw_catalog = load_catalog(reader_config.catalog_name, **reader_config.pyiceberg_properties())
        self._raw_catalog.create_namespace("db")
        self._raw_catalog.create_table(
            TABLE, table_schema(), partition_spec=partition_spec(), properties=dict(TABLE_PROPERTIES)
        )
        self.catalog = PyIcebergCatalog(self._raw_catalog, self.store)
        self._manifests = ManifestStore(self.store)
        self._scan = ReferenceScan(self.store)
        self._owned_duckdb = None
        stack_duckdb = StackDuckDBReader.for_config(reader_config)
        panel: list[Reader] = [
            GuardedReader(StackPyIcebergReader.for_config(reader_config)),
            GuardedReader(stack_duckdb),
            ReferenceReader(self.store, self._manifests),
            *extra_readers,
        ]
        self.checker = Checker(self.store, panel, self.model, self._manifests, frozenset())
        writer_config = configs[WRITER_CLIENT]
        writer_store = _s3_store(stack.endpoints(WRITER_CLIENT))
        writer_catalog = PyIcebergCatalog(
            load_catalog(writer_config.catalog_name, **writer_config.pyiceberg_properties()), writer_store
        )
        self._writers = [
            HarnessWriter(
                f"w{index}",
                writer_catalog,
                writer_store,
                self._real,
                SeededIds(derive_seed(self.config.seed, f"writer{index}")),
                NullMeter(),
            )
            for index in range(WRITER_COUNT)
        ]
        self._opened = _Links(
            stack=stack,
            warehouse=warehouse,
            engine_config=configs[ENGINE_CLIENT],
            sandbox=root,
            duckdb_writer=DuckDBWriter.for_config(writer_config),
            pyiceberg_writer=PyIcebergWriter.for_config(writer_config),
            duckdb_reader=stack_duckdb,
            records_seen=len(stack.s3_proxy.records()),
        )

    def _factory(self, name: str) -> EngineFactory:
        def build(handles: EngineHandles) -> MaintenanceEngine:
            links = self._links
            sandbox = links.sandbox / f"sandbox-{name}"
            sandbox.mkdir(parents=True, exist_ok=True)
            return ENGINES[name](EngineSetup(handles, links.engine_config, sandbox, self._real))

        return build

    def _maintainer(self, index: int, factory: EngineFactory) -> _Maintainer:
        label = f"engine{index}"
        endpoints = self._stack.endpoints(ENGINE_CLIENT)
        config = self._links.engine_config
        store = _s3_store(endpoints)
        catalog = PyIcebergCatalog(load_catalog(config.catalog_name, **config.pyiceberg_properties()), store)
        handles = EngineHandles(
            catalog=catalog,
            store=store,
            clock=self._real,
            ids=SeededIds(derive_seed(self.config.seed, label)),
            meter=NullMeter(),
        )
        clock = SkewedClock(self.clock, self.config.max_skew_ms)
        return _Maintainer(label, factory, handles, FaultInjector(), clock, RequestTally(), factory(handles))

    def close(self) -> None:
        links = self._links
        self._clear_faults()
        links.duckdb_writer.close()
        links.duckdb_reader.close()
        self._stack.drop_warehouse(links.warehouse.name)

    # --- time and bookkeeping --------------------------------------------------------------

    def _tick(self) -> None:
        """The harness clock is the wall clock plus everything ``advance`` added."""
        offset = self._opened.offset_ms if self._opened is not None else 0
        behind = self._real.now_ms() + offset - self.clock.now_ms()
        if behind > 0:
            self.clock.advance(behind)

    def _advance(self, args: Mapping[str, Any]) -> Effect:
        effect = super()._advance(args)
        if not effect.skipped:
            self._links.offset_ms += int(args["ms"])
        return effect

    def _sync(self) -> None:
        """Bring the journal and the request tallies up to date with the S3 proxy's records."""
        links = self._links
        proxy = links.stack.s3_proxy
        proxy.settle()
        self._tick()
        records = proxy.records()
        bucket = links.warehouse.bucket
        for record in records[links.records_seen :]:
            if record.bucket != bucket:
                continue
            mine = record.client == ENGINE_CLIENT and links.active is not None
            if mine and links.active is not None:
                links.active.tally.record(record.op, record.key, record.payload_bytes or record.bytes_out, 0)
            if not 200 <= record.status < 300:
                continue
            keys = (record.key,) if record.api == "DeleteObject" else record.deleted_keys
            by = links.active.label if mine and links.active is not None else record.client
            for key in keys:
                self._deleted(f"s3://{bucket}/{key}", by)
        links.records_seen = len(records)
        location = self.state().metadata.location.rstrip("/") + "/"
        for info in self.store.list(location):
            links.born.setdefault(info.path, info)

    def _deleted(self, path: str, by: str) -> None:
        known = self._links.born.pop(path, None)
        self.journal.record_delete(
            Deletion(
                path=path,
                by=by,
                at_ms=self.clock.now_ms(),
                created_ms=known.created_ms if known is not None else None,
                size_bytes=known.size_bytes if known is not None else 0,
            )
        )

    def _check(self, step: int, *, force: bool, thorough: bool) -> list[Violation]:
        self._sync()
        return super()._check(step, force=force, thorough=thorough)

    # --- writers -----------------------------------------------------------------------------

    def _adapter(self, args: Mapping[str, Any]) -> Writer:
        second = int(args.get("writer", 0)) % WRITER_COUNT == 1 or args.get("via") == VIA_PYICEBERG
        return self._links.pyiceberg_writer if second else self._links.duckdb_writer

    def _written(self, result: WriteResult, effect: Effect) -> int | None:
        if not result.committed or result.snapshot_id is None:
            effect.outcome = result.reason or OUTCOME_FAILED
            return None
        self._writer_snapshots.add(result.snapshot_id)
        effect.outcome = OUTCOME_COMMITTED
        effect.snapshot_id = result.snapshot_id
        effect.reason = result.reason
        return result.snapshot_id

    def _append(self, args: Mapping[str, Any]) -> Effect:
        writer = self._adapter(args)
        effect = Effect(LANE_WRITER, "append", writer.name)
        rows = _rows_of(args)
        if set(rows.column(KEY).to_pylist()) & set(self.model.live_keys()):
            return effect.skip("keys already live")
        self._next_key = max(self._next_key, rows.column(KEY).to_pylist()[-1] + 1)
        files = max(1, min(int(args.get("files", 1)), rows.num_rows))
        for part in range(files):
            chunk = rows.take(list(range(part, rows.num_rows, files)))
            snapshot_id = self._written(writer.append(TABLE, _required(chunk)), effect)
            if snapshot_id is None:
                break
            self.model.apply_append(chunk, snapshot_id, self._step_index)
        return effect

    def _delete(self, args: Mapping[str, Any]) -> Effect:
        if DeleteMode(args.get("mode", DeleteMode.POSITION.value)) is not DeleteMode.POSITION:
            return super()._delete(args)
        writer = self._links.duckdb_writer
        effect = Effect(LANE_WRITER, "delete", writer.name)
        keys = self._live(args)
        if not keys:
            return effect.skip("no live key to delete")
        snapshot_id = self._written(writer.delete(TABLE, keys, DeleteMode.POSITION), effect)
        if snapshot_id is not None:
            self.model.apply_delete(keys, snapshot_id, self._step_index)
        return effect

    def _upsert(self, args: Mapping[str, Any]) -> Effect:
        if DeleteMode(args.get("mode", DeleteMode.POSITION.value)) is not DeleteMode.POSITION:
            return super()._upsert(args)
        writer = self._links.duckdb_writer
        effect = Effect(LANE_WRITER, "upsert", writer.name)
        keys = self._live(args)
        if not keys:
            return effect.skip("no live key to upsert")
        rows = self._next_revisions(keys)
        snapshot_id = self._written(writer.upsert(TABLE, rows, DeleteMode.POSITION), effect)
        if snapshot_id is not None:
            self.model.apply_upsert(rows, snapshot_id, self._step_index)
        return effect

    # --- faults ------------------------------------------------------------------------------

    def _arm(self, args: Mapping[str, Any]) -> Effect:
        kind = FaultKind(args["fault"])
        maintainer = self._maintainers[int(args.get("engine", 0)) % len(self._maintainers)]
        effect = Effect(LANE_STORAGE, _FAULT_STEP_OPS[kind], maintainer.engine.name)
        if kind not in _COMMIT_FAULTS:
            return effect.skip(f"{kind.value} cannot be injected into a black-box engine")
        if args.get("action") is not None or args.get("then"):
            return effect.skip("nothing can be placed between a black-box engine's load and its commit")
        proxy_kind, count, meaning = _COMMIT_FAULTS[kind]
        status = int(args.get("status") or UNKNOWN_STATE_STATUS)
        links = self._links
        armed = links.stack.catalog_proxy.arm(ENGINE_CLIENT, proxy_kind, table=TABLE, count=count, status=status)
        links.faults.append((kind, armed))
        effect.reason = f"armed: {kind.value}: {meaning}"
        if proxy_kind is ProxyFault.AMBIGUOUS_STATUS:
            effect.reason += f" {status}"
        if kind in _CRASH_KINDS:
            self.facts[FACT_CRASH_AS_CONFLICT] = self.facts.get(FACT_CRASH_AS_CONFLICT, 0) + 1
        return effect

    def _clear_faults(self) -> None:
        """Read whether each armed fault fired, then cancel it."""
        links = self._links
        for kind, fault in links.faults:
            if fault.fired > 0:
                links.fired.append(kind)
            fault.cancel()
        links.faults.clear()

    def _faults_fired(self, maintainer: _Maintainer) -> int:
        del maintainer
        return len(self._links.fired)

    def _fired_since(self, run: _Run) -> list[FaultKind]:
        return list(self._links.fired[run.faults_mark :])

    def _written_by(self, run: _Run) -> frozenset[str] | None:
        """Writes are not attributed in this tier: the engine's files are not known by name."""
        del run
        return None

    def _settle(self, run: _Run) -> None:
        del run

    def _other_tier(self, op: str, args: Mapping[str, Any]) -> Effect:
        del args
        return Effect(LANE_STORAGE, op, "harness").skip("model tier only: the stack's catalog holds one table per run")

    # --- maintenance -------------------------------------------------------------------------

    def _for_engine(self, engine: MaintenanceEngine, request: MaintenanceRequest) -> MaintenanceRequest:
        """The request with its age thresholds shortened by the time advanced so far.

        An expiry age goes to the engine as an age (``older_than_age_ms``), so an age of zero
        arrives as zero. The PyIceberg adapter takes only an absolute time and gets one.
        """
        options = dict(request.options)
        offset = self._links.offset_ms
        own = engine.name == TIDEWATER
        if "grace_ms" in options:
            options["grace_ms"] = max(0, int(options["grace_ms"]) - offset)
            if own and options["grace_ms"] < MS_PER_DAY:
                options["unsafe_short_grace"] = True
        if "older_than_age_ms" in options:
            age = max(0, int(options.pop("older_than_age_ms")) - offset)
            if engine.name in TIMESTAMP_ONLY:
                options[OPTION_OLDER_THAN_TIMESTAMP_MS] = self._real.now_ms() - age
            else:
                options[OPTION_OLDER_THAN_AGE_MS] = age
        if not own:
            options.pop("max_delete_fraction", None)
        return MaintenanceRequest(table=request.table, op=request.op, partitions=request.partitions, options=options)

    def _launch(self, maintainer: _Maintainer, request: MaintenanceRequest) -> MaintenanceRun:
        links = self._links
        links.active = maintainer
        engine = maintainer.engine
        translated = self._for_engine(engine, request)
        hold = links.stack.s3_proxy.hold(ENGINE_CLIENT, first_write(request.op), timeout_s=HOLD_TIMEOUT_S)
        parked_phase = Phase.WRITE if request.op is OpKind.COMPACT else Phase.CLEANUP
        before = frozenset(snapshot.snapshot_id for snapshot in self.state().metadata.snapshots)
        gated = GatedRun(lambda: run_to_end(engine, translated), hold, parked_phase, before)
        links.deletes_seen[id(gated)] = len(self.journal.deletions)
        return gated

    def _observe(self, run: _Run, before: set[int], mark: int, effect: Effect) -> None:
        self._links.active = run.maintainer
        self._sync()
        gated = run.run
        launched = set(gated.snapshots_before) if isinstance(gated, GatedRun) else before
        attributed = self._links.attributed
        # Deletes are attributed from the launch on: a record may be read from the proxy by
        # the check of an earlier step, before the phase that observes it began.
        seen = self._links.deletes_seen
        mark = min(mark, seen.get(id(gated), mark))
        super()._observe(run, launched | (attributed - run.created), mark, effect)
        seen[id(gated)] = len(self.journal.deletions)
        attributed |= run.created
        # A snapshot attributed to an earlier run may be long gone; this run removed only
        # what existed when it was launched.
        run.removed &= launched
        if isinstance(gated, GatedRun) and gated.parked:
            effect.reason = "parked at its first write"

    def _lists_snapshots(self, engine: MaintenanceEngine) -> bool:
        return engine.name == TIDEWATER

    def _abandon(self, run: _Run, effect: Effect, outcome: str, reason: str) -> None:
        self._clear_faults()
        super()._abandon(run, effect, outcome, reason)

    def _finished(self, run: _Run, outcome: Any, effect: Effect) -> None:
        self._clear_faults()
        super()._finished(run, outcome, effect)


def run_engine_script(
    stack: Stack,
    warehouse_name: str,
    engines: Sequence[str],
    config: WorldConfig,
    script: Script,
    *,
    sandbox: Path,
) -> RunResult:
    """Create an engine world on ``stack``, let ``script`` drive it, drop its warehouse, return the result."""
    world = EngineWorld(stack, warehouse_name, engines, config, sandbox=sandbox)
    try:
        script(world)
        return result_of(world)
    finally:
        world.close()
