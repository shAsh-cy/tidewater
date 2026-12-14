"""One rule decides between "this reader cannot read that" and "the read failed" in both tiers.

The reuse audit (M1) found the model-tier readers and the engine-tier readers judging the
same library error differently. Each case below is one row of its table.
"""

from __future__ import annotations

from typing import Any

import duckdb
import pytest
from pyiceberg.table import StaticTable

from tests.adapters.conftest import Local, needs_duckdb_iceberg, rows, sorted_rows
from tidewater.adapters import readers
from tidewater.adapters.duck import open_local_session
from tidewater.adapters.readers import DuckDBReader, PyIcebergReader
from tidewater.core.errors import ReaderUnsupportedError, ReadFailedError, TransientStoreError
from tidewater.core.protocols import Reader
from tidewater.harness import readers as harness_readers
from tidewater.store.fileio import StoreFileIO
from tidewater.store.local import LocalStore

UNSUPPORTED = ReaderUnsupportedError
FAILED = ReadFailedError

PYICEBERG_CASES = [
    (NotImplementedError("deletion vectors are not supported"), UNSUPPORTED),
    (ValueError("PyIceberg does not yet support equality deletes: see the issue"), UNSUPPORTED),
    (ValueError("found equality deletes in the scan"), UNSUPPORTED),
    (ValueError("file is equality delete encoded"), UNSUPPORTED),
    (ValueError("Cannot find snapshot 5"), FAILED),
    (OSError("No such file or directory"), FAILED),
    (TransientStoreError("the store timed out"), FAILED),
]
DUCKDB_CASES = [
    (duckdb.NotImplementedException("Equality deletes need the relevant columns"), UNSUPPORTED),
    (duckdb.NotSupportedError("deletion vectors"), UNSUPPORTED),
    (duckdb.IOException("HTTP 404 Not Found"), FAILED),
    (duckdb.InvalidInputException("this table feature is not supported"), FAILED),
]


class RefusingDuck:
    """A connection whose every query raises ``error``."""

    def __init__(self, error: duckdb.Error) -> None:
        self.error = error
        self.closed = False

    def sql(self, query: str) -> Any:
        del query
        raise self.error

    def close(self) -> None:
        self.closed = True


def pyiceberg_pair(local: Local) -> list[Reader]:
    """The engine-tier reader and the model-tier reader of the same table."""
    return [PyIcebergReader.for_config(local.config), harness_readers.PyIcebergReader(LocalStore())]


@pytest.mark.parametrize(("error", "expected"), PYICEBERG_CASES)
def test_both_pyiceberg_readers_classify_a_scan_error_the_same_way(
    local: Local, monkeypatch: pytest.MonkeyPatch, error: Exception, expected: type[Exception]
) -> None:
    state = local.state(local.create("t", rows(0, 3)))
    head = local.snapshot_ids("ns.t")[-1]

    def refuse(self: StaticTable, *args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(StaticTable, "scan", refuse)
    for reader in pyiceberg_pair(local):
        with pytest.raises(expected, match=r"^pyiceberg: ") as caught:
            reader.read(state, head)
        assert caught.value.__cause__ is error


@pytest.mark.parametrize(("error", "expected"), DUCKDB_CASES)
def test_both_duckdb_readers_classify_a_query_error_the_same_way(
    local: Local, monkeypatch: pytest.MonkeyPatch, error: duckdb.Error, expected: type[Exception]
) -> None:
    state = local.state(local.create("t", rows(0, 3)))
    head = local.snapshot_ids("ns.t")[-1]
    monkeypatch.setattr(readers, "open_local_session", lambda: RefusingDuck(error))
    stack_reader = DuckDBReader(lambda: RefusingDuck(error))  # type: ignore[arg-type, return-value]  # a stub connection
    for reader in (stack_reader, harness_readers.DuckDBReader()):
        with pytest.raises(expected, match=r"^duckdb: ") as caught:
            reader.read(state, head)
        assert caught.value.__cause__ is error


def test_the_reader_through_a_store_reads_what_the_reader_of_the_metadata_file_reads(local: Local) -> None:
    identifier = local.create("t", rows(0, 20))
    state = local.state(identifier)
    through_store = PyIcebergReader.for_io(StoreFileIO(LocalStore()))
    assert sorted_rows(through_store.read(state)) == sorted_rows(PyIcebergReader.for_config(local.config).read(state))
    assert len(through_store.read(state)) == 20


@needs_duckdb_iceberg
def test_the_local_duckdb_reader_keeps_its_connection_after_a_failed_read(local: Local) -> None:
    state = local.state(local.create("t", rows(0, 5)))
    opened: list[object] = []

    def connect() -> Any:
        session = open_local_session()
        opened.append(session)
        return session

    reader = DuckDBReader(connect, drop_after_error=False)
    try:
        with pytest.raises(ReadFailedError, match=r"^duckdb: "):
            reader.read(state, snapshot_id=12345)
        assert len(reader.read(state)) == 5
        assert len(opened) == 1, "a connection costs a second on a busy machine; the local reader keeps its own"
    finally:
        reader.close()


def test_a_reader_with_remote_io_starts_a_fresh_session_after_a_failed_read(local: Local) -> None:
    state = local.state(local.create("t", rows(0, 3)))
    sessions = [RefusingDuck(duckdb.IOException("HTTP 404")), RefusingDuck(duckdb.IOException("HTTP 404"))]
    remaining = iter(sessions)
    reader = DuckDBReader(lambda: next(remaining))  # type: ignore[arg-type, return-value]  # stub connections
    for _attempt in sessions:
        with pytest.raises(ReadFailedError):
            reader.read(state)
    assert [session.closed for session in sessions] == [True, True]
