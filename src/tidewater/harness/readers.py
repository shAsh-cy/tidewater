"""Independent readers, and the panel that reads one snapshot through all of them.

Three readers: PyIceberg's scan, DuckDB's ``iceberg_scan`` on the metadata file, and a small
reference reader written here on pyarrow and the raw manifest entries. The reference reader
exists because PyIceberg cannot read equality deletes, and it deliberately shares no code
with ``tidewater.iceberg.scan`` or ``tidewater.iceberg.delete_index`` (docs/adr/0031).
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.catalog.noop import NoopCatalog
from pyiceberg.table import StaticTable

from tidewater.core.errors import (
    EnvironmentProblemError,
    ReaderUnsupportedError,
    StoreError,
    TidewaterError,
    UsageError,
)
from tidewater.core.protocols import ObjectStore, Reader, TableState
from tidewater.harness.canonical import COLUMNS, canonicalize, empty_table
from tidewater.harness.manifests import (
    CONTENT_EQUALITY_DELETES,
    CONTENT_POSITION_DELETES,
    Entry,
    ManifestStore,
    SnapshotFiles,
)
from tidewater.store.fileio import StoreFileIO

FILE_COLUMN = "_file"
POS_COLUMN = "_pos"
MIN_READERS = 2
_MAX_CACHED_FILES = 4096
_EQUALITY_DELETES_MARKER = "equality deletes"


class ReadFailedError(TidewaterError):
    """A reader could not read a table state it claims to support (for example a missing file)."""


@dataclass(frozen=True, slots=True)
class FileScan:
    """One data file as the reference reader sees it in one snapshot."""

    entry: Entry
    rows: pa.Table
    deleted_rows: int
    delete_files: int


class ReferenceScan:
    """Applies the delete rules of the Iceberg spec (Scan Planning) with Arrow compute.

    Position deletes apply to a data file in the same partition whose data sequence number is
    less than or equal to the delete file's. Equality deletes apply when it is strictly less
    and the partition is equal or the delete file is unpartitioned. Deletion vectors are out
    of scope (docs/adr/0005).
    """

    def __init__(self, store: ObjectStore) -> None:
        self._store = store
        self._files: dict[str, tuple[int, pa.Table]] = {}

    def scan(self, files: SnapshotFiles) -> list[FileScan]:
        deletes = files.delete_files
        return [self._scan_file(entry, deletes) for entry in files.data_files]

    def live_rows(self, files: SnapshotFiles) -> pa.Table:
        """Live rows of the snapshot with ``_file`` and ``_pos`` appended. Not sorted."""
        schema = _located_schema()
        parts = [scanned.rows for scanned in self.scan(files) if scanned.rows.num_rows]
        if not parts:
            return schema.empty_table()
        # Files of different writers differ in nullability and column order; the rows do not.
        return pa.concat_tables([part.select(schema.names).cast(schema) for part in parts])

    def _scan_file(self, entry: Entry, deletes: Sequence[Entry]) -> FileScan:
        table = self._parquet(entry.path)
        sequence = entry.sequence_number or 0
        remove = pa.repeat(pa.scalar(False), table.num_rows)  # noqa: FBT003 - Arrow scalar value
        applied = 0
        for delete in deletes:
            mask = self._delete_mask(entry, sequence, delete, table)
            if mask is not None:
                applied += 1
                remove = pc.or_(remove, mask)
        located = table.append_column(
            FILE_COLUMN, pa.repeat(pa.scalar(entry.path, pa.string()), table.num_rows)
        ).append_column(POS_COLUMN, pa.arange(0, table.num_rows))
        rows = located.filter(pc.invert(remove))
        return FileScan(entry=entry, rows=rows, deleted_rows=table.num_rows - rows.num_rows, delete_files=applied)

    def _delete_mask(self, entry: Entry, sequence: int, delete: Entry, table: pa.Table) -> pa.Array | None:
        delete_sequence = delete.sequence_number or 0
        same_partition = delete.partition_key == entry.partition_key
        if delete.content == CONTENT_POSITION_DELETES:
            if not same_partition or sequence > delete_sequence:
                return None
            rows = self._parquet(delete.path)
            positions = rows.column("pos").filter(pc.equal(rows.column("file_path"), pa.scalar(entry.path)))
            if len(positions) == 0:
                return None
            return pc.is_in(pa.arange(0, table.num_rows), value_set=positions.combine_chunks())
        if delete.content == CONTENT_EQUALITY_DELETES:
            if sequence >= delete_sequence or not (same_partition or not delete.partition):
                return None
            return _equality_matches(table, self._parquet(delete.path))
        raise ReaderUnsupportedError(f"delete file content {delete.content} is not supported: {delete.path}")

    def _parquet(self, path: str) -> pa.Table:
        """The whole file as a table. Reused while the stored object keeps its size."""
        size = self._store.head(path).size_bytes
        cached = self._files.get(path)
        if cached is not None and cached[0] == size:
            return cached[1]
        table = pq.read_table(io.BytesIO(self._store.get(path)))
        if len(self._files) >= _MAX_CACHED_FILES:
            self._files.clear()
        self._files[path] = (size, table)
        return table


def _located_schema() -> pa.Schema:
    return empty_table().schema.append(pa.field(FILE_COLUMN, pa.string())).append(pa.field(POS_COLUMN, pa.int64()))


def _equality_matches(table: pa.Table, delete_rows: pa.Table) -> pa.Array:
    """True for each row of ``table`` equal to some delete row on every delete column."""
    names = delete_rows.column_names
    if len(names) == 1:
        column = table.column(names[0])
        return pc.is_in(column, value_set=delete_rows.column(names[0]).combine_chunks().cast(column.type))
    numbered = table.select(names).append_column(POS_COLUMN, pa.arange(0, table.num_rows))
    matched = numbered.join(delete_rows, keys=names, join_type="left semi").column(POS_COLUMN)
    return pc.is_in(pa.arange(0, table.num_rows), value_set=matched.combine_chunks())


def _snapshot(state: TableState, snapshot_id: int | None) -> Any:
    snapshot = (
        state.metadata.snapshot_by_id(snapshot_id)
        if snapshot_id is not None
        else state.metadata.snapshot_by_name("main")
    )
    if snapshot is None and snapshot_id is not None:
        raise UsageError(f"snapshot {snapshot_id} is not in the table metadata")
    return snapshot


class ReferenceReader:
    """The harness's own reader. Supports position and equality deletes on format v2."""

    name = "reference"

    def __init__(self, store: ObjectStore, manifests: ManifestStore | None = None) -> None:
        self._manifests = manifests if manifests is not None else ManifestStore(store)
        self._scan = ReferenceScan(store)

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        snapshot = _snapshot(state, snapshot_id)
        if snapshot is None:
            return empty_table()
        try:
            located = self._scan.live_rows(self._manifests.snapshot(snapshot))
        except (StoreError, pa.ArrowException, KeyError, OSError, EOFError, ValueError) as err:
            raise ReadFailedError(f"reference reader: {type(err).__name__}: {err}") from err
        return located.select(list(COLUMNS))


