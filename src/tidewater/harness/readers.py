"""Independent readers, and the panel that reads one snapshot through all of them.

Three readers: PyIceberg's scan, DuckDB's ``iceberg_scan`` on the metadata file, and a small
reference reader written here on pyarrow and the raw manifest entries. The reference reader
exists because PyIceberg cannot read equality deletes, and it deliberately shares no code
with ``tidewater.iceberg.scan`` or ``tidewater.iceberg.delete_index`` (docs/adr/0031).
"""

from __future__ import annotations

import io
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pyiceberg.io.pyarrow as pyiceberg_arrow
from pyiceberg.io import InputFile, InputStream
from pyiceberg.schema import Schema
from pyiceberg.table import TableProperties
from pyiceberg.table.name_mapping import NameMapping
from pyiceberg.typedef import TableVersion

from tidewater.adapters import readers as adapter_readers
from tidewater.adapters.duck import DuckConnection, open_local_session, sql_literal
from tidewater.adapters.spark import SparkProcess, SparkReader, mounted_file_io
from tidewater.core.errors import (
    EnvironmentProblemError,
    ReaderUnsupportedError,
    ReadFailedError,
    StoreError,
    UsageError,
)
from tidewater.core.protocols import ObjectStore, Reader, TableState
from tidewater.core.types import MAIN_BRANCH
from tidewater.harness.canonical import COLUMNS, canonicalize, empty_table
from tidewater.harness.manifests import (
    CONTENT_EQUALITY_DELETES,
    CONTENT_POSITION_DELETES,
    Entry,
    ManifestStore,
    SnapshotFiles,
)
from tidewater.harness.placement import VIRTUAL_ROOT, Placement
from tidewater.iceberg import compat
from tidewater.store.fileio import StoreFileIO, StoreInputFile
from tidewater.store.local import local_fs_path

FILE_COLUMN = "_file"
POS_COLUMN = "_pos"
MIN_READERS = 2
_MAX_CACHED_FILES = 4096


@dataclass(frozen=True, slots=True)
class FileScan:
    """One data file as the reference reader sees it in one snapshot."""

    entry: Entry
    rows: pa.Table
    deleted_rows: int
    delete_files: int


@dataclass(slots=True)
class _Deletes:
    """The delete files of one snapshot, arranged once per scan by what they can apply to."""

    positions: dict[Any, list[Entry]] = field(default_factory=dict)
    """Per partition: the position delete files written for it."""
    split: dict[str, dict[str, pa.Array]] = field(default_factory=dict)
    """Per position delete file that was needed: the positions it names, by data file path."""
    equality: dict[Any, list[Entry]] = field(default_factory=dict)
    """Per partition: the equality delete files written for it."""
    everywhere: list[Entry] = field(default_factory=list)
    """Equality delete files without a partition; they apply in every partition."""


