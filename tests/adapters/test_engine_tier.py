from __future__ import annotations

import itertools
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa
import pytest
from pyiceberg.catalog import Catalog, load_catalog

from tests.adapters.conftest import rows, sorted_rows
from tests.stack.live import Live, live_stack
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import open_session, qualified_table
from tidewater.adapters.iceberg_go import IcebergGoEngine, locate_iceberg_go
from tidewater.adapters.pyiceberg_engine import PyIcebergEngine, default_environment_dir, environment_python
from tidewater.adapters.readers import DuckDBReader, PyIcebergReader
from tidewater.adapters.writers import DuckDBWriter, PyIcebergWriter
from tidewater.adapters.zamboni import ZamboniEngine, locate_zamboni
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import DeleteMode, MaintenanceEngine, MaintenanceRequest, TableState
from tidewater.core.types import OpKind, Phase
from tidewater.meter.prices import load_price_table
from tidewater.stack.catalog_proxy import Fault, FaultKind
from tidewater.stack.proxy import under
from tidewater.store.clock import SystemClock

pytestmark = pytest.mark.engine_tier
_names = itertools.count()


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Live]:
    with live_stack(tmp_path_factory.mktemp("adapters")) as running:
        yield running


@dataclass
class Scenario:
    """One warehouse with a writer, an engine and a reader identity."""

    live: Live
    name: str
    writer_config: CatalogConfig
    engine_config: CatalogConfig
    reader_config: CatalogConfig
    catalog: Catalog
    duckdb_writer: DuckDBWriter
    duckdb_reader: DuckDBReader
    faults: list[Fault] = field(default_factory=list)

    def reject_commits(self, table: str) -> Fault:
        """Arm a definite conflict for the engine's commits to ``table``; cancelled with the scenario."""
        fault = self.live.stack.catalog_proxy.arm("engine", FaultKind.DEFINITE_CONFLICT, table=table, count=100)
        self.faults.append(fault)
        return fault

    def create(self, table: str, format_version: int) -> None:
        session = open_session(self.writer_config, attach=True)
        try:
            session.execute('CREATE SCHEMA IF NOT EXISTS ice."ns"')
            session.execute(
                f"CREATE TABLE {qualified_table(table)} (k BIGINT, s VARCHAR) "
                f"WITH ('format-version'='{format_version}')"
            )
        finally:
            session.close()

    def state(self, table: str) -> TableState:
        loaded = self.catalog.load_table(table)
        return TableState(table, loaded.metadata, loaded.metadata_location)

    def read(self, table: str, snapshot_id: int | None = None) -> list[dict[str, object]]:
        """Rows as both readers return them; the readers must agree."""
        state = self.state(table)
        first = sorted_rows(PyIcebergReader.for_config(self.reader_config).read(state, snapshot_id))
        second = sorted_rows(self.duckdb_reader.read(state, snapshot_id))
        assert first == second
        return first

    def file_kinds(self, table: str) -> list[tuple[str, str]]:
        """(content, format) of every live file, as DuckDB reports them."""
        session = open_session(self.reader_config, attach=True)
        try:
            query = (
                f"SELECT content, file_format FROM iceberg_metadata({qualified_table(table)}) WHERE status != 'DELETED'"
            )
            return sorted(
                (str(content), str(file_format).lower()) for content, file_format in session.execute(query).fetchall()
            )
        finally:
            session.close()

    def fragment(self, table: str) -> list[dict[str, object]]:
        """Six small appends and one positional delete. Returns the expected rows."""
        writer = PyIcebergWriter.for_config(self.writer_config)
        for start in range(0, 60, 10):
            assert writer.append(table, rows(start, start + 10)).committed
        assert self.duckdb_writer.delete(table, [3, 13, 23], DeleteMode.POSITION).committed
        expected = self.read(table)
        assert [row["k"] for row in expected] == [k for k in range(60) if k not in (3, 13, 23)]
        return expected


