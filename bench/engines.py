"""Suite ``engines``: the same fragmented, delete-heavy table compacted by each engine.

Engine tier: a local PostgreSQL, Lakekeeper and versitygw behind the counting S3 proxy, on
free ports in the work directory. Per run one warehouse is created and, for every engine,
one table with the same generated rows: PyIceberg appends a few hundred small files across
day partitions (a small ``write.target-file-size-bytes``, removed again before maintenance),
then DuckDB deletes every tenth row, which writes position delete files.

For every engine the suite records DuckDB query latency before and after over a fixed query
set, file and manifest counts before and after, the engine's own requests as the proxy
counted them on the ``engine`` listener, dollars at R2 prices, bytes written and wall time.
The catalog's requests arrive on another listener and are not part of an engine's figures.
An engine that does not commit is reported with its own message and no judgement.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from pyiceberg.catalog import Catalog, load_catalog

from bench.costdoc import OperationEntry, combined_payback, predicted_requests
from bench.model import DAY_SPEC, SCHEMA, day_of, generate_rows
from bench.raw import RawLog
from bench.rewrite import group_minimum
from bench.stats import summarize
from bench.suite import Options, SuiteOutput, timed
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import open_session, qualified_table
from tidewater.adapters.iceberg_go import IcebergGoEngine
from tidewater.adapters.pyiceberg_engine import PyIcebergEngine
from tidewater.adapters.writers import DuckDBWriter, PyIcebergWriter
from tidewater.adapters.zamboni import ZamboniEngine
from tidewater.core.errors import EnvironmentProblemError, TidewaterError
from tidewater.core.fakes import NullMeter
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.plan import Plan
from tidewater.core.protocols import DeleteMode, MaintenanceEngine, MaintenanceRequest, StoreOp, TableState
from tidewater.core.types import OpKind, TableView
from tidewater.engine import planner
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import TidewaterEngine
from tidewater.engine.priced_cost import PricedCostPredictor, default_price_tables
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.metadata import load_view
from tidewater.meter.cost import CostModel
from tidewater.meter.meter import RequestMeter, Requests, requests_from_events
from tidewater.stack.config import BinariesMissingError, StackConfig, find_binaries
from tidewater.stack.proxy import S3Record
from tidewater.stack.stack import Stack
from tidewater.store.clock import SystemClock, SystemIds
from tidewater.store.s3 import S3Store

NAMESPACE = "ns"
SMALL_FILE_PROPERTY = "write.target-file-size-bytes"
NO_MAINTENANCE = "none"
SPARK = "spark"
SPARK_REASON = "Spark is not installed on this machine"
COMPARED = ("pyiceberg", "tidewater", "zamboni", "iceberg-go")
DATA_KEY_PART = "/data/"
MEASURED = (NO_MAINTENANCE, *COMPARED)
ENGINE_TIMEOUT_S = 600.0
QUERY_REPEATS = 3
SCENARIO = "fragmented-deletes"


@dataclass(frozen=True, slots=True)
class Workload:
    """Rows per day partition, the file size the writer aims for, and which rows are deleted."""

    partitions: int
    rows_per_partition: int
    write_target_bytes: int = 48 * 1024
    delete_every: int = 10

    @property
    def rows(self) -> int:
        return self.partitions * self.rows_per_partition


FULL = Workload(partitions=4, rows_per_partition=40_000)
QUICK = Workload(partitions=2, rows_per_partition=4_000)


def table_name(engine: str) -> str:
    return f"{NAMESPACE}.t_{engine.replace('-', '_')}"


def queries(table: str, workload: Workload) -> dict[str, str]:
    """The fixed query set: full scan aggregate, one-partition filter, point lookup by key."""
    target = qualified_table(table)
    day = day_of(workload.partitions - 1)
    following = day + dt.timedelta(days=1)
    key = workload.rows // 2 + 1
    return {
        "full_scan": f"SELECT count(*), sum(amount) FROM {target}",
        "one_partition": (
            f"SELECT count(*), sum(amount) FROM {target} "
            f"WHERE ts >= TIMESTAMP '{day.isoformat()}' AND ts < TIMESTAMP '{following.isoformat()}'"
        ),
        "point_lookup": f"SELECT v FROM {target} WHERE k = {key}",
    }


@dataclass(frozen=True, slots=True)
class QueryTimes:
    """Median milliseconds per query, and the rows the full scan counted."""

    by_query: dict[str, float]
    rows: int

    @property
    def total_ms(self) -> float:
        return sum(self.by_query.values())


@dataclass(frozen=True, slots=True)
class Counts:
    data_files: int
    delete_files: int
    manifests: int


@dataclass(frozen=True, slots=True)
class EngineSample:
    """What one engine did to its table in one run."""

    status: str
    reason: str = ""
    wall_s: float | None = None
    before: Counts | None = None
    after: Counts | None = None
    requests: Requests | None = None
    query_before: QueryTimes | None = None
    query_after: QueryTimes | None = None

    def to_raw(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "wall_s": self.wall_s,
            "before": vars_of(self.before),
            "after": vars_of(self.after),
            "requests": self.requests.to_dict() if self.requests is not None else None,
            "query_ms_before": self.query_before.by_query if self.query_before is not None else None,
            "query_ms_after": self.query_after.by_query if self.query_after is not None else None,
        }


def vars_of(counts: Counts | None) -> dict[str, int] | None:
    if counts is None:
        return None
    return {"data_files": counts.data_files, "delete_files": counts.delete_files, "manifests": counts.manifests}


@dataclass
class Clients:
    """Everything one warehouse's clients share: one configuration per proxy listener."""

    stack: Stack
    meter: RequestMeter
    warehouse: str
    workload: Workload
    sandbox: Path
    configs: dict[str, CatalogConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for client in ("writer", "engine", "reader"):
            self.configs[client] = CatalogConfig.for_stack(self.stack.endpoints(client), self.warehouse)
        self.writer_catalog: Catalog = load_catalog("bench-writer", **self.configs["writer"].pyiceberg_properties())
        reader = self.configs["reader"]
        self.reader_store = S3Store(
            reader.s3_endpoint, reader.s3_access_key_id, reader.s3_secret_access_key, reader.s3_region
        )
        self.reader_catalog: Catalog = load_catalog("bench-reader", **reader.pyiceberg_properties())
        self._duck = duckdb.connect()

    def close(self) -> None:
        self._duck.close()

    # --- workload --------------------------------------------------------------------------

    def rows(self) -> pa.Table:
        per = self.workload.rows_per_partition
        parts = [
            generate_rows(self._duck, day_of(index), index * per, per) for index in range(self.workload.partitions)
        ]
        return pa.concat_tables(parts)

    def build(self, table: str) -> None:
        """Create the table, append small files, delete every nth row, then drop the small-file setting."""
        properties = {"format-version": "2", SMALL_FILE_PROPERTY: str(self.workload.write_target_bytes)}
        self.writer_catalog.create_table(table, SCHEMA, partition_spec=DAY_SPEC, properties=properties)
        appended = PyIcebergWriter.for_config(self.configs["writer"]).append(table, self.rows())
        if not appended.committed:
            raise EnvironmentProblemError(f"building {table}: the append did not commit: {appended.reason}")
        writer = DuckDBWriter.for_config(self.configs["writer"])
        try:
            keys = pa.arange(0, self.workload.rows, self.workload.delete_every).to_pylist()
            deleted = writer.delete(table, keys, DeleteMode.POSITION)
        finally:
            writer.close()
        if not deleted.committed:
            raise EnvironmentProblemError(f"building {table}: the delete did not commit: {deleted.reason}")
        with self.writer_catalog.load_table(table).transaction() as transaction:
            transaction.remove_properties(SMALL_FILE_PROPERTY)

    # --- observation -----------------------------------------------------------------------

    def state(self, table: str) -> TableState:
        loaded = self.reader_catalog.load_table(table)
        return TableState(table, loaded.metadata, loaded.metadata_location)

    def view(self, table: str) -> TableView:
        return load_view(self.state(table), self.reader_store)

    def counts(self, table: str) -> Counts:
        view = self.view(table)
        return Counts(len(view.data_files), len(view.delete_files), len(view.manifests))

    def time_queries(self, table: str) -> QueryTimes:
        """Median of ``QUERY_REPEATS`` timed executions per query, after one unrecorded execution each."""
        times: dict[str, float] = {}
        rows = 0
        with closing(open_session(self.configs["reader"], attach=True)) as session:
            for name, statement in queries(table, self.workload).items():
                first = session.execute(statement).fetchall()
                if name == "full_scan":
                    rows = int(first[0][0])
                samples = [timed(lambda: session.execute(statement).fetchall())[0] for _ in range(QUERY_REPEATS)]  # noqa: B023 - called at once
                times[name] = summarize(samples).median * 1000
        return QueryTimes(times, rows)

    # --- engines ---------------------------------------------------------------------------

    def tidewater_context(self) -> tuple[EngineContext, Catalog]:
        config = self.configs["engine"]
        store = S3Store(config.s3_endpoint, config.s3_access_key_id, config.s3_secret_access_key, config.s3_region)
        properties: dict[str, Any] = {**config.pyiceberg_properties(), **compat.store_io_properties(store)}
        catalog = load_catalog("bench-engine", **properties)
        ctx = EngineContext(
            catalog=PyIcebergCatalog(catalog, store),
            store=store,
            clock=SystemClock(),
            ids=SystemIds(),
            meter=NullMeter(),
            cost=PricedCostPredictor(),
        )
        return ctx, catalog

    def third_party(self, name: str) -> MaintenanceEngine:
        """Raises EnvironmentProblemError when the engine is not installed."""
        config = self.configs["engine"]
        sandbox = self.sandbox / name
        if name == "pyiceberg":
            return PyIcebergEngine.discover(config, sandbox, timeout_s=ENGINE_TIMEOUT_S)
        if name == "zamboni":
            return ZamboniEngine.discover(config, sandbox, SystemClock(), timeout_s=ENGINE_TIMEOUT_S)
        return IcebergGoEngine.discover(config, sandbox, SystemClock(), timeout_s=ENGINE_TIMEOUT_S)

    def metered(self, label: str, call: Callable[[], Outcome]) -> Metered:
        """Run ``call`` with the engine listener labelled; return its time, outcome and requests."""
        proxy = self.stack.s3_proxy
        proxy.settle()
        mark = self.meter.mark()
        seen = len(proxy.records(client="engine"))
        proxy.set_operation("engine", label)
        try:
            seconds, outcome = timed(call)
        finally:
            proxy.settle()
            proxy.set_operation("engine", None)
        events = [event for event in self.meter.events_since(mark) if event.operation == f"engine:{label}"]
        requests = requests_from_events(events, default_price_tables()[0])
        return Metered(seconds, outcome, requests, proxy.records(client="engine")[seen:])

    def reads_per_file(self, table: str) -> float:
        """Reader requests on data and delete files during one full scan, per live file."""
        proxy = self.stack.s3_proxy
        counts = self.counts(table)
        proxy.settle()
        seen = len(proxy.records(client="reader"))
        with closing(open_session(self.configs["reader"], attach=True)) as session:
            session.execute(queries(table, self.workload)["full_scan"]).fetchall()
        proxy.settle()
        reads = [
            record
            for record in proxy.records(client="reader")[seen:]
            if record.op in (StoreOp.GET, StoreOp.HEAD) and DATA_KEY_PART in record.key
        ]
        return len(reads) / max(1, counts.data_files + counts.delete_files)


@dataclass(frozen=True, slots=True)
class Metered:
    seconds: float
    outcome: Outcome
    requests: Requests
    records: tuple[S3Record, ...]


def status_of(outcome: Outcome) -> str:
    """``ran`` for a commit or nothing to do, ``not_run`` when the engine declined, else ``failed``."""
    if outcome.kind in (OutcomeKind.COMMITTED, OutcomeKind.NOTHING_TO_DO):
        return "ran"
    if outcome.kind in (OutcomeKind.UNSUPPORTED, OutcomeKind.REFUSED):
        return "not_run"
    return "failed"


def reason_of(outcome: Outcome, before: QueryTimes, after: QueryTimes | None) -> str:
    parts = [] if outcome.kind is OutcomeKind.COMMITTED else [f"{outcome.kind.value}: {outcome.reason}"]
    if after is not None and after.rows != before.rows:
        parts.append(f"the full scan counted {before.rows} rows before and {after.rows} after")
    return "; ".join(parts)


def drive_engine(engine: MaintenanceEngine, table: str) -> Outcome:
    run = engine.start(MaintenanceRequest(table, OpKind.COMPACT))
    while run.step() is not None:
        pass
    return run.outcome()


def observe(clients: Clients, name: str, start: Callable[[str], Outcome]) -> tuple[EngineSample, Metered]:
    """For a table that is built: observe it, let the engine compact it and observe it again."""
    table = table_name(name)
    before = clients.counts(table)
    query_before = clients.time_queries(table)
    metered = clients.metered(name, lambda: start(table))
    status = status_of(metered.outcome)
    query_after = None
    reader_problem = ""
    if status == "ran":
        try:
            query_after = clients.time_queries(table)
        except duckdb.Error as err:
            status = "failed"
            reader_problem = f"DuckDB could not read the table after the run: {type(err).__name__}: {err}"
    sample = EngineSample(
        status=status,
        reason=reader_problem or reason_of(metered.outcome, query_before, query_after),
        wall_s=metered.seconds,
        before=before,
        after=clients.counts(table) if status == "ran" else None,
        requests=metered.requests,
        query_before=query_before,
        query_after=query_after,
    )
    return sample, metered


def run_none(clients: Clients) -> EngineSample:
    """The table as written, with no maintenance: the same observations stand for before and after."""
    table = table_name(NO_MAINTENANCE)
    clients.build(table)
    counts = clients.counts(table)
    times = clients.time_queries(table)
    return EngineSample(
        "ran", wall_s=0.0, before=counts, after=counts, requests=Requests(), query_before=times, query_after=times
    )


def run_third_party(clients: Clients, name: str) -> EngineSample:
    try:
        engine = clients.third_party(name)
    except EnvironmentProblemError as err:
        return EngineSample("not_run", reason=str(err))
    clients.build(table_name(name))
    sample, _metered = observe(clients, name, lambda table: drive_engine(engine, table))
    return sample


@dataclass(frozen=True, slots=True)
class TidewaterExtras:
    """What only the Tidewater run yields: its plan and the table before it, for the cost entry."""

    plan: Plan
    before: TableView
    metered: Metered

    def cost_entry(self) -> dict[str, Any]:
        prices = default_price_tables()
        return OperationEntry(
            id="engine.compact",
            label="Compaction of every partition through the counting S3 proxy",
            op=OpKind.COMPACT.value,
            scenario=SCENARIO,
            tier="engine",
            predicted=predicted_requests(self.plan.actions),
            measured=self.metered.requests,
            minimum=group_minimum(prices[0], CostModel(), self.before, self.metered.outcome),
            payback_reads=combined_payback(self.plan.actions, prices[0].id),
        ).to_dict()

    def writes_per_file(self) -> float | None:
        """Class A requests the engine sent for data files, per data file it added."""
        added = len(self.metered.outcome.files_added)
        if added == 0:
            return None
        writes = [
            record
            for record in self.metered.records
            if record.op in (StoreOp.PUT, StoreOp.MULTIPART) and DATA_KEY_PART in record.key
        ]
        return len(writes) / added


def run_tidewater(clients: Clients) -> tuple[EngineSample, TidewaterExtras | None]:
    """Tidewater plans first, outside the metered section, so the plan's estimate can be published."""
    ctx, catalog = clients.tidewater_context()
    table = table_name("tidewater")
    try:
        clients.build(table)
        before = clients.view(table)
        plan = planner.plan(ctx, table, [OpKind.COMPACT])
        sample, metered = observe(clients, "tidewater", lambda found: drive_engine(TidewaterEngine(ctx), found))
    finally:
        catalog.close()
    if metered.outcome.kind is not OutcomeKind.COMMITTED:
        return sample, None
    return sample, TidewaterExtras(plan, before, metered)


@dataclass
class Collected:
    """Samples per engine over the runs, and what the last Tidewater run and reader scan yielded."""

    samples: dict[str, list[EngineSample]] = field(default_factory=lambda: {name: [] for name in MEASURED})
    extras: TidewaterExtras | None = None
    reads_per_file: float | None = None


def guarded(call: Callable[[], EngineSample]) -> EngineSample:
    """A step that raises is that engine's failure, in its own words; the other engines still run."""
    try:
        return call()
    except (TidewaterError, duckdb.Error) as err:
        return EngineSample("failed", reason=f"{type(err).__name__}: {err}")


def run_once(clients: Clients, raw: RawLog, number: int, collected: Collected) -> None:
    def tidewater() -> EngineSample:
        sample, extras = run_tidewater(clients)
        collected.extras = extras or collected.extras
        return sample

    def step_for(name: str) -> Callable[[], EngineSample]:
        if name == NO_MAINTENANCE:
            return lambda: run_none(clients)
        if name == "tidewater":
            return tidewater
        return lambda: run_third_party(clients, name)

    for name in MEASURED:
        sample = guarded(step_for(name))
        collected.samples[name].append(sample)
        raw.add(f"engines.{name}", number, **sample.to_raw())
    if collected.samples[NO_MAINTENANCE][-1].status == "ran":
        collected.reads_per_file = clients.reads_per_file(table_name(NO_MAINTENANCE))


def _middle(values: Sequence[float]) -> float:
    return summarize(values).median


@dataclass(frozen=True, slots=True)
class Complete:
    """A sample of a run that finished with every measurement."""

    wall_s: float
    before: Counts
    after: Counts
    requests: Requests
    query_before: QueryTimes
    query_after: QueryTimes
    reason: str


def complete_of(sample: EngineSample) -> Complete | None:
    if sample.status != "ran" or sample.wall_s is None or sample.requests is None:
        return None
    if sample.before is None or sample.after is None or sample.query_before is None or sample.query_after is None:
        return None
    return Complete(
        sample.wall_s,
        sample.before,
        sample.after,
        sample.requests,
        sample.query_before,
        sample.query_after,
        sample.reason,
    )


def comparison(name: str, samples: Sequence[EngineSample]) -> dict[str, Any]:
    """One ``EngineComparison`` from the runs of one engine."""
    other = [sample for sample in samples if sample.status != "ran"]
    if other:
        suffix = f" (in {len(other)} of {len(samples)} runs)" if len(samples) > 1 else ""
        return {"engine": name, "status": other[0].status, "reason": f"{other[0].reason}{suffix}"}
    complete = [found for found in map(complete_of, samples) if found is not None]
    if len(complete) != len(samples) or not complete:
        return {"engine": name, "status": "failed", "reason": "a run finished without its measurements"}
    last = complete[-1]
    class_a = _middle([float(found.requests.class_a) for found in complete])
    class_b = _middle([float(found.requests.class_b) for found in complete])
    entry: dict[str, Any] = {
        "engine": name,
        "status": "ran",
        "wall_s": summarize([found.wall_s for found in complete]).to_dict(),
        "data_files_before": last.before.data_files,
        "data_files_after": last.after.data_files,
        "delete_files_before": last.before.delete_files,
        "delete_files_after": last.after.delete_files,
        "manifests_after": last.after.manifests,
        "class_a": class_a,
        "class_b": class_b,
        "dollars_r2": default_price_tables()[0].dollars(class_a, class_b),
        "bytes_rewritten": _middle([float(found.requests.bytes_written) for found in complete]),
        "query_ms_before": summarize([found.query_before.total_ms for found in complete]).to_dict(),
        "query_ms_after": summarize([found.query_after.total_ms for found in complete]).to_dict(),
    }
    reasons = [found.reason for found in complete if found.reason]
    if reasons:
        entry["reason"] = reasons[0]
    return entry


def output_of(collected: Collected) -> SuiteOutput:
    engines = [comparison(name, collected.samples[name]) for name in MEASURED]
    engines.append({"engine": SPARK, "status": "not_run", "reason": SPARK_REASON})
    output = SuiteOutput(engines=engines)
    if collected.reads_per_file is not None:
        output.coefficients["requests_per_file_read"] = collected.reads_per_file
    if collected.extras is not None:
        output.operations.append(collected.extras.cost_entry())
        writes = collected.extras.writes_per_file()
        if writes is not None:
            output.coefficients["requests_per_file_write"] = writes
    return output


def not_run_output(reason: str) -> SuiteOutput:
    engines = [{"engine": name, "status": "not_run", "reason": reason} for name in MEASURED]
    engines.append({"engine": SPARK, "status": "not_run", "reason": SPARK_REASON})
    return SuiteOutput(engines=engines)


def run(options: Options, raw: RawLog) -> SuiteOutput:
    try:
        binaries = find_binaries()
    except BinariesMissingError as err:
        return not_run_output(f"the local service stack is not installed: {', '.join(err.missing)}")
    meter = RequestMeter()
    root = options.work_dir / "engines"
    stack = Stack(StackConfig(state_root=root / "stack", tie_to_parent=True), meter, SystemClock(), binaries=binaries)
    collected = Collected()
    workload = QUICK if options.quick else FULL
    try:
        stack.up()
        for number in range(options.runs):
            warehouse = f"bench-{number}"
            stack.create_warehouse(warehouse)
            clients = Clients(stack, meter, warehouse, workload, root / f"sandbox-{number}")
            try:
                clients.writer_catalog.create_namespace(NAMESPACE)
                run_once(clients, raw, number, collected)
            finally:
                clients.close()
                stack.drop_warehouse(warehouse)
    finally:
        stack.down()
    return output_of(collected)