class ReferenceScan:
    """Applies the delete rules of the Iceberg spec (Scan Planning) with Arrow compute.

    Position deletes apply to a data file in the same partition whose data sequence number is
    less than or equal to the delete file's. Equality deletes apply when it is strictly less
    and the partition is equal or the delete file is unpartitioned. Deletion vectors are out
    of scope (docs/adr/0005).

    A scan files the delete files under their partitions once, and splits a position delete
    file by the data files it names the first time a data file needs it. A stored object is
    asked for its size once per scan, to see whether the copy kept here is still the object.
    """

    def __init__(self, store: ObjectStore) -> None:
        self._store = store
        self._files: dict[str, tuple[int, pa.Table]] = {}
        self._sized: set[str] = set()

    def scan(self, files: SnapshotFiles) -> list[FileScan]:
        self._sized = set()
        data_files = files.data_files
        deletes = self._arranged(files.delete_files) if data_files else _Deletes()
        return [self._scan_file(entry, deletes) for entry in data_files]

    def live_rows(self, files: SnapshotFiles) -> pa.Table:
        """Live rows of the snapshot with ``_file`` and ``_pos`` appended. Not sorted."""
        schema = _located_schema()
        parts = [scanned.rows for scanned in self.scan(files) if scanned.rows.num_rows]
        if not parts:
            return schema.empty_table()
        # Files of different writers differ in nullability and column order; the rows do not.
        return pa.concat_tables([part.select(schema.names).cast(schema) for part in parts])

    def _arranged(self, delete_files: Sequence[Entry]) -> _Deletes:
        arranged = _Deletes()
        for delete in delete_files:
            if delete.content == CONTENT_POSITION_DELETES:
                arranged.positions.setdefault(delete.partition_key, []).append(delete)
            elif delete.content != CONTENT_EQUALITY_DELETES:
                raise ReaderUnsupportedError(f"delete file content {delete.content} is not supported: {delete.path}")
            elif delete.partition:
                arranged.equality.setdefault(delete.partition_key, []).append(delete)
            else:
                arranged.everywhere.append(delete)
        return arranged

    def _positions(self, delete: Entry, deletes: _Deletes) -> dict[str, pa.Array]:
        """The positions a position delete file names, by data file path; split once per scan."""
        known = deletes.split.get(delete.path)
        if known is None:
            grouped = self._parquet(delete.path).group_by("file_path").aggregate([("pos", "list")])
            lists = grouped.column("pos_list").combine_chunks()
            targets = grouped.column("file_path").to_pylist()
            known = {target: lists[index].values for index, target in enumerate(targets)}
            deletes.split[delete.path] = known
        return known

    def _scan_file(self, entry: Entry, deletes: _Deletes) -> FileScan:
        table = self._parquet(entry.path)
        sequence = entry.sequence_number or 0
        remove = pa.repeat(pa.scalar(False), table.num_rows)  # noqa: FBT003 - Arrow scalar value
        applied = 0
        numbers = pa.arange(0, table.num_rows)
        for delete in deletes.positions.get(entry.partition_key, ()):
            if sequence > (delete.sequence_number or 0):
                continue
            positions = self._positions(delete, deletes).get(entry.path)
            if positions is not None:
                applied += 1
                remove = pc.or_(remove, pc.is_in(numbers, value_set=positions))
        for delete in (*deletes.equality.get(entry.partition_key, ()), *deletes.everywhere):
            if sequence < (delete.sequence_number or 0):
                applied += 1
                remove = pc.or_(remove, _equality_matches(table, self._parquet(delete.path)))
        located = table.append_column(
            FILE_COLUMN, pa.repeat(pa.scalar(entry.path, pa.string()), table.num_rows)
        ).append_column(POS_COLUMN, numbers)
        rows = located.filter(pc.invert(remove))
        return FileScan(entry=entry, rows=rows, deleted_rows=table.num_rows - rows.num_rows, delete_files=applied)

    def _parquet(self, path: str) -> pa.Table:
        """The whole file as a table. Reused while the stored object keeps its size, which is
        looked at once per scan."""
        cached = self._files.get(path)
        if cached is not None and path in self._sized:
            return cached[1]
        size = self._store.head(path).size_bytes
        self._sized.add(path)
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
        else state.metadata.snapshot_by_name(MAIN_BRANCH)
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


class _WholeInputFile(StoreInputFile):
    """Hands PyIceberg the whole object as an Arrow buffer. The files of the harness are small,
    and Arrow calls back into Python for every range it reads from a Python file."""

    def open(self, seekable: bool = True) -> InputStream:
        whole: InputStream = pa.BufferReader(super().open(seekable).read())
        return whole


class _WholeFileIO(StoreFileIO):
    def new_input(self, location: str) -> InputFile:
        return _WholeInputFile(location, self.store)


_PYICEBERGS_OWN = pyiceberg_arrow.pyarrow_to_schema


class _FileSchemas:
    """PyIceberg's ``pyarrow_to_schema``, called once for each layout of a data file.

    PyIceberg converts the Arrow schema of every file it scans. A table of the harness has
    hundreds of files in a handful of layouts, and the conversion depends on nothing else.
    What the files hold is still read from the store on every scan.
    """

    def __init__(self, convert: Callable[[pa.Schema, NameMapping | None, bool, TableVersion], Schema]) -> None:
        self._convert = convert
        self._known: dict[tuple[bytes, bool, TableVersion], Schema] = {}
        self._lock = threading.Lock()

    def __call__(
        self,
        schema: pa.Schema,
        name_mapping: NameMapping | None = None,
        downcast_ns_timestamp_to_us: bool = False,
        format_version: TableVersion = TableProperties.DEFAULT_FORMAT_VERSION,
    ) -> Schema:
        if name_mapping is not None:
            return self._convert(schema, name_mapping, downcast_ns_timestamp_to_us, format_version)
        # Arrow schemas compare equal without their metadata, which is where the field ids are.
        key = (schema.serialize().to_pybytes(), downcast_ns_timestamp_to_us, format_version)
        with self._lock:
            known = self._known.get(key)
            if known is None:
                known = self._known[key] = self._convert(schema, None, downcast_ns_timestamp_to_us, format_version)
            return known

    @contextmanager
    def in_use(self) -> Iterator[None]:
        """PyIceberg looks the function up by name in its module and takes no other.

        Its own function is what every read puts back, so reads that overlap never leave this one
        in its place. One that is still under way then converts without the memory.
        """
        pyiceberg_arrow.pyarrow_to_schema = self
        try:
            yield
        finally:
            pyiceberg_arrow.pyarrow_to_schema = _PYICEBERGS_OWN


