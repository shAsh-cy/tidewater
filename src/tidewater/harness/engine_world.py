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
- Every maintainer has its own listener on both proxies, labelled like the maintainer, and
  drives one process at a time. The listener a request arrives on says whose it is: that is
  what holds, faults, request tallies and deletes go by. When a run has ended its
  connections are cut, so nothing its process sent can arrive during the next run
  (docs/adr/0129).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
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
from tidewater.core.deterministic import SeededIds
from tidewater.core.errors import EnvironmentProblemError, ReaderUnsupportedError, ReadFailedError, UsageError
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
    drive,
)
from tidewater.core.types import ObjectInfo, OpKind, Phase
from tidewater.core.units import DAY_MS
from tidewater.harness import ops as more_ops
from tidewater.harness.checker import Checker
from tidewater.harness.faults import FaultInjector, FaultKind, SkewedClock
from tidewater.harness.journal import Deletion, RequestTally
from tidewater.harness.manifests import ManifestStore
from tidewater.harness.ops import VIA_PYICEBERG
from tidewater.harness.readers import DuckDBReader, ReferenceReader, ReferenceScan
from tidewater.harness.reference import reference_engine
from tidewater.harness.rng import derive_seed
from tidewater.harness.run import RunResult, Script, result_of
from tidewater.harness.testwriter import HarnessWriter
from tidewater.harness.timeline import Effect, Lane
from tidewater.harness.workloads import OP_APPEND
from tidewater.harness.world import (
    TABLE,
    WRITER_COUNT,
    EngineFactory,
    EngineHandles,
    Maintainer,
    Run,
    World,
    WorldConfig,
    create_table,
)
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.meter.null import NullMeter
from tidewater.stack.catalog_proxy import Fault
from tidewater.stack.catalog_proxy import FaultKind as ProxyFault
from tidewater.stack.forward import ProxiedRequest
from tidewater.stack.proxy import Hold, HoldEnd, split_path
from tidewater.stack.stack import Endpoints, Stack, Warehouse
from tidewater.store.clock import SystemClock
from tidewater.store.s3 import S3Store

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
SETTLE_LIMIT_S = 30.0
"""How long the store may take to answer the requests that are under way when a step is read."""
LAST_STEPS = 3
"""How many steps a run that could not be judged is reported with."""
STEP_REASON_CHARS = 160
LAST_WORDS_CHARS = 300
"""How much of the end of an engine's outcome is told: an error stands at the end of its output."""
_LEFT_BECAUSE: Mapping[HoldEnd, str] = {
    HoldEnd.DISCARDED: "its process ended",
    HoldEnd.ABANDONED: "its client gave the parked request up and did not send it again",
    HoldEnd.EXPIRED: f"its hold ran out after {HOLD_TIMEOUT_S:g} s",
}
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


