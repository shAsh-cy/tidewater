from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pytest
from pyiceberg.exceptions import CommitFailedException, ServiceUnavailableError
from pyiceberg.table import StaticTable

from tests.adapters.conftest import Local, needs_duckdb_iceberg, rows, sorted_rows
from tidewater.adapters.readers import DuckDBReader, PyIcebergReader, unsupported_reason
from tidewater.adapters.writers import DuckDBWriter, PyIcebergWriter, key_filter, merge_statement
from tidewater.core.errors import ReaderUnsupportedError, ReadFailedError, UsageError
from tidewater.core.protocols import DeleteMode, Reader, Writer

# DuckDB writer against a scripted connection


class Cursor:
    def __init__(self, result: list[tuple[int, int]]) -> None:
        self._result = result

    def fetchall(self) -> list[tuple[int, int]]:
        return self._result


class ScriptedDuck:
    """A connection whose table gains ``gains`` snapshots when a write statement runs."""

    def __init__(self, log: list[str], snapshots: dict[int, int], gains: int, error: str | None) -> None:
        self.log = log
        self.snapshots = snapshots
        self.gains = gains
        self.error = error

    def execute(self, query: str) -> Cursor:
        self.log.append(query)
        if "iceberg_snapshots" in query:
            return Cursor(list(self.snapshots.items()))
        for _ in range(self.gains):
            sequence = max(self.snapshots.values(), default=0) + 1
            self.snapshots[1000 + sequence] = sequence
        if self.error is not None:
            raise duckdb.TransactionException(self.error)
        return Cursor([])

    def sql(self, query: str) -> Any:
        raise AssertionError("writers do not use sql()")

    def register(self, view_name: str, python_object: object) -> None:
        self.log.append(f"register {view_name} {getattr(python_object, 'num_rows', '?')}")

    def unregister(self, view_name: str) -> None:
        self.log.append(f"unregister {view_name}")

    def close(self) -> None:
        self.log.append("close")


class Harness:
    def __init__(self, *, gains: int = 1, error: str | None = None, version: int = 2) -> None:
        self.log: list[str] = []
        self.snapshots = {1001: 1}
        self.connections = 0
        self.gains = gains
        self.error = error
        self.writer = DuckDBWriter(self.connect, lambda table: version)

    def connect(self) -> ScriptedDuck:
        self.connections += 1
        return ScriptedDuck(self.log, self.snapshots, self.gains, self.error)


def test_writers_satisfy_the_protocol(local: Local) -> None:
    writers: list[Writer] = [Harness().writer, PyIcebergWriter(local.catalog)]
    assert [w.name for w in writers] == ["duckdb", "pyiceberg"]


def test_duckdb_append_reports_the_new_snapshot() -> None:
    harness = Harness()
    result = harness.writer.append("ns.t", rows(0, 5))
    assert (result.committed, result.snapshot_id, result.reason) == (True, 1002, "")
    assert harness.log == [
        'SELECT snapshot_id, sequence_number FROM iceberg_snapshots(ice."ns"."t")',
        "register tidewater_rows 5",
        'INSERT INTO ice."ns"."t" SELECT * FROM tidewater_rows',
        "unregister tidewater_rows",
        'SELECT snapshot_id, sequence_number FROM iceberg_snapshots(ice."ns"."t")',
    ]
    harness.writer.append("ns.t", rows(5, 6))
    assert harness.connections == 1
    harness.writer.close()
    harness.writer.close()
    assert harness.log[-1] == "close"


def test_duckdb_delete_and_upsert_statements() -> None:
    harness = Harness()
    deleted = harness.writer.delete("ns.t", [1, 2, 3], DeleteMode.POSITION)
    assert deleted.committed
    assert 'DELETE FROM ice."ns"."t" WHERE "k" IN (SELECT "k" FROM tidewater_rows)' in harness.log
    assert "register tidewater_rows 3" in harness.log
    upserted = harness.writer.upsert("ns.t", rows(0, 2), DeleteMode.POSITION)
    assert upserted.snapshot_id == 1003
    assert harness.log[-3] == merge_statement('ice."ns"."t"', ["k", "s"])