_FILE_SCHEMAS = _FileSchemas(_PYICEBERGS_OWN)


class PyIcebergReader:
    """PyIceberg's own scan, with file I/O through the given store."""

    name = "pyiceberg"

    def __init__(self, store: ObjectStore) -> None:
        self._reader = adapter_readers.PyIcebergReader.for_io(_WholeFileIO(store))

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        snapshot = _snapshot(state, snapshot_id)
        if snapshot is None:
            return empty_table()
        compat.forget_cached_manifests()
        with _FILE_SCHEMAS.in_use():
            return self._reader.read(state, snapshot.snapshot_id)


class DuckDBReader:
    """DuckDB's iceberg extension reading the metadata file directly.

    ``read`` is the adapter's reader of local files. ``read_moved`` has a connection of its
    own, opened at its first use and reused; a model-tier world calls only ``read_moved``,
    so one connection is opened.

    A connection keeps every manifest it has parsed, by path, until it is closed: no limit of
    DuckDB drops one. Whoever reads many tables takes a reader for each (docs/adr/0140).
    """

    name = "duckdb"

    def __init__(self) -> None:
        self._reader = adapter_readers.DuckDBReader.local()
        self._connection: DuckConnection | None = None

    def close(self) -> None:
        self._reader.close()
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        snapshot = _snapshot(state, snapshot_id)
        if snapshot is None:
            return empty_table()
        return self._reader.read(state, snapshot.snapshot_id)

    def read_moved(self, state: TableState, snapshot_id: int | None, table_root: str) -> pa.Table:
        """As ``read``, for a table whose files are under ``table_root`` although its metadata
        names another location: DuckDB resolves every path in the metadata against ``table_root``.

        The query is the one of the adapter's reader with three more arguments; the table
        root and the version are quoted literals and the snapshot id is an integer. Errors
        are judged by the same rule (``adapter_readers.classified``).
        """
        snapshot = _snapshot(state, snapshot_id)
        if snapshot is None:
            return empty_table()
        version = state.metadata_location.rsplit("/", 1)[-1].removesuffix(".metadata.json")
        arguments = (
            f"{sql_literal(table_root)}, allow_moved_paths = true, version = {sql_literal(version)}, "
            f"version_name_format = '%s%s.metadata.json', snapshot_from_id = {int(snapshot.snapshot_id)}"
        )
        if self._connection is None:
            self._connection = open_local_session()
        try:
            result: pa.Table = self._connection.sql(f"FROM iceberg_scan({arguments})").to_arrow_table()
        except duckdb.Error as exc:
            raise adapter_readers.classified(self.name, exc) from exc
        return result


class PlacedDuckDBReader:
    """DuckDB on a warehouse whose locations name the fixed root (docs/adr/0097).

    DuckDB opens files itself, so it is handed the real directory of the table and resolves
    the paths in the metadata against it. Its errors are reworded to name the fixed root.
    """

    name = "duckdb"

    def __init__(self, reader: DuckDBReader, placement: Placement) -> None:
        self._reader = reader
        self._placement = placement

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        table_root = local_fs_path(self._placement.real(state.metadata_location)).rsplit("/metadata/", 1)[0]
        with self._placement.errors():
            return self._reader.read_moved(state, snapshot_id, table_root)


class PlacedSparkReader:
    """Spark on a warehouse whose locations name the fixed root (docs/adr/0133). Optional: it
    joins a world through ``extra_readers``, and worlds can share one process."""

    name = "spark"

    def __init__(self, process: SparkProcess, placement: Placement) -> None:
        self._reader = SparkReader(process, mounted_file_io(VIRTUAL_ROOT, placement.real_root))
        self._placement = placement

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        with self._placement.errors():
            return self._reader.read(state, snapshot_id)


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
