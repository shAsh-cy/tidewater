"""Writers under test: DuckDB through the REST catalog, and PyIceberg.

Both report the snapshot each commit produced. When a writer raises during a commit the
adapter looks at the table once more: if a new snapshot is there, the write is reported as
committed with a reason starting ``ambiguous:``, because the harness has to know which
rows are in the table. See docs/adr/0044.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence

import duckdb
import pyarrow as pa
from pyiceberg.catalog import Catalog, load_catalog
from pyiceberg.exceptions import CommitFailedException, RESTError
from pyiceberg.table import Table

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import DuckConnection, open_session, qualified_table, quote_identifier
from tidewater.core.protocols import DeleteMode, WriteResult

KEY_COLUMN = "k"
_ROWS_VIEW = "tidewater_rows"
_DUCKDB_MODES: Mapping[int, DeleteMode] = {2: DeleteMode.POSITION, 3: DeleteMode.DELETION_VECTOR}


def _keys_table(keys: Sequence[int]) -> pa.Table:
    return pa.table({KEY_COLUMN: pa.array(keys, type=pa.int64())})


def merge_statement(target: str, columns: Sequence[str]) -> str:
    """``MERGE INTO`` on the key column: update every other column, insert unmatched rows."""
    quoted = [quote_identifier(name) for name in columns]
    key = quote_identifier(KEY_COLUMN)
    if key not in quoted:
        raise ValueError(f"rows must carry the key column {KEY_COLUMN!r}")
    assignments = ", ".join(f"{name} = s.{name}" for name in quoted if name != key)
    update = f"WHEN MATCHED THEN UPDATE SET {assignments} " if assignments else ""
    values = ", ".join(f"s.{name}" for name in quoted)
    return (
        f"MERGE INTO {target} AS t USING {_ROWS_VIEW} AS s ON t.{key} = s.{key} "  # noqa: S608 (identifiers are validated and quoted)
        f"{update}WHEN NOT MATCHED THEN INSERT ({', '.join(quoted)}) VALUES ({values})"
    )


class DuckDBWriter:
    """Writes through DuckDB's Iceberg extension: INSERT, DELETE and MERGE INTO.

    One connection is reused across calls and replaced after any DuckDB error, because a
    connection that saw a failed commit was observed to damage later commits (ADR 0044).
    DuckDB writes positional delete files on format version 2 and deletion vectors on
    version 3; a request for any other delete mode returns an uncommitted result.
    """

    name = "duckdb"

    def __init__(
        self,
        connect: Callable[[], DuckConnection],
        format_version: Callable[[str], int],
    ) -> None:
        self._connect = connect
        self._format_version = format_version
        self._connection: DuckConnection | None = None

    @staticmethod
    def for_config(config: CatalogConfig) -> DuckDBWriter:
        """A writer for a REST catalog. The catalog is also asked for table format versions."""
        catalog = load_catalog(config.catalog_name, **config.pyiceberg_properties())
        return DuckDBWriter(
            lambda: open_session(config, attach=True),
            lambda table: catalog.load_table(table).metadata.format_version,
        )

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _session(self) -> DuckConnection:
        if self._connection is None:
            self._connection = self._connect()
        return self._connection

    def _snapshots(self, table: str) -> dict[int, int]:
        """Snapshot id to sequence number, as the catalog reports them now."""
        query = f"SELECT snapshot_id, sequence_number FROM iceberg_snapshots({qualified_table(table)})"  # noqa: S608 (identifiers are validated and quoted)
        return {int(snapshot_id): int(sequence) for snapshot_id, sequence in self._session().execute(query).fetchall()}

    def _run(self, table: str, statement: str, view: pa.Table) -> WriteResult:
        before = self._snapshots(table)
        session = self._session()
        session.register(_ROWS_VIEW, view)
        error = ""
        try:
            session.execute(statement)
        except duckdb.Error as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.close()
        else:
            session.unregister(_ROWS_VIEW)
        after = self._snapshots(table)
        new = {snapshot_id: sequence for snapshot_id, sequence in after.items() if snapshot_id not in before}
        if not new:
            return WriteResult(committed=False, reason=error or "no new snapshot: the statement changed no rows")
        latest = max(new, key=lambda snapshot_id: new[snapshot_id])
        notes = [f"ambiguous: writer raised but the table has a new snapshot: {error}"] if error else []
        if len(new) > 1:
            notes.append(f"{len(new)} new snapshots appeared during the write; reporting the latest")
        return WriteResult(committed=True, snapshot_id=latest, reason="; ".join(notes))

    def _unsupported(self, table: str, mode: DeleteMode) -> WriteResult | None:
        version = self._format_version(table)
        produced = _DUCKDB_MODES.get(version)
        if produced is mode:
            return None
        made = produced.value if produced else "no row-level deletes"
        reason = f"duckdb writes {made} on format version {version}; it cannot produce {mode.value}"
        return WriteResult(committed=False, reason=reason)

    def append(self, table: str, rows: pa.Table) -> WriteResult:
        statement = f"INSERT INTO {qualified_table(table)} SELECT * FROM {_ROWS_VIEW}"  # noqa: S608 (identifiers are validated and quoted)
        return self._run(table, statement, rows)

    def delete(self, table: str, keys: Sequence[int], mode: DeleteMode) -> WriteResult:
        key = quote_identifier(KEY_COLUMN)
        statement = f"DELETE FROM {qualified_table(table)} WHERE {key} IN (SELECT {key} FROM {_ROWS_VIEW})"  # noqa: S608 (identifiers are validated and quoted)
        return self._unsupported(table, mode) or self._run(table, statement, _keys_table(keys))

    def upsert(self, table: str, rows: pa.Table, mode: DeleteMode) -> WriteResult:
        statement = merge_statement(qualified_table(table), rows.schema.names)
        return self._unsupported(table, mode) or self._run(table, statement, rows)


def key_filter(keys: Iterable[int]) -> str:
    """A PyIceberg row filter that matches exactly the given keys."""
    listed = ", ".join(str(int(key)) for key in sorted(set(keys)))
    if not listed:
        raise ValueError("a key filter needs at least one key")
    return f"{KEY_COLUMN} in ({listed})"


def _snapshot_id(table: Table) -> int | None:
    snapshot = table.current_snapshot()
    return snapshot.snapshot_id if snapshot is not None else None


class PyIcebergWriter:
    """Writes through PyIceberg: appends, and deletes by rewriting data files.

    PyIceberg 0.12.0 deletes copy-on-write: it rewrites the affected data files and writes
    no delete files. ``delete`` and ``upsert`` therefore ignore the requested delete mode and
    say so in the result's ``reason``. ``upsert`` is a delete of the keys followed by an
    append in one transaction, which produces two snapshots; the last one is reported.
    """

    name = "pyiceberg"

    def __init__(self, catalog: Catalog) -> None:
        self._catalog = catalog

    @staticmethod
    def for_config(config: CatalogConfig) -> PyIcebergWriter:
        return PyIcebergWriter(load_catalog(config.catalog_name, **config.pyiceberg_properties()))

    def _commit(self, identifier: str, change: Callable[[Table], None], note: str = "") -> WriteResult:
        table = self._catalog.load_table(identifier)
        before = _snapshot_id(table)
        try:
            change(table)
        except CommitFailedException as exc:
            return WriteResult(committed=False, reason=f"CommitFailedException: {exc}")
        except (RESTError, OSError) as exc:
            current = _snapshot_id(self._catalog.load_table(identifier))
            error = f"{type(exc).__name__}: {exc}"
            if current == before:
                return WriteResult(committed=False, reason=error)
            reason = f"ambiguous: writer raised but the table has a new snapshot: {error}"
            return WriteResult(committed=True, snapshot_id=current, reason=reason)
        current = _snapshot_id(table)
        if current == before:
            return WriteResult(committed=False, reason="no new snapshot: the change touched no rows")
        return WriteResult(committed=True, snapshot_id=current, reason=note)

    def append(self, table: str, rows: pa.Table) -> WriteResult:
        return self._commit(table, lambda loaded: loaded.append(rows))

    def delete(self, table: str, keys: Sequence[int], mode: DeleteMode) -> WriteResult:
        if not keys:
            return WriteResult(committed=False, reason="no keys to delete")
        note = f"copy-on-write delete; requested mode {mode.value} is not produced by pyiceberg"
        return self._commit(table, lambda loaded: loaded.delete(key_filter(keys)), note)

    def upsert(self, table: str, rows: pa.Table, mode: DeleteMode) -> WriteResult:
        keys: list[int] = rows.column(KEY_COLUMN).to_pylist()

        def change(loaded: Table) -> None:
            with loaded.transaction() as transaction:
                if keys:
                    transaction.delete(key_filter(keys))
                transaction.append(rows)

        note = f"copy-on-write delete then append; requested mode {mode.value} is not produced by pyiceberg"
        return self._commit(table, change, note)