class PyIcebergReader:
    """PyIceberg's own scan, with file I/O through the given store."""

    name = "pyiceberg"

    def __init__(self, store: ObjectStore) -> None:
        self._io = StoreFileIO(store)
        self._catalog = NoopCatalog("harness-reader")

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        snapshot = _snapshot(state, snapshot_id)
        if snapshot is None:
            return empty_table()
        table = StaticTable(
            identifier=tuple(state.identifier.split(".")),
            metadata=state.metadata,
            metadata_location=state.metadata_location,
            io=self._io,
            catalog=self._catalog,
        )
        try:
            return table.scan(snapshot_id=snapshot.snapshot_id).to_arrow()
        except ValueError as err:
            if _EQUALITY_DELETES_MARKER in str(err):
                raise ReaderUnsupportedError(f"pyiceberg: {err}") from err
            raise ReadFailedError(f"pyiceberg: ValueError: {err}") from err
        except (StoreError, pa.ArrowException, OSError, KeyError, EOFError) as err:
            raise ReadFailedError(f"pyiceberg: {type(err).__name__}: {err}") from err


class DuckDBReader:
    """DuckDB's iceberg extension reading the metadata file directly. One connection is reused."""

    name = "duckdb"

    def __init__(self) -> None:
        self._connection: Any = None

    def _connect(self) -> Any:
        if self._connection is None:
            connection = duckdb.connect()
            try:
                connection.execute("LOAD iceberg")
            except duckdb.Error as err:
                connection.close()
                raise EnvironmentProblemError(
                    f"the DuckDB iceberg extension is not installed (run INSTALL iceberg once): {err}"
                ) from err
            self._connection = connection
        return self._connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        snapshot = _snapshot(state, snapshot_id)
        if snapshot is None:
            return empty_table()
        columns = ", ".join(COLUMNS)
        # The snapshot id is an int taken from table metadata; table function arguments cannot be bound.
        query = f"SELECT {columns} FROM iceberg_scan($1, snapshot_from_id = {int(snapshot.snapshot_id)})"  # noqa: S608
        try:
            return self._connect().sql(query, params=[state.metadata_location]).to_arrow_table()
        except duckdb.Error as err:
            raise ReadFailedError(f"duckdb: {type(err).__name__}: {err}") from err