def test_merge_statement_text() -> None:
    assert merge_statement("ice.ns.t", ["k", "s", "amt"]) == (
        'MERGE INTO ice.ns.t AS t USING tidewater_rows AS s ON t."k" = s."k" '
        'WHEN MATCHED THEN UPDATE SET "s" = s."s", "amt" = s."amt" '
        'WHEN NOT MATCHED THEN INSERT ("k", "s", "amt") VALUES (s."k", s."s", s."amt")'
    )
    assert "UPDATE" not in merge_statement("t", ["k"])
    with pytest.raises(ValueError, match="key column"):
        merge_statement("t", ["s"])
    with pytest.raises(UsageError):
        merge_statement("t", ["k", 'bad"name'])


@pytest.mark.parametrize(
    ("version", "mode", "fragment"),
    [
        (
            2,
            DeleteMode.DELETION_VECTOR,
            "duckdb writes position on format version 2; it cannot produce deletion-vector",
        ),
        (2, DeleteMode.EQUALITY, "cannot produce equality"),
        (3, DeleteMode.POSITION, "duckdb writes deletion-vector on format version 3; it cannot produce position"),
        (1, DeleteMode.POSITION, "duckdb writes no row-level deletes on format version 1"),
    ],
)
def test_duckdb_refuses_modes_it_cannot_produce(version: int, mode: DeleteMode, fragment: str) -> None:
    harness = Harness(version=version)
    for result in (harness.writer.delete("ns.t", [1], mode), harness.writer.upsert("ns.t", rows(0, 1), mode)):
        assert not result.committed
        assert fragment in result.reason
    assert harness.log == []


def test_duckdb_deletion_vector_mode_on_v3() -> None:
    assert Harness(version=3).writer.delete("ns.t", [1], DeleteMode.DELETION_VECTOR).committed


def test_duckdb_statement_that_changes_nothing() -> None:
    result = Harness(gains=0).writer.delete("ns.t", [99], DeleteMode.POSITION)
    assert (result.committed, result.snapshot_id) == (False, None)
    assert "no new snapshot" in result.reason


def test_duckdb_error_without_commit_replaces_the_connection() -> None:
    harness = Harness(gains=0, error="Failed to commit: HTTP 409")
    result = harness.writer.append("ns.t", rows(0, 1))
    assert not result.committed
    assert result.reason == "TransactionException: Failed to commit: HTTP 409"
    assert "close" in harness.log
    assert harness.connections == 2


def test_duckdb_error_after_the_commit_landed_is_reported_as_ambiguous() -> None:
    harness = Harness(gains=1, error="Request returned HTTP 503")
    result = harness.writer.append("ns.t", rows(0, 1))
    assert (result.committed, result.snapshot_id) == (True, 1002)
    assert result.reason.startswith("ambiguous: writer raised but the table has a new snapshot")
    assert "HTTP 503" in result.reason


def test_duckdb_concurrent_snapshots_are_noted() -> None:
    result = Harness(gains=2).writer.append("ns.t", rows(0, 1))
    assert (result.committed, result.snapshot_id) == (True, 1003)
    assert "2 new snapshots" in result.reason


# PyIceberg writer against a local SqlCatalog