def _label(index: int) -> str:
    """The name of a maintainer, in the journal and on both proxies."""
    return f"engine{index}"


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
    """One black-box run in a thread, parked at the hold of its listener until it is released.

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
        self._ended = threading.Event()
        self._thread = threading.Thread(target=self._work, args=(execute,), daemon=True)
        self._thread.start()

    def wait_parked(self) -> None:
        """Wait until the run is parked or has ended without a write."""
        self._hold.wait_reached(PARK_WAIT_S)

    def _work(self, execute: Callable[[], Outcome]) -> None:
        try:
            self._outcome = execute()
        except BaseException as err:  # noqa: BLE001 - carried to the stepping thread and raised there
            self._error = err
        finally:
            self._ended.set()
            self._hold.discard()

    @property
    def running(self) -> bool:
        return not self._ended.is_set()

    @property
    def left_its_gate(self) -> bool:
        """True when the run was parked and went on or ended without having been released.

        What it did in the meantime cannot be told from the work of the run being observed.
        """
        return self._hold.request is not None and not self._hold.stands() and self._hold.ended in _LEFT_BECAUSE

    def require_held(self) -> None:
        """Refuse to go on when the run left its gate, and say how."""
        if not self.left_its_gate or self._hold.ended is None:
            return
        ended = "it still ran"
        if self._error is not None:
            ended = f"it ended with {type(self._error).__name__}: {str(self._error)[-LAST_WORDS_CHARS:]}"
        elif self._outcome is not None:
            ended = f"it ended as {self._outcome.kind.value}: {self._outcome.reason[-LAST_WORDS_CHARS:]}"
        raise EnvironmentProblemError(
            f"{self._hold.client} did not stay parked until its release: {_LEFT_BECAUSE[self._hold.ended]}; {ended}. "
            "The runs were not held apart, so nothing is concluded from this run"
        )

    def step(self) -> Phase | None:
        self._calls += 1
        if self.running and not self.left_its_gate and self._calls <= HELD_STEPS:
            return self._phase
        self._hold.release()
        self.require_held()
        if not self._ended.wait(RUN_TIMEOUT_S):
            raise EnvironmentProblemError(f"the engine did not finish within {RUN_TIMEOUT_S:g} s of its release")
        if self._error is not None:
            raise self._error
        return None

    def outcome(self) -> Outcome:
        if self._outcome is None:
            raise EnvironmentProblemError("the run has no outcome yet")
        return self._outcome

    def give_up(self) -> None:
        """Drop what is parked without forwarding it: the world is being closed."""
        self._hold.discard()

    def join(self, limit_s: float) -> bool:
        """Wait for the engine's end. False when it still runs after ``limit_s``."""
        self._thread.join(limit_s)
        return not self._thread.is_alive()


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
    sandbox: Path
    duckdb_writer: DuckDBWriter
    pyiceberg_writer: PyIcebergWriter
    duckdb_reader: StackDuckDBReader
    clients: list[str] = field(default_factory=list)
    """The maintainers' listeners opened so far."""
    launched: dict[str, GatedRun] = field(default_factory=dict)
    """The last run of each maintainer, on record before anything waits for it."""
    faults: list[tuple[str, FaultKind, Fault]] = field(default_factory=list)
    """The armed faults, each with the label of the maintainer it is aimed at."""
    fired: dict[str, list[FaultKind]] = field(default_factory=dict)
    """Per maintainer: its faults that changed at least one exchange, read before each is cancelled."""
    born: dict[str, ObjectInfo] = field(default_factory=dict)
    records_seen: int = 0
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
        self._opened: _Links | None = None
        factories = [self._factory(name, _label(index)) for index, name in enumerate(engines)]
        try:
            super().__init__(sandbox, factories, config)
        except BaseException:
            if self._opened is not None:
                self._drop()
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
            for client in (WRITER_CLIENT, READER_CLIENT)
        }
        self._tick()
        self._base = _s3_store(stack.endpoints(READER_CLIENT))
        self.store = self._base
        reader_config = configs[READER_CLIENT]
        self.raw_catalog = load_catalog(reader_config.catalog_name, **reader_config.pyiceberg_properties())
        create_table(self.raw_catalog)
        self.catalog = PyIcebergCatalog(self.raw_catalog, self.store)
        self.manifests = ManifestStore(self.store)
        self.reference_scan = ReferenceScan(self.store)
        self._owned_duckdb = None
        stack_duckdb = StackDuckDBReader.for_config(reader_config)
        panel: list[Reader] = [
            GuardedReader(StackPyIcebergReader.for_config(reader_config)),
            GuardedReader(stack_duckdb),
            ReferenceReader(self.store, self.manifests),
            *extra_readers,
        ]
        self.checker = Checker(self.store, panel, self.model, self.manifests, frozenset())
        writer_config = configs[WRITER_CLIENT]
        self.writers = self._harness_writers(writer_config)
        self._opened = _Links(
            stack=stack,
            warehouse=warehouse,
            sandbox=root,
            duckdb_writer=DuckDBWriter.for_config(writer_config),
            pyiceberg_writer=PyIcebergWriter.for_config(writer_config),
            duckdb_reader=stack_duckdb,
            records_seen=len(stack.s3_proxy.records()),
        )

    def _harness_writers(self, writer_config: CatalogConfig) -> list[HarnessWriter]:
        """The harness's own writers, for what no adapter writes (equality deletes, deletion vectors)."""
        store = _s3_store(self._stack.endpoints(WRITER_CLIENT))
        raw = load_catalog(writer_config.catalog_name, **writer_config.pyiceberg_properties())
        catalog = PyIcebergCatalog(raw, store)
        seeds = [derive_seed(self.config.seed, f"writer{index}") for index in range(WRITER_COUNT)]
        return [
            HarnessWriter(f"w{index}", catalog, store, self._real, SeededIds(seed)) for index, seed in enumerate(seeds)
        ]

    def _engine_config(self, label: str) -> CatalogConfig:
        """How the maintainer ``label`` reaches the table: through its own listeners."""
        return CatalogConfig.for_stack(self._stack.endpoints(label), self._warehouse_name)

    def _factory(self, name: str, label: str) -> EngineFactory:
        def build(handles: EngineHandles) -> MaintenanceEngine:
            links = self._links
            sandbox = links.sandbox / f"sandbox-{name}"
            sandbox.mkdir(parents=True, exist_ok=True)
            return ENGINES[name](EngineSetup(handles, self._engine_config(label), sandbox, self._real))

        return build

    def _maintainer(self, index: int, factory: EngineFactory) -> Maintainer:
        label = _label(index)
        store = _s3_store(self._stack.open_client(label))
        self._links.clients.append(label)
        config = self._engine_config(label)
        catalog = PyIcebergCatalog(load_catalog(config.catalog_name, **config.pyiceberg_properties()), store)
        handles = EngineHandles(
            catalog=catalog,
            store=store,
            clock=self._real,
            ids=SeededIds(derive_seed(self.config.seed, label)),
            meter=NullMeter(),
        )
        clock = SkewedClock(self.clock, self.config.max_skew_ms)
        return Maintainer(label, factory, handles, FaultInjector(), clock, RequestTally(), factory(handles))

    def close(self) -> None:
        """Leave nothing behind: no parked request, listener, engine process or warehouse."""
        links = self._links
        try:
            self._end_engines()
        finally:
            links.duckdb_writer.close()
            links.duckdb_reader.close()
            self._drop()

    def _end_engines(self) -> None:
        """End the runs still in flight and the processes that outlive a run.

        A run is cut off from the catalog and the store first, so it can only fail. When that
        does not succeed the processes are ended all the same.
        """
        gated = list(self._links.launched.values())
        for run in gated:
            run.give_up()
        try:
            self._close_clients()
        finally:
            ended = [run.join(RUN_TIMEOUT_S) for run in gated]
            for maintainer in self._maintainers:
                if isinstance(maintainer.engine, PyIcebergEngine):
                    maintainer.engine.close()
        if not all(ended):
            raise EnvironmentProblemError(f"an engine still ran {RUN_TIMEOUT_S:g} s after it was cut off")

    def _close_clients(self) -> None:
        """Close every maintainer's listeners, also when one of them reports a problem."""
        clients = self._links.clients
        if clients:
            try:
                self._stack.close_client(clients.pop())
            finally:
                self._close_clients()

    def _drop(self) -> None:
        """Give back the listeners, the connections of the harness's own clients and the warehouse."""
        try:
            self._close_clients()
            for client in (WRITER_CLIENT, READER_CLIENT):
                self._stack.hang_up(client)
        finally:
            self._stack.drop_warehouse(self._warehouse_name)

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
        if not proxy.settle(SETTLE_LIMIT_S):
            raise EnvironmentProblemError(
                f"the object store left a request unanswered for {SETTLE_LIMIT_S:g} s, so the step cannot be judged"
            )
        self._tick()
        records = proxy.records()
        bucket = links.warehouse.bucket
        maintainers = {maintainer.label: maintainer for maintainer in self._maintainers}
        for record in records[links.records_seen :]:
            if record.bucket != bucket:
                continue
            maintainer = maintainers.get(record.client)
            if maintainer is not None:
                maintainer.tally.record(record.op, record.key, record.payload_bytes or record.bytes_out, 0)
            if not 200 <= record.status < 300:
                continue
            keys = (record.key,) if record.api == "DeleteObject" else record.deleted_keys
            for key in keys:
                self._deleted(f"s3://{bucket}/{key}", record.client)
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

    def _before_check(self) -> None:
        self._sync()

    # --- writers -----------------------------------------------------------------------------

    def _adapter(self, args: Mapping[str, Any]) -> Writer:
        second = int(args.get("writer", 0)) % WRITER_COUNT == 1 or args.get("via") == VIA_PYICEBERG
        return self._links.pyiceberg_writer if second else self._links.duckdb_writer

    def _writer_for(self, kind: str, args: Mapping[str, Any]) -> Writer:
        """Appends go through either adapter. Position deletes and upserts go through DuckDB;
        the other delete modes have no adapter and are written by the harness writer."""
        if kind == OP_APPEND:
            return self._adapter(args)
        if DeleteMode(args.get("mode", DeleteMode.POSITION.value)) is DeleteMode.POSITION:
            return self._links.duckdb_writer
        return super()._writer_for(kind, args)

    def _append_parts(
        self, writer: Writer, args: Mapping[str, Any], rows: pa.Table
    ) -> Iterator[tuple[pa.Table, WriteResult]]:
        """One commit per requested file: the adapters write one file per append."""
        files = max(1, min(int(args.get("files", 1)), rows.num_rows))
        for part in range(files):
            chunk = rows.take(list(range(part, rows.num_rows, files)))
            yield chunk, writer.append(TABLE, _required(chunk))

    def committed(self, writer: Writer, result: WriteResult, effect: Effect) -> int | None:
        snapshot_id = super().committed(writer, result, effect)
        if snapshot_id is not None and not isinstance(writer, HarnessWriter):
            effect.reason = result.reason
        return snapshot_id

    # --- faults ------------------------------------------------------------------------------

    def _arm_fault(self, kind: FaultKind, maintainer: Maintainer, args: Mapping[str, Any], effect: Effect) -> Effect:
        if kind not in _COMMIT_FAULTS:
            return effect.skip(f"{kind.value} cannot be injected into a black-box engine")
        if args.get("action") is not None or args.get("then"):
            return effect.skip("nothing can be placed between a black-box engine's load and its commit")
        proxy_kind, count, meaning = _COMMIT_FAULTS[kind]
        status = int(args.get("status") or UNKNOWN_STATE_STATUS)
        links = self._links
        armed = links.stack.catalog_proxy.arm(maintainer.label, proxy_kind, table=TABLE, count=count, status=status)
        links.faults.append((maintainer.label, kind, armed))
        effect.reason = f"armed: {kind.value}: {meaning}"
        if proxy_kind is ProxyFault.AMBIGUOUS_STATUS:
            effect.reason += f" {status}"
        if kind in _CRASH_KINDS:
            self.facts[FACT_CRASH_AS_CONFLICT] = self.facts.get(FACT_CRASH_AS_CONFLICT, 0) + 1
        return effect

    def _clear_faults(self, maintainer: Maintainer) -> None:
        """Read whether each fault armed for the maintainer fired, then cancel it."""
        links = self._links
        mine = [entry for entry in links.faults if entry[0] == maintainer.label]
        links.faults = [entry for entry in links.faults if entry[0] != maintainer.label]
        for label, kind, fault in mine:
            if fault.fired > 0:
                links.fired.setdefault(label, []).append(kind)
            fault.cancel()

    def _faults_fired(self, maintainer: Maintainer) -> int:
        return len(self._links.fired.get(maintainer.label, ()))

    def _fired_since(self, run: Run) -> list[FaultKind]:
        return self._links.fired.get(run.maintainer.label, [])[run.faults_mark :]

    def _written_by(self, run: Run) -> frozenset[str] | None:
        """Writes are not attributed in this tier: the engine's files are not known by name."""
        del run
        return None

    def _settle(self, run: Run) -> None:
        """The run's process has ended: what it still had under way ends with it."""
        self._require_held_apart()
        if isinstance(run.run, GatedRun) and run.run.running:
            raise EnvironmentProblemError(f"{run.maintainer.label} still runs after its time was up")
        self._stack.hang_up(run.maintainer.label)

    def _other_tier(self, op: str, args: Mapping[str, Any]) -> Effect:
        del args
        return Effect(Lane.STORAGE, op, "harness").skip("model tier only: the stack's catalog holds one table per run")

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
            if own and options["grace_ms"] < DAY_MS:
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

    def _launch(self, maintainer: Maintainer, request: MaintenanceRequest) -> MaintenanceRun:
        if any(run.maintainer is maintainer for run in self._runs.values()):
            raise UsageError(f"{maintainer.label} has a run in flight: its listener serves one process at a time")
        engine = maintainer.engine
        translated = self._for_engine(engine, request)
        hold = self._stack.s3_proxy.hold(maintainer.label, first_write(request.op), timeout_s=HOLD_TIMEOUT_S)
        parked_phase = Phase.WRITE if request.op is OpKind.COMPACT else Phase.CLEANUP
        before = frozenset(snapshot.snapshot_id for snapshot in self.state().metadata.snapshots)
        gated = GatedRun(lambda: drive(engine.start(translated)), hold, parked_phase, before)
        self._links.launched[maintainer.label] = gated
        gated.wait_parked()
        self._links.deletes_seen[id(gated)] = len(self.journal.deletions)
        return gated

    def _observe(self, run: Run, before: set[int], mark: int, effect: Effect) -> TableState:
        self._require_held_apart()
        self._sync()
        gated = run.run
        launched = set(gated.snapshots_before) if isinstance(gated, GatedRun) else before
        attributed = self._links.attributed
        # Deletes are attributed from the launch on: a record may be read from the proxy by
        # the check of an earlier step, before the phase that observes it began.
        seen = self._links.deletes_seen
        mark = min(mark, seen.get(id(gated), mark))
        state = super()._observe(run, launched | (attributed - run.created), mark, effect)
        seen[id(gated)] = len(self.journal.deletions)
        attributed |= run.created
        # A snapshot attributed to an earlier run may be long gone; this run removed only
        # what existed when it was launched.
        run.removed &= launched
        if isinstance(gated, GatedRun) and gated.running:
            effect.reason = "parked at its first write"
        return state

    def _require_held_apart(self) -> None:
        """Refuse to attribute anything when a run in flight did not stay parked: a
        snapshot it committed would be counted as the work of the run being observed."""
        for other in self._runs.values():
            if isinstance(other.run, GatedRun):
                other.run.require_held()

    def _lists_snapshots(self, engine: MaintenanceEngine) -> bool:
        return engine.name == TIDEWATER

    def _abandon(self, run: Run, effect: Effect, outcome: str, reason: str) -> None:
        self._clear_faults(run.maintainer)
        super()._abandon(run, effect, outcome, reason)

    def _finished(self, run: Run, outcome: Any, effect: Effect, state: TableState) -> None:
        self._clear_faults(run.maintainer)
        super()._finished(run, outcome, effect, state)


def _last_steps(world: World) -> str:
    """The maintainers' last steps on record, for a run that has no playback."""
    steps = [step for step in world.steps if step["lane"] == Lane.MAINTAINER]
    told = [f"{step['op']} {step['outcome']} ({step['reason'][:STEP_REASON_CHARS]})" for step in steps[-LAST_STEPS:]]
    return "; ".join(told) or "none"


def run_engine_script(world: EngineWorld, script: Script) -> RunResult:
    """Let ``script`` drive the engine world, drop its warehouse, return the result."""
    try:
        script(world)
        return result_of(world)
    except EnvironmentProblemError as err:
        raise EnvironmentProblemError(f"{err}. Last maintenance steps: {_last_steps(world)}") from err
    finally:
        world.close()
