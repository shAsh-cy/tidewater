"""Independent readers: PyIceberg scan and DuckDB ``iceberg_scan`` on the metadata file.

Both read the table from its metadata file location, not through the catalog, so a reader
sees exactly the state it was handed. A reader that cannot read a state raises
``ReaderUnsupportedError`` with the reader's own explanation. Every other failure of the
read is raised as ``ReadFailedError`` with the library's error as its cause: a missing file
or a corrupt manifest is a result, not a limitation (``core.protocols.Reader``).

There is one of each reader and one rule (``classified``) for telling the two errors apart.
How a reader gets at the files is a constructor argument, so the model tier (a store behind
a ``FileIO``, a plain DuckDB connection) and the engine tier (S3 properties, a DuckDB session
with the S3 secret) use the same classes.
"""

from __future__ import annotations

from collections.abc import Callable

import duckdb
import pyarrow as pa
from pyiceberg.catalog.noop import NoopCatalog
from pyiceberg.io import FileIO
from pyiceberg.table import StaticTable

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import DuckConnection, open_local_session, open_session, sql_literal
from tidewater.core.errors import ReaderUnsupportedError, ReadFailedError, StoreError
from tidewater.core.protocols import TableState

_UNSUPPORTED_TYPES = (NotImplementedError, duckdb.NotImplementedException, duckdb.NotSupportedError)
_UNSUPPORTED_MARKERS: tuple[str, ...] = ("equality delete", "does not yet support")
"""The wording PyIceberg 0.12.0 uses in a ``ValueError`` for a table feature it cannot read.
A bare "unsupported" or "not supported" is not here on purpose: storage and server errors
use those words too, and a real failure would be reported as a tolerated limit."""
_READ_ERRORS = (ValueError, NotImplementedError, OSError, KeyError, EOFError, pa.ArrowException, StoreError)

TableOpener = Callable[[TableState], StaticTable]
"""How the PyIceberg reader gets a table whose scan reads the files of one state."""


def unsupported_reason(error: BaseException) -> str | None:
    """The reader's explanation when ``error`` means "this reader cannot read that", else None.

    That is the case for the error types the libraries reserve for missing features, and
    for the two phrases in ``_UNSUPPORTED_MARKERS``. Everything else is a failed read.
    """
    text = str(error)
    if isinstance(error, _UNSUPPORTED_TYPES):
        return text or type(error).__name__
    lowered = text.lower()
    if any(marker in lowered for marker in _UNSUPPORTED_MARKERS):
        return text
    return None


def classified(reader: str, error: Exception) -> ReaderUnsupportedError | ReadFailedError:
    """The one of the two ``Reader`` errors that ``error`` stands for."""
    reason = unsupported_reason(error)
    if reason is not None:
        return ReaderUnsupportedError(f"{reader}: {reason}")
    return ReadFailedError(f"{reader}: {type(error).__name__}: {error}")


def metadata_file_opener(properties: dict[str, str]) -> TableOpener:
    """Tables read from the metadata file with PyIceberg's own I/O and these properties."""
    return lambda state: StaticTable.from_metadata(state.metadata_location, properties)


def file_io_opener(io: FileIO) -> TableOpener:
    """Tables built on the metadata the state carries, with every file read through ``io``."""
    catalog = NoopCatalog("reader")

    def open_table(state: TableState) -> StaticTable:
        return StaticTable(
            identifier=tuple(state.identifier.split(".")),
            metadata=state.metadata,
            metadata_location=state.metadata_location,
            io=io,
            catalog=catalog,
        )

    return open_table


class PyIcebergReader:
    """Reads with ``StaticTable.scan(...).to_arrow()`` on the table ``open_table`` returns."""

    name = "pyiceberg"

    def __init__(self, open_table: TableOpener) -> None:
        self._open_table = open_table

    @staticmethod
    def for_config(config: CatalogConfig) -> PyIcebergReader:
        """A reader of the metadata file, with the S3 settings of ``config``."""
        properties = {key: value for key, value in config.pyiceberg_properties().items() if key.startswith("s3.")}
        return PyIcebergReader(metadata_file_opener(properties))

    @staticmethod
    def for_io(io: FileIO) -> PyIcebergReader:
        """A reader whose every file read goes through ``io``."""
        return PyIcebergReader(file_io_opener(io))

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        try:
            return self._open_table(state).scan(snapshot_id=snapshot_id).to_arrow()
        except _READ_ERRORS as exc:
            raise classified(self.name, exc) from exc


class DuckDBReader:
    """Reads with DuckDB ``iceberg_scan`` on the metadata file, with time travel by snapshot id.

    One connection is opened at the first read and reused. With ``drop_after_error`` it is
    closed after a failed read, so the next read starts on a fresh session; a connection
    costs a second on a busy machine, so the reader of local files keeps its own.
    """

    name = "duckdb"

    def __init__(self, connect: Callable[[], DuckConnection], *, drop_after_error: bool = True) -> None:
        self._connect = connect
        self._drop_after_error = drop_after_error
        self._connection: DuckConnection | None = None

    @staticmethod
    def local() -> DuckDBReader:
        """A reader of local files: no S3 secret, and one connection for its whole life."""
        return DuckDBReader(open_local_session, drop_after_error=False)

    @staticmethod
    def for_config(config: CatalogConfig) -> DuckDBReader:
        return DuckDBReader(lambda: open_session(config, attach=False))

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        if self._connection is None:
            self._connection = self._connect()
        arguments = sql_literal(state.metadata_location)
        if snapshot_id is not None:
            arguments += f", snapshot_from_id = {int(snapshot_id)}"
        try:
            result: pa.Table = self._connection.sql(f"SELECT * FROM iceberg_scan({arguments})").to_arrow_table()  # noqa: S608 (the location is a quoted literal, the id an integer)
        except duckdb.Error as exc:
            if self._drop_after_error:
                self.close()
            raise classified(self.name, exc) from exc
        return result