@dataclass(frozen=True, slots=True)
class PanelRead:
    """One snapshot read through every reader. Tables are canonical."""

    snapshot_id: int
    tables: Mapping[str, pa.Table]
    unsupported: Mapping[str, str] = field(default_factory=dict)
    failed: Mapping[str, str] = field(default_factory=dict)


class ReaderPanel:
    """Reads a snapshot through every configured reader and keeps the results apart.

    Readers named in ``sampled`` take part only in thorough reads (docs/adr/0034); at least
    two readers take part in every read.
    """

    def __init__(self, readers: Sequence[Reader], sampled: frozenset[str] = frozenset()) -> None:
        always = [reader for reader in readers if reader.name not in sampled]
        if len(always) < MIN_READERS:
            raise UsageError(f"a check needs at least {MIN_READERS} independent readers on every state")
        self._readers = tuple(readers)
        self._sampled = sampled

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(reader.name for reader in self._readers)

    def read(self, state: TableState, snapshot_id: int, *, thorough: bool = True) -> PanelRead:
        """Read with every reader, or without the sampled ones when ``thorough`` is off."""
        tables: dict[str, pa.Table] = {}
        unsupported: dict[str, str] = {}
        failed: dict[str, str] = {}
        chosen = [reader for reader in self._readers if thorough or reader.name not in self._sampled]
        for reader in chosen:
            try:
                tables[reader.name] = canonicalize(reader.read(state, snapshot_id))
            except ReaderUnsupportedError as err:
                unsupported[reader.name] = str(err)
            except ReadFailedError as err:
                failed[reader.name] = str(err)
        if len(tables) + len(failed) < MIN_READERS:
            raise EnvironmentProblemError(
                f"snapshot {snapshot_id} was readable by fewer than {MIN_READERS} readers; "
                f"unsupported: {sorted(unsupported)}"
            )
        return PanelRead(snapshot_id=snapshot_id, tables=tables, unsupported=unsupported, failed=failed)


def default_readers(store: ObjectStore, manifests: ManifestStore | None = None) -> list[Reader]:
    """The three model-tier readers, on a clean store handle."""
    return [PyIcebergReader(store), DuckDBReader(), ReferenceReader(store, manifests)]
