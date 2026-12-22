"""Spark as a reader and as the compaction baseline.

The tests without a mark use a scripted process. Those that need the real thing are marked
slow and skip, with the reason, where Spark is not installed.
"""

from __future__ import annotations

import json
import sys
import types
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from tests.adapters.conftest import Local, rows, sorted_rows
from tests.support.env import Env
from tests.support.spark import running_spark
from tests.support.tables import DAY1, keys_of, rows_on
from tidewater.adapters import spark, spark_driver
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.readers import PyIcebergReader
from tidewater.adapters.sandbox import ProcessResult
from tidewater.adapters.spark import SparkEngine, SparkInstallation, SparkProcess, SparkReader
from tidewater.core.errors import EnvironmentProblemError, ReadFailedError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest, Reader
from tidewater.core.types import OpKind
from tidewater.iceberg.datafile import write_position_delete_file
from tidewater.stack.checksums import Recorded, default_checksums_file, parse_checksums

S3 = CatalogConfig("rest", "http://c", "wh", "http://s3", "key-id", "key-secret", "eu-west-1")


def answered(answer: dict[str, Any]) -> ProcessResult:
    return ProcessResult(0, json.dumps(answer), "", timed_out=False, duration_ms=1.0)


class ScriptedSpark(SparkProcess):
    """Answers every request with one result and keeps the requests."""

    def __init__(self, sandbox: Path, result: ProcessResult) -> None:
        super().__init__(SparkInstallation(sandbox), sandbox)
        self.result = result
        self.requests: list[dict[str, Any]] = []

    def warm_up(self) -> str:
        return "4 with Iceberg 1"

    def ask(self, request: Any) -> ProcessResult:
        self.requests.append(dict(request))
        return self.result


def compact(engine: SparkEngine, table: str, **options: Any) -> Outcome:
    run = engine.start(MaintenanceRequest(table, OpKind.COMPACT, options=options))
    run.step()
    return run.outcome()


# --- without Spark --------------------------------------------------------------------------


def test_a_missing_installation_names_every_missing_part(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblemError, match="Spark is not installed") as caught:
        SparkInstallation.find(tmp_path)
    assert all(part in str(caught.value) for part in (spark.JDK, spark.SPARK, *spark.JARS))


def test_every_pinned_part_has_a_recorded_checksum() -> None:
    recorded = default_checksums_file()
    assert recorded is not None
    entries = parse_checksums(recorded.read_text(encoding="utf-8"))
    names = {entry.name for entry in entries if isinstance(entry, Recorded)}
    assert {"OpenJDK21U-jdk_x64_linux_hotspot_21.0.13.1_2.tar.gz", f"{spark.SPARK}.tgz", *spark.JARS} <= names


def test_the_command_line_has_the_heap_limit_and_no_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []

    def refuse(argv: list[str], **_settings: object) -> None:
        started.append(argv)
        raise EnvironmentProblemError("not here")

    monkeypatch.setattr(spark, "SandboxedSession", refuse)
    process = SparkProcess(SparkInstallation(tmp_path), tmp_path, secrets=S3.secrets())
    with pytest.raises(EnvironmentProblemError, match="not here"):
        process.warm_up()
    interpreter, isolated, _driver, settings = started[0]
    assert (interpreter, isolated) == (sys.executable, "-I")
    assert json.loads(settings)["spark.driver.memory"] == "1g"
    assert "key-secret" not in settings


def test_catalog_properties_follow_the_configuration() -> None:
    rest = spark.catalog_properties(S3)
    assert (rest["type"], rest["uri"], rest["warehouse"]) == ("rest", "http://c", "wh")
    assert (rest["s3.secret-access-key"], rest["client.region"]) == ("key-secret", "eu-west-1")
    local = spark.catalog_properties(CatalogConfig("sql", "sqlite:////w/c.db", "file:///w"))
    assert local["uri"] == "jdbc:sqlite:/w/c.db"
    assert local["io-impl"].endswith("HadoopFileIO")
    mounted = spark.mounted_file_io("/named", "/real/dir")
    assert mounted["hadoop.fs.viewfs.mounttable.tidewater.link./named"] == "file:///real/dir"


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (answered({"status": "failed", "detail": "NotFoundException: gone"}), "spark: NotFoundException: gone"),
        (ProcessResult(None, "", "slow", timed_out=True, duration_ms=1.0), "spark: stdout: '' stderr: 'slow'"),
        (ProcessResult(137, "", "killed", timed_out=False, duration_ms=1.0), "spark: stdout: '' stderr: 'killed'"),
    ],
)
def test_whatever_ends_a_read_is_a_failed_read(
    local: Local, tmp_path: Path, result: ProcessResult, reason: str
) -> None:
    process = ScriptedSpark(tmp_path, result)
    reader: Reader = SparkReader(process, spark.file_io(local.config))
    with pytest.raises(ReadFailedError) as caught:
        reader.read(local.state(local.create("t")), 7)
    assert str(caught.value) == reason
    assert process.requests[0]["snapshot"] == 7


