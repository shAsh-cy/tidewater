"""End-to-end check of the engine tier's plumbing against a running local stack.

``run_smoke`` creates a warehouse, writes through DuckDB (INSERT, DELETE, MERGE INTO),
compares the proxy's counts with the objects on disk, parks a writer at the hold gate while
another commit lands, injects commit faults, measures the proxy's per-request overhead and
drops the warehouse. ``tools/engine_smoke.py`` and the engine-tier test both call it.
"""

from __future__ import annotations

import os
import statistics
import threading
import time
from dataclasses import dataclass

import boto3
import pyarrow as pa
from botocore.config import Config
from pyiceberg.catalog import load_catalog

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.readers import DuckDBReader, PyIcebergReader
from tidewater.adapters.writers import DuckDBWriter, PyIcebergWriter
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.protocols import DeleteMode, TableState, WriteResult
from tidewater.meter.meter import RequestMeter
from tidewater.meter.prices import load_price_table
from tidewater.stack.catalog_proxy import FaultKind
from tidewater.stack.forward import succeeded
from tidewater.stack.proxy import under
from tidewater.stack.stack import Stack, Warehouse

TABLE = "ns.smoke"


class SmokeCheckError(EnvironmentProblemError):
    """The stack is running but one of the smoke checks did not hold."""


@dataclass(frozen=True, slots=True)
class Overhead:
    """Latency of one small GET, direct to the S3 endpoint and through the proxy, in microseconds.

    The client runs in the same process as the proxy. ``load_average_1m`` records how busy
    the machine was, because the figures move with it.
    """

    samples: int
    object_bytes: int
    direct_median_us: float
    proxied_median_us: float
    direct_p95_us: float
    proxied_p95_us: float
    load_average_1m: float

    @property
    def added_median_us(self) -> float:
        return self.proxied_median_us - self.direct_median_us


@dataclass(frozen=True, slots=True)
class SmokeReport:
    rows: int
    objects_on_disk: int
    bytes_on_disk: int
    requests_by_client: dict[str, dict[str, int]]
    hold_reached: bool
    faults_fired: dict[str, int]
    overhead: Overhead

    def to_dict(self) -> dict[str, object]:
        overhead = self.overhead
        return {
            "rows": self.rows,
            "objects_on_disk": self.objects_on_disk,
            "bytes_on_disk": self.bytes_on_disk,
            "requests_by_client": self.requests_by_client,
            "hold_reached": self.hold_reached,
            "faults_fired": self.faults_fired,
            "proxy_overhead": {
                "samples": overhead.samples,
                "object_bytes": overhead.object_bytes,
                "direct_median_us": round(overhead.direct_median_us, 1),
                "proxied_median_us": round(overhead.proxied_median_us, 1),
                "added_median_us": round(overhead.added_median_us, 1),
                "direct_p95_us": round(overhead.direct_p95_us, 1),
                "proxied_p95_us": round(overhead.proxied_p95_us, 1),
                "load_average_1m": round(overhead.load_average_1m, 2),
            },
        }


def keyed_rows(start: int, stop: int, tag: str) -> pa.Table:
    """Rows with the unique int64 key column ``k`` and one string column."""
    keys = pa.array(range(start, stop), type=pa.int64())
    return pa.table({"k": keys, "s": pa.array([tag] * len(keys), type=pa.string())})


def _require(condition: object, message: str) -> None:
    """Raise ``SmokeCheckError(message)`` unless ``condition`` is truthy."""
    if not condition:
        raise SmokeCheckError(message)


def _committed(step: str, result: WriteResult) -> WriteResult:
    _require(result.committed, f"{step} did not commit: {result.reason}")
    return result


def disk_objects(warehouse: Warehouse) -> dict[str, int]:
    """Object key to size for every object file under the warehouse's bucket directory."""
    root = warehouse.bucket_dir
    return {
        path.relative_to(root).as_posix(): path.stat().st_size
        for path in root.rglob("*")
        if path.is_file() and not any(part.startswith(".") for part in path.relative_to(root).parts)
    }