def test_pyiceberg_append_delete_and_upsert(local: Local) -> None:
    identifier = local.create("t")
    writer = PyIcebergWriter.for_config(local.config)
    reader = PyIcebergReader.for_config(local.config)

    appended = writer.append(identifier, rows(0, 10))
    assert appended.committed
    assert appended.snapshot_id == local.snapshot_ids(identifier)[-1]

    deleted = writer.delete(identifier, [1, 2, 3, 3], DeleteMode.POSITION)
    assert deleted.committed
    assert deleted.snapshot_id == local.snapshot_ids(identifier)[-1]
    assert deleted.snapshot_id != appended.snapshot_id
    assert "copy-on-write" in deleted.reason
    assert "position" in deleted.reason

    upserted = writer.upsert(identifier, rows(8, 12, tag="u"), DeleteMode.EQUALITY)
    assert upserted.committed
    assert upserted.snapshot_id == local.snapshot_ids(identifier)[-1]
    got = sorted_rows(reader.read(local.state(identifier)))
    assert [row["k"] for row in got] == [0, 4, 5, 6, 7, 8, 9, 10, 11]
    assert [row["s"] for row in got][-4:] == ["u8", "u9", "u10", "u11"]

    untouched = writer.delete(identifier, [500], DeleteMode.POSITION)
    assert not untouched.committed
    assert "no new snapshot" in untouched.reason
    assert writer.delete(identifier, [], DeleteMode.POSITION).reason == "no keys to delete"
    empty = writer.upsert(identifier, rows(0, 0), DeleteMode.POSITION)
    assert empty.snapshot_id == local.snapshot_ids(identifier)[-1]


def test_key_filter() -> None:
    assert key_filter([3, 1, 3]) == "k in (1, 3)"
    with pytest.raises(ValueError, match="at least one key"):
        key_filter([])


class FailingTable:
    """Raises on append, optionally after moving the table's snapshot."""

    def __init__(self, catalog: FailingCatalog) -> None:
        self._catalog = catalog

    def current_snapshot(self) -> Any:
        return self._catalog.snapshot

    def append(self, data: pa.Table) -> None:
        del data
        if self._catalog.lands:
            self._catalog.snapshot = type("Snapshot", (), {"snapshot_id": 77})()
        raise self._catalog.error


class FailingCatalog:
    def __init__(self, error: Exception, *, lands: bool) -> None:
        self.error = error
        self.lands = lands
        self.snapshot: Any = None

    def load_table(self, identifier: str) -> FailingTable:
        del identifier
        return FailingTable(self)


@pytest.mark.parametrize(
    ("error", "lands", "committed", "fragment"),
    [
        (CommitFailedException("branch main has changed"), False, False, "CommitFailedException: branch main"),
        (ServiceUnavailableError("503"), True, True, "ambiguous: writer raised but the table has a new snapshot"),
        (ServiceUnavailableError("503"), False, False, "ServiceUnavailableError: 503"),
        (ConnectionError("reset"), True, True, "ambiguous"),
    ],
)
def test_pyiceberg_writer_failures(error: Exception, lands: bool, committed: bool, fragment: str) -> None:
    writer = PyIcebergWriter(FailingCatalog(error, lands=lands))  # type: ignore[arg-type]  # a stub catalog
    result = writer.append("ns.t", rows(0, 1))
    assert result.committed is committed
    assert fragment in result.reason
    assert result.snapshot_id == (77 if committed else None)


# readers


def test_readers_satisfy_the_protocol(local: Local) -> None:
    readers: list[Reader] = [PyIcebergReader.for_config(local.config), DuckDBReader.for_config(local.config)]
    assert [r.name for r in readers] == ["pyiceberg", "duckdb"]


@needs_duckdb_iceberg
def test_both_readers_agree_and_time_travel(local: Local) -> None:
    identifier = local.create("t", rows(0, 20))
    writer = PyIcebergWriter(local.catalog)
    first = local.snapshot_ids(identifier)[0]
    writer.delete(identifier, [3, 4], DeleteMode.POSITION)
    writer.append(identifier, rows(100, 103, tag="z"))
    state = local.state(identifier)

    pyiceberg_reader = PyIcebergReader.for_config(local.config)
    duckdb_reader = DuckDBReader.for_config(local.config)
    try:
        current = sorted_rows(pyiceberg_reader.read(state))
        assert current == sorted_rows(duckdb_reader.read(state))
        assert len(current) == 21
        assert current[-1] == {"k": 102, "s": "z102"}

        old = sorted_rows(pyiceberg_reader.read(state, first))
        assert old == sorted_rows(duckdb_reader.read(state, first))
        assert [row["k"] for row in old] == list(range(20))
    finally:
        duckdb_reader.close()
        duckdb_reader.close()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ValueError("PyIceberg does not yet support equality deletes: see issue"), "equality deletes"),
        (NotImplementedError("deletion vectors"), "deletion vectors"),
        (NotImplementedError(), "NotImplementedError"),
        (duckdb.NotImplementedException("Equality deletes need the relevant columns"), "Equality deletes"),
        (duckdb.NotSupportedError("deletion vectors"), "deletion vectors"),
        (ValueError("Cannot find snapshot 5"), None),
        (duckdb.IOException("HTTP 404 Not Found"), None),
        # Quality review M4: these words alone made a real failure a tolerated limitation.
        (duckdb.InvalidInputException("this table feature is not supported"), None),
        (duckdb.IOException("HTTP 400: the operation is not supported by this endpoint"), None),
        (ValueError("unsupported compression codec in s3://b/t/data/1.parquet"), None),
        (OSError("read not implemented for this file system"), None),
    ],
)
def test_unsupported_reason(error: BaseException, expected: str | None) -> None:
    reason = unsupported_reason(error)
    assert (reason is None) if expected is None else (reason is not None and expected in reason)