def test_a_spark_that_does_not_start_is_an_environment_problem_and_a_skip(
    local: Local, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The driver really runs here, and ends because the installation is an empty directory."""
    broken = SparkInstallation(tmp_path / "opt")
    process = SparkProcess(broken, tmp_path / "sandbox")
    state = local.state(local.create("t"))
    with pytest.raises(EnvironmentProblemError, match=r"^Spark did not start: .*pyspark"):
        SparkReader(process, spark.file_io(local.config)).read(state)
    with pytest.raises(EnvironmentProblemError, match="did not start"):
        SparkEngine(process, local.config)
    assert process.pid is None
    monkeypatch.setattr(SparkInstallation, "find", lambda: broken)
    with pytest.raises(pytest.skip.Exception, match="Spark did not start"):
        next(running_spark(tmp_path / "fixture"))


def test_the_baseline_compacts_whole_tables_with_defaults_only(tmp_path: Path) -> None:
    process = ScriptedSpark(tmp_path, answered({"status": "nothing-to-do"}))
    engine = SparkEngine(process, S3)
    protocol: MaintenanceEngine = engine
    assert (protocol.name, engine.version, engine.capabilities()) == (
        "spark",
        "4 with Iceberg 1",
        frozenset({OpKind.COMPACT}),
    )
    process.result = answered({"status": "committed", "detail": "rewritten_data_files_count 9"})
    done = compact(engine, "ns.t")
    assert done.kind is OutcomeKind.COMMITTED
    assert "rewritten_data_files_count 9" in done.reason
    assert process.requests[-1]["table"] == "ns.t"
    assert compact(engine, "ns.t", min_input_files=2).kind is OutcomeKind.UNSUPPORTED
    assert len(process.requests) == 1


def test_driver_text_is_escaped_and_java_errors_are_cut_to_their_causes() -> None:
    assert spark_driver.sql_text("a'b\\c") == "'a\\'b\\\\c'"
    assert spark_driver.quoted("ns.a`b") == "`ns`.`a``b`"

    class Java:
        def __init__(self, text: str, cause: Java | None = None) -> None:
            self.text, self.cause = text, cause

        def toString(self) -> str:  # noqa: N802 - the Java name
            return f"{self.text}\n\tat a.stack.Frame"

        def getCause(self) -> Java | None:  # noqa: N802 - the Java name
            return self.cause

    error = RuntimeError("py4j")
    assert spark_driver.message_of(error) == "RuntimeError: py4j"
    error.java_exception = Java("SparkException: job", Java("NotFoundException: f"))  # type: ignore[attr-defined]  # what py4j sets
    assert spark_driver.message_of(error) == "SparkException: job; caused by NotFoundException: f"


class FakeSession:
    """Stands for ``SparkSession`` and its builder: keeps the settings and the statements."""

    version = "4"

    def __init__(self) -> None:
        self.builder = self.conf = self
        self.settings: dict[str, str] = {}
        self.statements: list[str] = []
        self.counts = {"rewritten_data_files_count": 0, "rewritten_delete_files_count": 0}

    def config(self, key: str, value: str) -> FakeSession:
        self.settings[key] = value
        return self

    set = config

    def getOrCreate(self) -> FakeSession:  # noqa: N802 - the PySpark name
        return self

    def sql(self, statement: str) -> FakeSession:
        self.statements.append(statement)
        if "VERSION AS OF 13" in statement:
            raise ValueError("no such snapshot")
        return self

    def toArrow(self) -> pa.Table:  # noqa: N802 - the PySpark name
        return rows(0, 3)

    def first(self) -> FakeSession:
        return self

    def asDict(self) -> dict[str, int]:  # noqa: N802 - the PySpark name
        return self.counts


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    fake = FakeSession()
    module = types.ModuleType("pyspark.sql")
    module.SparkSession = fake  # type: ignore[attr-defined]  # a stand-in for the module of SPARK_HOME
    monkeypatch.setitem(sys.modules, "pyspark", types.ModuleType("pyspark"))
    monkeypatch.setitem(sys.modules, "pyspark.sql", module)
    return fake


def test_the_driver_takes_the_table_out_of_its_catalog_also_after_a_failed_read(
    tmp_path: Path, session: FakeSession
) -> None:
    driver = spark_driver.SparkDriver({"spark.master": "local[2]"})
    output = tmp_path / "rows.arrow"
    request = {
        "op": "read",
        "catalog": {"uri": "u"},
        "metadata": "file:///m.json",
        "snapshot": 7,
        "output": str(output),
    }
    assert driver.answer(request) == {"status": "ok"}
    assert pa.ipc.open_file(output.read_bytes()).read_all() == rows(0, 3)
    assert session.settings["spark.sql.catalog.catalog0.uri"] == "u"
    assert session.statements[-2:] == [
        "SELECT * FROM catalog0.reads.state VERSION AS OF 7",
        "DROP TABLE catalog0.reads.state",
    ]
    failed = driver.answer({**request, "snapshot": 13})
    assert failed == {"status": "failed", "detail": "ValueError: no such snapshot"}
    assert session.statements[-1] == "DROP TABLE catalog0.reads.state"
    driver.answer({**request, "catalog": {"uri": "other"}, "snapshot": None})
    assert session.statements[-2] == "SELECT * FROM catalog1.reads.state"


def test_the_driver_runs_both_procedures_and_says_whether_one_changed_the_table(session: FakeSession) -> None:
    driver = spark_driver.SparkDriver({})
    request = {"op": "compact", "name": "tidewater", "catalog": {}, "table": "ns.t"}
    assert driver.answer(request)["status"] == "nothing-to-do"
    assert session.statements == [
        "CALL tidewater.system.rewrite_data_files(table => 'tidewater.`ns`.`t`')",
        "CALL tidewater.system.rewrite_position_delete_files(table => 'tidewater.`ns`.`t`')",
    ]
    session.counts["rewritten_delete_files_count"] = 4
    assert driver.answer(request) == {
        "status": "committed",
        "detail": "rewritten_data_files_count 0, rewritten_delete_files_count 4",
    }


# --- with Spark -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def process(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SparkProcess]:
    yield from running_spark(tmp_path_factory.mktemp("spark"))


TYPED = pa.table(
    {
        "k": pa.array([1, 2, 3], pa.int64()),
        "i": pa.array([-(2**31), None, 2**31 - 1], pa.int32()),
        "flag": pa.array([True, None, False]),
        "single": pa.array([0.1, None, float("inf")], pa.float32()),
        "double": pa.array([0.1, None, -0.0], pa.float64()),
        "day": pa.array([date(1969, 12, 31), None, date(2026, 12, 22)]),
        "ts": pa.array([datetime(1969, 12, 31, 23, 59, 59, 999999), None, datetime(2026, 1, 2)], pa.timestamp("us")),
        "tz": pa.array([datetime(1969, 12, 31, 23, 59, 59, 999999, UTC), None, None], pa.timestamp("us", "UTC")),
        "small": pa.array([Decimal("-1.10"), None, Decimal("9999999999.99")], pa.decimal128(12, 2)),
        "wide": pa.array([Decimal(10**37), None, Decimal(-1)], pa.decimal128(38, 0)),
        "text": pa.array(["", None, "it's \\ \u00fc"]),
        "raw": pa.array([b"", None, b"\x00\xff"], pa.binary()),
        "nested": pa.array(
            [{"a": "x", "b": {"c": 1}}, None, {"a": None, "b": None}],
            pa.struct([("a", pa.string()), ("b", pa.struct([("c", pa.int32())]))]),
        ),
        "items": pa.array([[1, None], None, []], pa.list_(pa.int64())),
        "pairs": pa.array([[("a", 1), ("b", None)], None, []], pa.map_(pa.string(), pa.int64())),
    }
)


@pytest.mark.slow
def test_types_nulls_and_nested_values_come_back_exactly(local: Local, process: SparkProcess) -> None:
    local.catalog.create_table("ns.typed", TYPED.schema).append(TYPED)
    state = local.state("ns.typed")
    read = SparkReader(process, spark.file_io(local.config)).read(state).sort_by("k")
    expected = PyIcebergReader.for_config(local.config).read(state).sort_by("k")
    assert read.column_names == TYPED.column_names
    assert read.to_pylist() == expected.to_pylist() == TYPED.to_pylist()
    scalar = [name for name in TYPED.column_names if name not in ("text", "raw", "nested", "items", "pairs")]
    assert read.select(scalar).schema.types == TYPED.select(scalar).schema.types


@pytest.mark.slow
def test_a_read_is_of_one_state_and_leaves_the_table_as_it_was(local: Local, process: SparkProcess) -> None:
    identifier = local.create("t", rows(0, 5))
    first = local.state(identifier)
    local.catalog.load_table(identifier).append(rows(5, 9))
    second = local.state(identifier)
    root = Path(local.config.warehouse.removeprefix("file://"))
    before = {path: path.stat().st_mtime_ns for path in root.rglob("*") if path.is_file()}
    reader = SparkReader(process, spark.file_io(local.config))
    assert sorted_rows(reader.read(first)) == sorted_rows(rows(0, 5))
    assert sorted_rows(reader.read(second)) == sorted_rows(rows(0, 9))
    assert sorted_rows(reader.read(second, local.snapshot_ids(identifier)[0])) == sorted_rows(rows(0, 5))
    assert reader.read(local.state(local.create("empty"))).num_rows == 0
    after = {path: path.stat().st_mtime_ns for path in root.rglob("*") if path.is_file()}
    assert {path: after.get(path) for path in before} == before


@pytest.mark.slow
def test_a_missing_data_file_fails_the_read_and_the_session_goes_on(local: Local, process: SparkProcess) -> None:
    identifier = local.create("t", rows(0, 5))
    state = local.state(identifier)
    whole = local.state(local.create("whole", rows(0, 3)))
    (data,) = Path(local.config.warehouse.removeprefix("file://")).glob("ns/t/data/**/*.parquet")
    data.unlink()
    reader = SparkReader(process, spark.file_io(local.config))
    with pytest.raises(ReadFailedError, match=rf"^spark: .*{data.name}"):
        reader.read(state)
    pid = process.pid
    assert reader.read(whole).num_rows == 3
    assert process.pid == pid


@pytest.mark.slow
def test_a_delete_file_is_read_again_at_every_read(local: Local, process: SparkProcess, tmp_path: Path) -> None:
    env = Env(tmp_path / "env")
    identifier = env.create_table(partitioned=False)
    data = env.append(identifier, rows_on(DAY1, range(5)))
    delete = env.delete_positions(identifier, data, [1])
    reader = SparkReader(process, spark.file_io(local.config))
    state = env.state(identifier)
    assert keys_of(reader.read(state)) == [0, 2, 3, 4]

    env.store.delete(delete.path)
    replaced = write_position_delete_file(env.store, delete.path, {data.path: [3]}, referenced_data_file=data.path)
    assert replaced.size_bytes == delete.size_bytes, "the manifest records the size"
    assert keys_of(reader.read(state)) == [0, 1, 2, 4]

    env.store.delete(delete.path)
    with pytest.raises(ReadFailedError, match=delete.path.rsplit("/", 1)[1]):
        reader.read(state)


@pytest.mark.slow
def test_a_process_that_was_closed_starts_again(local: Local, process: SparkProcess) -> None:
    state = local.state(local.create("t", rows(0, 5)))
    reader = SparkReader(process, spark.file_io(local.config))
    process.close()
    assert process.pid is None
    assert reader.read(state).num_rows == 5


@pytest.mark.slow
def test_the_baseline_compacts_a_local_table_and_keeps_its_rows(local: Local, process: SparkProcess) -> None:
    identifier = local.create("t", rows(0, 5))
    for start in range(5, 30, 5):
        local.catalog.load_table(identifier).append(rows(start, start + 5))
    engine = SparkEngine(process, local.config)
    assert engine.version == "4.0.5 with Iceberg 1.12.0"
    done = compact(engine, identifier)
    assert done.kind is OutcomeKind.COMMITTED, done.reason
    assert "rewritten_data_files_count 6, added_data_files_count 1" in done.reason
    after = local.catalog.load_table(identifier)
    assert len(list(after.scan().plan_files())) == 1
    assert sorted_rows(after.scan().to_arrow()) == sorted_rows(rows(0, 30))
    assert compact(engine, identifier).kind is OutcomeKind.NOTHING_TO_DO
    assert compact(engine, "ns.absent").kind is OutcomeKind.FAILED
