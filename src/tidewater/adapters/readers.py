"""Independent readers: PyIceberg scan and DuckDB ``iceberg_scan`` on the metadata file.

Both read the table from its metadata file location, not through the catalog, so a reader
sees exactly the state it was handed. A reader that cannot read a state raises
``ReaderUnsupportedError`` with the reader's own explanation. Every other failure of the
read is raised as ``ReadFailedError`` with the library's error as its cause: a missing file
or a corrupt manifest is a result, not a limitation (``core.protocols.Reader``).
"""

from __future__ import annotations

from collections.abc import Callable

import duckdb
import pyarrow as pa
from pyiceberg.table import StaticTable

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import DuckConnection, open_session, sql_literal
from tidewater.core.errors import ReaderUnsupportedError, ReadFailedError
from tidewater.core.protocols import TableState

_UNSUPPORTED_TYPES = (NotImplementedError, duckdb.NotImplementedException, duckdb.NotSupportedError)
_UNSUPPORTED_MARKERS: tuple[str, ...] = ("equality delete", "does not yet support")
"""The wording PyIceberg 0.12.0 uses in a ``ValueError`` for a table feature it cannot read.
A bare "unsupported" or "not supported" is not here on purpose: storage and server errors
use those words too, and a real failure would be reported as a tolerated limit."""
_READ_ERRORS = (ValueError, NotImplementedError, OSError, KeyError, EOFError, pa.ArrowException)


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


class PyIcebergReader:
    """Reads with ``StaticTable.from_metadata(...).scan(...).to_arrow()``."""

    name = "pyiceberg"

    def __init__(self, config: CatalogConfig) -> None:
        self._properties = {key: value for key, value in config.pyiceberg_properties().items() if key.startswith("s3.")}

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        try:
            table = StaticTable.from_metadata(state.metadata_location, self._properties)
            return table.scan(snapshot_id=snapshot_id).to_arrow()
        except _READ_ERRORS as exc:
            raise classified(self.name, exc) from exc


class DuckDBReader:
    """Reads with DuckDB ``iceberg_scan`` on the metadata file, with time travel by snapshot id."""

    name = "duckdb"

    def __init__(self, connect: Callable[[], DuckConnection]) -> None:
        self._connect = connect
        self._connection: DuckConnection | None = None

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
            self.close()
            raise classified(self.name, exc) from exc
        return result