def check_counts_match_disk(stack: Stack, warehouse: Warehouse) -> dict[str, int]:
    """Replay the proxy's records for the bucket and compare the result with the disk.

    Every successful object write adds its key with its payload bytes (a multipart upload
    counts the sum of its parts; keys ending in ``/`` are directory markers some clients
    create and are skipped), every successful
    delete removes it (single or multi-object). The surviving keys and sizes must equal the files on disk.
    """
    _require(stack.s3_proxy.settle(), "the S3 proxy still had requests in flight")
    expected: dict[str, int] = {}
    parts: dict[str, int] = {}
    for record in stack.s3_proxy.records():
        if record.bucket != warehouse.bucket or not succeeded(record.status) or record.key.endswith("/"):
            continue
        if record.api == "UploadPart":
            parts[record.upload_id] = parts.get(record.upload_id, 0) + record.payload_bytes
        elif record.api == "CompleteMultipartUpload":
            expected[record.key] = parts.pop(record.upload_id, 0)
        elif record.api == "PutObject":
            expected[record.key] = record.payload_bytes
        elif record.api == "DeleteObject":
            expected.pop(record.key, None)
        for key in record.deleted_keys:
            expected.pop(key, None)
    on_disk = disk_objects(warehouse)
    missing = sorted(set(expected) - set(on_disk))
    extra = sorted(set(on_disk) - set(expected))
    _require(not missing and not extra, f"proxy and disk disagree: not on disk {missing[:3]}, not counted {extra[:3]}")
    wrong = sorted(key for key, size in expected.items() if on_disk[key] != size)
    _require(not wrong, f"byte counts differ from file sizes for {wrong[:3]}")
    return on_disk


def measure_overhead(stack: Stack, warehouse: Warehouse, key: str, samples: int) -> Overhead:
    """Time ``samples`` GETs of one object directly and through the ``reader`` listener, interleaved."""
    endpoints = stack.endpoints("reader")
    urls = {"direct": f"http://127.0.0.1:{stack.ports.s3}", "proxied": endpoints.s3_endpoint}
    config = Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1, "mode": "standard"})
    clients = {
        name: boto3.client(
            "s3",
            endpoint_url=url,
            aws_access_key_id=endpoints.access_key_id,
            aws_secret_access_key=endpoints.secret_access_key,
            region_name=endpoints.region,
            config=config,
        )
        for name, url in urls.items()
    }
    timings: dict[str, list[float]] = {"direct": [], "proxied": []}
    size = 0
    for index in range(samples + 5):
        for name, client in clients.items():
            started = time.perf_counter_ns()
            size = len(client.get_object(Bucket=warehouse.bucket, Key=key)["Body"].read())
            if index >= 5:
                timings[name].append((time.perf_counter_ns() - started) / 1000)
    for client in clients.values():
        client.close()

    def p95(values: list[float]) -> float:
        return sorted(values)[int(0.95 * (len(values) - 1))]

    return Overhead(
        samples=samples,
        object_bytes=size,
        direct_median_us=statistics.median(timings["direct"]),
        proxied_median_us=statistics.median(timings["proxied"]),
        direct_p95_us=p95(timings["direct"]),
        proxied_p95_us=p95(timings["proxied"]),
        load_average_1m=os.getloadavg()[0],
    )


