"""Independent readers: PyIceberg scan and DuckDB ``iceberg_scan`` on the metadata file.

Both read the table from its metadata file location, not through the catalog, so a reader
sees exactly the state it was handed. A reader that cannot read a state raises
``ReaderUnsupportedError`` with the reader's own explanation; every other error is passed
on unchanged, because a missing file or a corrupt manifest is a result, not a limitation.
"""

from __future__ import annotations

from collections.abc import Callable

import duckdb
import pyarrow as pa
from pyiceberg.table import StaticTable

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import DuckConnection, open_session, sql_literal
from tidewater.core.errors import ReaderUnsupportedError
from tidewater.core.protocols import TableState

_UNSUPPORTED_MARKERS: tuple[str, ...] = (
    "equality delete",
    "not yet support",
    "not supported",
    "not implemented",
    "unsupported",
)


def unsupported_reason(error: BaseException) -> str | None:
    """The reader's explanation when ``error`` means "this reader cannot read that", else None."""
    text = str(error)
    lowered = text.lower()
    if isinstance(error, NotImplementedError | duckdb.NotImplementedException):
        return text or type(error).__name__
    if any(marker in lowered for marker in _UNSUPPORTED_MARKERS):
        return text
    return None


class PyIcebergReader:
    """Reads with ``StaticTable.from_metadata(...).scan(...).to_arrow()``."""

    name = "pyiceberg"

    def __init__(self, config: CatalogConfig) -> None:
        self._properties = {key: value for key, value in config.pyiceberg_properties().items() if key.startswith("s3.")}

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        try:
            table = StaticTable.from_metadata(state.metadata_location, self._properties)
            return table.scan(snapshot_id=snapshot_id).to_arrow()
        except (ValueError, NotImplementedError) as exc:
            reason = unsupported_reason(exc)
            if reason is None:
                raise
            raise ReaderUnsupportedError(f"pyiceberg: {reason}") from exc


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
            reason = unsupported_reason(exc)
            if reason is None:
                raise
            raise ReaderUnsupportedError(f"duckdb: {reason}") from exc
        return result