def test_pyiceberg_reader_maps_unsupported_states(local: Local, monkeypatch: pytest.MonkeyPatch) -> None:
    identifier = local.create("t", rows(0, 3))
    state = local.state(identifier)
    reader = PyIcebergReader.for_config(local.config)

    def refuse(location: str, properties: dict[str, str]) -> StaticTable:
        del location, properties
        raise ValueError("PyIceberg does not yet support equality deletes: https://example.invalid")

    monkeypatch.setattr(StaticTable, "from_metadata", refuse)
    with pytest.raises(ReaderUnsupportedError, match="pyiceberg: PyIceberg does not yet support equality deletes"):
        reader.read(state)


def test_pyiceberg_reader_reports_other_errors_as_failed_reads(local: Local) -> None:
    identifier = local.create("t", rows(0, 3))
    with pytest.raises(ReadFailedError, match="pyiceberg: ValueError: Snapshot not found") as caught:
        PyIcebergReader.for_config(local.config).read(local.state(identifier), snapshot_id=12345)
    assert isinstance(caught.value.__cause__, ValueError)


def test_a_missing_data_file_is_a_failed_read_not_a_raw_error(local: Local) -> None:
    """Quality review M4: the Reader protocol names two errors; a raw OSError was a third."""
    identifier = local.create("t", rows(0, 3))
    state = local.state(identifier)
    for file in local.catalog.load_table(identifier).inspect.files().column("file_path").to_pylist():
        Path(file.removeprefix("file://")).unlink()
    with pytest.raises(ReadFailedError, match="pyiceberg: "):
        PyIcebergReader.for_config(local.config).read(state)


class RefusingDuck:
    def __init__(self, error: duckdb.Error) -> None:
        self.error = error
        self.closed = False
        self.queries: list[str] = []

    def sql(self, query: str) -> Any:
        self.queries.append(query)
        raise self.error

    def close(self) -> None:
        self.closed = True


def test_duckdb_reader_maps_unsupported_states(local: Local) -> None:
    state = local.state(local.create("t", rows(0, 3)))
    connection = RefusingDuck(duckdb.NotImplementedException("equality deletes are not implemented"))
    reader = DuckDBReader(lambda: connection)  # type: ignore[arg-type, return-value]  # a stub connection
    with pytest.raises(ReaderUnsupportedError, match="duckdb: equality deletes"):
        reader.read(state, snapshot_id=42)
    assert connection.closed
    assert connection.queries[0].endswith(", snapshot_from_id = 42)")
    assert f"iceberg_scan('{state.metadata_location}'" in connection.queries[0]


def test_duckdb_reader_reports_other_errors_as_failed_reads(local: Local) -> None:
    state = local.state(local.create("t", rows(0, 3)))
    reader = DuckDBReader(lambda: RefusingDuck(duckdb.IOException("HTTP 404")))  # type: ignore[arg-type, return-value]  # a stub connection
    with pytest.raises(ReadFailedError, match="duckdb: IOException: HTTP 404") as caught:
        reader.read(state)
    assert isinstance(caught.value.__cause__, duckdb.IOException)