class _Scenario:
    """State shared by the smoke steps for one warehouse."""

    def __init__(self, stack: Stack, warehouse: Warehouse) -> None:
        self.stack = stack
        self.warehouse = warehouse
        self.writer_config = CatalogConfig.for_stack(stack.endpoints("writer"), warehouse.name)
        self.engine_config = CatalogConfig.for_stack(stack.endpoints("engine"), warehouse.name)
        self.reader_config = CatalogConfig.for_stack(stack.endpoints("reader"), warehouse.name)
        self.catalog = load_catalog("tidewater-smoke", **self.reader_config.pyiceberg_properties())
        self.duckdb_writer = DuckDBWriter.for_config(self.writer_config)
        self.other_writer = PyIcebergWriter.for_config(self.engine_config)
        self.duckdb_reader = DuckDBReader.for_config(self.reader_config)
        self.pyiceberg_reader = PyIcebergReader.for_config(self.reader_config)

    def close(self) -> None:
        self.duckdb_writer.close()
        self.duckdb_reader.close()

    def state(self) -> TableState:
        table = self.catalog.load_table(TABLE)
        return TableState(TABLE, table.metadata, table.metadata_location)

    def keys(self) -> list[int]:
        """Sorted keys as both readers see them; the readers must agree."""
        state = self.state()
        first = self.pyiceberg_reader.read(state).sort_by("k")
        second = self.duckdb_reader.read(state).sort_by("k")
        _require(first.to_pylist() == second.to_pylist(), "pyiceberg and duckdb read different rows")
        keys: list[int] = first.column("k").to_pylist()
        return keys

    def write(self) -> None:
        self.catalog.create_namespace_if_not_exists("ns")
        self.catalog.create_table(TABLE, schema=keyed_rows(0, 1, "x").schema, properties={"format-version": "2"})
        writer = self.duckdb_writer
        _committed("INSERT", writer.append(TABLE, keyed_rows(0, 1000, "base")))
        _committed("DELETE", writer.delete(TABLE, list(range(10)), DeleteMode.POSITION))
        changed = pa.concat_tables([keyed_rows(5, 15, "merged"), keyed_rows(2000, 2005, "merged")])
        _committed("MERGE", writer.upsert(TABLE, changed, DeleteMode.POSITION))
        expected = [*range(5, 1000), *range(2000, 2005)]
        _require(self.keys() == expected, "rows after INSERT, DELETE and MERGE are not the expected ones")

    def hold_gate(self) -> bool:
        """Park the DuckDB writer at its first data file PUT while another commit lands."""
        before = self.keys()
        hold = self.stack.s3_proxy.hold("writer", under("/data/", method="PUT"))
        results: list[WriteResult] = []
        thread = threading.Thread(
            target=lambda: results.append(self.duckdb_writer.append(TABLE, keyed_rows(3000, 3010, "held")))
        )
        thread.start()
        try:
            reached = hold.wait_reached(30)
            _require(reached, "the writer never reached the hold gate")
            _require(self.keys() == before, "the table changed while the writer was parked")
            _committed("concurrent append", self.other_writer.append(TABLE, keyed_rows(4000, 4005, "between")))
            _require(not results, "the parked writer finished before it was released")
        finally:
            hold.release()
            thread.join(timeout=120)
        _require(len(results) == 1, "the released writer did not finish")
        _committed("held INSERT", results[0])
        _require(not hold.expired, "the hold timed out before it was released")
        _require(self.keys() == sorted([*before, *range(3000, 3010), *range(4000, 4005)]), "rows after the hold differ")
        return reached

    def faults(self) -> dict[str, int]:
        """Ambiguous and definite commit faults against a PyIceberg client on the engine listener."""
        proxy = self.stack.catalog_proxy
        fired: dict[str, int] = {}
        start = 5000
        for kind in (FaultKind.AMBIGUOUS_STATUS, FaultKind.AMBIGUOUS_DROP):
            before = self.keys()
            fault = proxy.arm("engine", kind, table=TABLE)
            result = _committed(kind.value, self.other_writer.append(TABLE, keyed_rows(start, start + 2, kind.value)))
            _require(result.reason.startswith("ambiguous:"), f"{kind.value}: the client saw no error: {result.reason}")
            _require(fault.wait_fired(10), f"{kind.value}: the fault did not fire")
            _require(
                self.keys() == sorted([*before, start, start + 1]),
                f"{kind.value}: the catalog did not apply the commit",
            )
            fired[kind.value] = fault.fired
            start += 10
        before = self.keys()
        fault = proxy.arm("engine", FaultKind.DEFINITE_CONFLICT, table=TABLE)
        marker = len(proxy.records(client="engine"))
        result = _committed("append after 409", self.other_writer.append(TABLE, keyed_rows(start, start + 2, "retry")))
        _require(fault.wait_fired(10), "definite conflict: the fault did not fire")
        _require(proxy.settle(), "the catalog proxy still had requests in flight")
        commits = [r for r in proxy.records(client="engine")[marker:] if r.commit_target == TABLE]
        statuses = [(r.status, r.upstream_status) for r in commits]
        _require(statuses[0] == (409, 0), f"definite conflict: first commit was {statuses[0]}, expected (409, 0)")
        _require(statuses[-1] == (200, 200), f"definite conflict: the retry ended with {statuses[-1]}")
        _require(self.keys() == sorted([*before, start, start + 1]), "definite conflict: rows after the retry differ")
        fired[FaultKind.DEFINITE_CONFLICT.value] = fault.fired
        return fired


def run_smoke(
    stack: Stack, meter: RequestMeter, *, warehouse_name: str = "smoke", overhead_samples: int = 200
) -> SmokeReport:
    """Run every check against a stack that is up. Raises ``SmokeCheckError`` on the first failure."""
    warehouse = stack.create_warehouse(warehouse_name)
    scenario = _Scenario(stack, warehouse)
    try:
        scenario.write()
        on_disk = check_counts_match_disk(stack, warehouse)
        reached = scenario.hold_gate()
        fired = scenario.faults()
        check_counts_match_disk(stack, warehouse)
        rows = len(scenario.keys())
        data_key = next(key for key in sorted(on_disk) if "/data/" in key)
        overhead = measure_overhead(stack, warehouse, data_key, overhead_samples)
        prices = load_price_table("r2")
        requests = {
            client: meter.requests(prices, operation=client).to_dict() for client in sorted(stack.s3_proxy.ports)
        }
        return SmokeReport(
            rows=rows,
            objects_on_disk=len(on_disk),
            bytes_on_disk=sum(on_disk.values()),
            requests_by_client=requests,
            hold_reached=reached,
            faults_fired=fired,
            overhead=overhead,
        )
    finally:
        scenario.close()
        stack.drop_warehouse(warehouse_name)