@pytest.fixture
def scenario(live: Live) -> Iterator[Scenario]:
    name = f"adapters-{next(_names)}"
    live.stack.create_warehouse(name)
    configs = {
        client: CatalogConfig.for_stack(live.stack.endpoints(client), name) for client in ("writer", "engine", "reader")
    }
    instance = Scenario(
        live=live,
        name=name,
        writer_config=configs["writer"],
        engine_config=configs["engine"],
        reader_config=configs["reader"],
        catalog=load_catalog("tidewater-test", **configs["reader"].pyiceberg_properties()),
        duckdb_writer=DuckDBWriter.for_config(configs["writer"]),
        duckdb_reader=DuckDBReader.for_config(configs["reader"]),
    )
    try:
        yield instance
    finally:
        instance.duckdb_writer.close()
        instance.duckdb_reader.close()
        for fault in instance.faults:
            fault.cancel()
        live.stack.drop_warehouse(name)


def run(engine: MaintenanceEngine, table: str, op: OpKind, **options: object) -> Outcome:
    maintenance = engine.start(MaintenanceRequest(table, op, options=options))
    assert maintenance.step() is Phase.COMMIT
    assert maintenance.step() is None
    return maintenance.outcome()


def zamboni(scenario: Scenario, sandbox: Path) -> ZamboniEngine:
    try:
        locate_zamboni()
    except EnvironmentProblemError as exc:
        pytest.skip(str(exc))
    return ZamboniEngine.discover(scenario.engine_config, sandbox, SystemClock(), timeout_s=300)


def test_duckdb_writes_position_deletes_on_v2_and_both_readers_agree(scenario: Scenario) -> None:
    scenario.create("ns.t", 2)
    writer = scenario.duckdb_writer
    appended = writer.append("ns.t", rows(0, 200))
    deleted = writer.delete("ns.t", list(range(10)), DeleteMode.POSITION)
    upserted = writer.upsert("ns.t", pa.concat_tables([rows(5, 15, "u"), rows(500, 505, "u")]), DeleteMode.POSITION)
    assert all(result.committed for result in (appended, deleted, upserted))

    history = [snapshot.snapshot_id for snapshot in scenario.catalog.load_table("ns.t").metadata.snapshots]
    assert set(history) == {appended.snapshot_id, deleted.snapshot_id, upserted.snapshot_id}
    assert len(set(history)) == 3

    got = scenario.read("ns.t")
    assert [row["k"] for row in got] == [*range(5, 200), *range(500, 505)]
    assert {row["s"] for row in got if 5 <= int(str(row["k"])) < 15} == {f"u{k}" for k in range(5, 15)}
    kinds = scenario.file_kinds("ns.t")
    assert ("POSITION_DELETES", "parquet") in kinds
    assert all(file_format == "parquet" for _, file_format in kinds)

    first = scenario.read("ns.t", appended.snapshot_id)
    assert [row["k"] for row in first] == list(range(200))

    for mode in (DeleteMode.DELETION_VECTOR, DeleteMode.EQUALITY):
        refused = writer.delete("ns.t", [50], mode)
        assert not refused.committed
        assert "cannot produce" in refused.reason
    untouched = writer.delete("ns.t", [99999], DeleteMode.POSITION)
    assert not untouched.committed
    assert "no new snapshot" in untouched.reason
    assert [row["k"] for row in scenario.read("ns.t")] == [row["k"] for row in got]


def test_duckdb_writes_deletion_vectors_on_v3_and_both_readers_agree(scenario: Scenario) -> None:
    scenario.create("ns.t3", 3)
    writer = scenario.duckdb_writer
    assert writer.append("ns.t3", rows(0, 100)).committed
    assert not writer.delete("ns.t3", [1], DeleteMode.POSITION).committed
    assert writer.delete("ns.t3", [1, 2, 3], DeleteMode.DELETION_VECTOR).committed
    assert writer.upsert("ns.t3", rows(2, 6, "u"), DeleteMode.DELETION_VECTOR).committed
    assert ("POSITION_DELETES", "puffin") in scenario.file_kinds("ns.t3")
    got = scenario.read("ns.t3")
    assert [row["k"] for row in got] == [0, *range(2, 100)]
    assert [row["s"] for row in got[1:5]] == ["u2", "u3", "u4", "u5"]


def test_requests_are_attributed_to_the_client_that_made_them(scenario: Scenario) -> None:
    scenario.create("ns.t", 2)
    proxy = scenario.live.stack.s3_proxy
    assert proxy.settle()
    proxy.clear_records()
    assert scenario.duckdb_writer.append("ns.t", rows(0, 10)).committed
    assert PyIcebergWriter.for_config(scenario.engine_config).append("ns.t", rows(10, 20)).committed
    scenario.read("ns.t")
    assert proxy.settle()
    bucket = f"tw-{scenario.name}"
    by_client: dict[str, set[str]] = {}
    for record in proxy.records():
        if record.bucket == bucket:
            by_client.setdefault(record.client, set()).add(record.api)
    assert "PutObject" in by_client["writer"]
    assert {"CreateMultipartUpload", "UploadPart", "CompleteMultipartUpload"} <= by_client["engine"]
    assert by_client["reader"] <= {"GetObject", "HeadObject"}
    assert "PutObject" in by_client["catalog"]
    metadata_writes = [r for r in proxy.records(client="catalog") if r.bucket == bucket and r.api == "PutObject"]
    assert all(r.key.endswith(".metadata.json") for r in metadata_writes)


def test_zamboni_compacts_a_fragmented_table_and_readers_still_agree(scenario: Scenario, tmp_path: Path) -> None:
    scenario.create("ns.t", 2)
    expected = scenario.fragment("ns.t")
    assert scenario.file_kinds("ns.t").count(("DATA", "parquet")) == 6
    engine = zamboni(scenario, tmp_path / "sandbox")
    assert engine.name == "zamboni"
    assert re.fullmatch(r"\d+\.\d+\.\d+\S*", engine.version)
    meter = scenario.live.meter
    prices = load_price_table("r2")
    before = meter.requests(prices, operation="engine")

    compacted = run(engine, "ns.t", OpKind.COMPACT, min_input_files=2)
    assert compacted.kind is OutcomeKind.COMMITTED, compacted.reason
    assert "rewrote 6 file(s)" in compacted.reason
    assert scenario.read("ns.t") == expected
    assert scenario.file_kinds("ns.t").count(("DATA", "parquet")) == 1
    assert scenario.live.stack.s3_proxy.settle()
    after = meter.requests(prices, operation="engine")
    assert after.class_a > before.class_a
    assert after.class_b > before.class_b

    again = run(engine, "ns.t", OpKind.COMPACT, min_input_files=2)
    assert again.kind is OutcomeKind.NOTHING_TO_DO, again.reason

    dangling = run(engine, "ns.t", OpKind.DANGLING)
    assert dangling.kind is OutcomeKind.COMMITTED, dangling.reason
    assert scenario.read("ns.t") == expected
    assert scenario.file_kinds("ns.t") == [("DATA", "parquet")]

    # An age, not a time: Zamboni takes whole days and the adapter rounds up, so a cutoff of "now"
    # becomes one day as soon as a millisecond passes before the adapter reads its clock.
    preview = run(engine, "ns.t", OpKind.EXPIRE, older_than_age_ms=0, retain_last=1, allow_delete=False)
    assert preview.kind is OutcomeKind.NOTHING_TO_DO, preview.reason
    assert "expired 0 snapshot(s)" not in preview.reason, preview.reason
    assert len(scenario.catalog.load_table("ns.t").metadata.snapshots) > 1

    expired = run(engine, "ns.t", OpKind.EXPIRE, older_than_age_ms=0, retain_last=1, allow_delete=True)
    assert expired.kind is OutcomeKind.COMMITTED, expired.reason
    assert len(scenario.catalog.load_table("ns.t").metadata.snapshots) == 1
    assert scenario.read("ns.t") == expected

    orphans = run(engine, "ns.t", OpKind.ORPHANS, grace_ms=0, allow_delete=True)
    assert orphans.kind in (OutcomeKind.COMMITTED, OutcomeKind.NOTHING_TO_DO), orphans.reason
    assert scenario.read("ns.t") == expected
    assert "twsecret" not in "".join(o.reason for o in (compacted, again, dangling, expired, orphans))


def test_zamboni_reports_v3_compaction_as_unsupported_in_its_own_words(scenario: Scenario, tmp_path: Path) -> None:
    scenario.create("ns.t3", 3)
    for start in (0, 10, 20):
        assert scenario.duckdb_writer.append("ns.t3", rows(start, start + 10)).committed
    outcome = run(zamboni(scenario, tmp_path / "sandbox"), "ns.t3", OpKind.COMPACT, min_input_files=2)
    assert outcome.kind is OutcomeKind.UNSUPPORTED, outcome.reason
    assert "[blocker] format-version-3" in outcome.reason
    assert len(scenario.read("ns.t3")) == 30


def test_zamboni_run_on_a_missing_table_is_failed(scenario: Scenario, tmp_path: Path) -> None:
    scenario.create("ns.t", 2)
    outcome = run(zamboni(scenario, tmp_path / "sandbox"), "ns.absent", OpKind.COMPACT)
    assert outcome.kind is OutcomeKind.FAILED
    assert "NoSuchTableError" in outcome.reason


def test_hold_gate_parks_a_black_box_engine_while_a_writer_commits(scenario: Scenario, tmp_path: Path) -> None:
    scenario.create("ns.t", 2)
    scenario.fragment("ns.t")
    engine = zamboni(scenario, tmp_path / "sandbox")
    proxy = scenario.live.stack.s3_proxy
    hold = proxy.hold("engine", under("/data/", method="PUT"), timeout_s=120)
    outcomes: list[Outcome] = []
    thread = threading.Thread(target=lambda: outcomes.append(run(engine, "ns.t", OpKind.COMPACT, min_input_files=2)))
    thread.start()
    try:
        assert hold.wait_reached(120)
        assert outcomes == []
        landed = scenario.duckdb_writer.delete("ns.t", [40, 41], DeleteMode.POSITION)
        assert landed.committed, landed.reason
    finally:
        hold.release()
        thread.join(timeout=300)
    assert not hold.expired
    assert len(outcomes) == 1
    assert outcomes[0].kind in (OutcomeKind.COMMITTED, OutcomeKind.CONFLICT, OutcomeKind.VALIDATION), outcomes[0].reason
    snapshots = [snapshot.snapshot_id for snapshot in scenario.catalog.load_table("ns.t").metadata.snapshots]
    assert landed.snapshot_id in snapshots
    scenario.read("ns.t")


def test_definite_commit_failure_is_reported_as_a_conflict_by_zamboni(scenario: Scenario, tmp_path: Path) -> None:
    scenario.create("ns.t", 2)
    expected = scenario.fragment("ns.t")
    engine = zamboni(scenario, tmp_path / "sandbox")
    fault = scenario.reject_commits("ns.t")
    outcome = run(engine, "ns.t", OpKind.COMPACT, min_input_files=2)
    assert fault.fired >= 1
    assert outcome.kind is OutcomeKind.CONFLICT, outcome.reason
    assert "CommitFailedException" in outcome.reason
    assert scenario.read("ns.t") == expected


def test_pyiceberg_recipe_compaction_and_unsupported_operations(scenario: Scenario, tmp_path: Path) -> None:
    if not environment_python(default_environment_dir()).is_file():
        pytest.skip("the dedicated PyIceberg environment is not installed")
    scenario.create("ns.t", 2)
    expected = scenario.fragment("ns.t")
    engine = PyIcebergEngine.discover(scenario.engine_config, tmp_path / "sandbox", timeout_s=300)
    assert (engine.name, engine.version) == ("pyiceberg", "0.12.0")

    compacted = run(engine, "ns.t", OpKind.COMPACT)
    assert compacted.kind is OutcomeKind.COMMITTED, compacted.reason
    assert scenario.read("ns.t") == expected
    kinds = scenario.file_kinds("ns.t")
    assert kinds.count(("DATA", "parquet")) == 1
    history = [snapshot.snapshot_id for snapshot in scenario.catalog.load_table("ns.t").metadata.snapshots]
    assert set(compacted.snapshot_ids) <= set(history)
    current = scenario.catalog.load_table("ns.t").metadata.current_snapshot_id
    assert current in compacted.snapshot_ids

    expired = run(engine, "ns.t", OpKind.EXPIRE, older_than_ms=SystemClock().now_ms() + 1000)
    assert expired.kind is OutcomeKind.COMMITTED, expired.reason
    assert len(scenario.catalog.load_table("ns.t").metadata.snapshots) == 1
    assert scenario.read("ns.t") == expected

    for op in (OpKind.ORPHANS, OpKind.DANGLING):
        outcome = run(engine, "ns.t", op)
        assert outcome.kind is OutcomeKind.UNSUPPORTED
        assert "PyIceberg 0.12.0 has no" in outcome.reason
    assert "twsecret" not in compacted.reason + expired.reason


def iceberg_go(scenario: Scenario, sandbox: Path) -> IcebergGoEngine:
    try:
        locate_iceberg_go()
    except EnvironmentProblemError as exc:
        pytest.skip(str(exc))
    return IcebergGoEngine.discover(scenario.engine_config, sandbox, SystemClock(), timeout_s=300)


def test_iceberg_go_compacts_expires_and_cleans_and_readers_still_agree(scenario: Scenario, tmp_path: Path) -> None:
    scenario.create("ns.t", 2)
    expected = scenario.fragment("ns.t")
    engine = iceberg_go(scenario, tmp_path / "sandbox")
    assert engine.name == "iceberg-go"
    assert re.fullmatch(r"v\d+\.\d+\.\d+\S*", engine.version)
    proxy = scenario.live.stack.s3_proxy
    assert proxy.settle()
    proxy.clear_records()

    plan = run(engine, "ns.t", OpKind.COMPACT, dry_run=True)
    assert plan.kind is OutcomeKind.NOTHING_TO_DO, plan.reason
    assert "6 to rewrite" in plan.reason
    assert scenario.file_kinds("ns.t").count(("DATA", "parquet")) == 6

    compacted = run(engine, "ns.t", OpKind.COMPACT)
    assert compacted.kind is OutcomeKind.COMMITTED, compacted.reason
    assert "Rewrote 6" in compacted.reason
    assert scenario.read("ns.t") == expected
    assert scenario.file_kinds("ns.t") == [("DATA", "parquet")]
    assert proxy.settle()
    engine_apis = {record.api for record in proxy.records(client="engine")}
    assert {"GetObject", "PutObject"} <= engine_apis

    again = run(engine, "ns.t", OpKind.COMPACT)
    assert again.kind is OutcomeKind.NOTHING_TO_DO, again.reason

    cutoff = SystemClock().now_ms()
    preview = run(engine, "ns.t", OpKind.EXPIRE, older_than_ms=cutoff, retain_last=1, allow_delete=False)
    assert preview.kind is OutcomeKind.NOTHING_TO_DO, preview.reason
    assert len(scenario.catalog.load_table("ns.t").metadata.snapshots) > 1
    expired = run(engine, "ns.t", OpKind.EXPIRE, older_than_ms=cutoff, retain_last=1)
    assert expired.kind is OutcomeKind.COMMITTED, expired.reason
    assert len(scenario.catalog.load_table("ns.t").metadata.snapshots) == 1
    assert scenario.read("ns.t") == expected

    orphans = run(engine, "ns.t", OpKind.ORPHANS, grace_ms=0)
    assert orphans.kind in (OutcomeKind.COMMITTED, OutcomeKind.NOTHING_TO_DO), orphans.reason
    assert scenario.read("ns.t") == expected

    dangling = run(engine, "ns.t", OpKind.DANGLING)
    assert dangling.kind is OutcomeKind.UNSUPPORTED
    missing = run(engine, "ns.absent", OpKind.COMPACT)
    assert missing.kind is OutcomeKind.FAILED
    assert "NoSuchTableException" in missing.reason
    assert "twsecret" not in "".join(o.reason for o in (plan, compacted, again, preview, expired, orphans, missing))


def test_iceberg_go_compacts_a_v3_table_and_reports_a_rejected_commit_as_conflict(
    scenario: Scenario, tmp_path: Path
) -> None:
    scenario.create("ns.t3", 3)
    for start in (0, 10, 20):
        assert scenario.duckdb_writer.append("ns.t3", rows(start, start + 10)).committed
    expected = scenario.read("ns.t3")
    engine = iceberg_go(scenario, tmp_path / "sandbox")

    fault = scenario.reject_commits("ns.t3")
    rejected = run(engine, "ns.t3", OpKind.COMPACT, rewrite_all=True)
    assert fault.fired >= 1
    assert rejected.kind is OutcomeKind.CONFLICT, rejected.reason
    assert "CommitFailedException" in rejected.reason
    assert scenario.read("ns.t3") == expected
    fault.cancel()

    compacted = run(engine, "ns.t3", OpKind.COMPACT, rewrite_all=True)
    assert compacted.kind is OutcomeKind.COMMITTED, compacted.reason
    assert scenario.read("ns.t3") == expected
    assert scenario.file_kinds("ns.t3").count(("DATA", "parquet")) == 1
