"""Reading data files with their deletes applied, batch by batch, with Arrow compute.

No per-row Python loops: positions are matched with ``is_in``, equality deletes with
``is_in`` (one column) or a hash semi-join (several columns), both null-safe.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.schema import Schema

from tidewater.core.errors import RefusedError, UntrustedMetadataError
from tidewater.core.protocols import ObjectStore
from tidewater.core.types import FileContent, FileRef
from tidewater.core.units import MIB
from tidewater.iceberg import compat
from tidewater.iceberg.delete_index import (
    DEFAULT_MAX_DELETE_FILE_BYTES,
    POSITION_DELETE_PATH_COLUMN,
    POSITION_DELETE_POS_COLUMN,
    read_delete_parquet,
)
from tidewater.store.fileio import open_input

DEFAULT_BATCH_SIZE = 65_536
DEFAULT_MAX_DELETION_VECTOR_BYTES = 64 * MIB
FIELD_ID_KEY = b"PARQUET:field_id"
_ROW_COLUMN = "__tidewater_row"


@dataclass(slots=True)
class DeleteCounts:
    """How many rows each delete file removed, by delete file path.

    A row that several delete files would remove is counted for the first one applied:
    position deletes and deletion vectors first, then equality deletes, each oldest first.
    """

    removed: dict[str, int] = field(default_factory=dict)

    def add(self, delete_path: str, rows: int) -> None:
        self.removed[delete_path] = self.removed.get(delete_path, 0) + rows

    def total(self) -> int:
        return sum(self.removed.values())


def field_ids(schema: pa.Schema) -> dict[int, str]:
    """Top-level column name by Iceberg field id, from the Arrow field metadata."""
    by_id: dict[int, str] = {}
    for arrow_field in schema:
        raw = (arrow_field.metadata or {}).get(FIELD_ID_KEY)
        if raw is not None:
            by_id[int(raw)] = arrow_field.name
    return by_id


class DeleteFileCache:
    """Decoded delete files, kept so one delete file is read once for many data files."""

    def __init__(
        self,
        store: ObjectStore,
        *,
        max_delete_file_bytes: int = DEFAULT_MAX_DELETE_FILE_BYTES,
        max_deletion_vector_bytes: int = DEFAULT_MAX_DELETION_VECTOR_BYTES,
    ) -> None:
        self._store = store
        self._max_delete_file_bytes = max_delete_file_bytes
        self._max_deletion_vector_bytes = max_deletion_vector_bytes
        self._position_tables: dict[str, pa.Table] = {}
        self._vectors: dict[tuple[str, int], pa.Array] = {}
        self._equality_tables: dict[str, pa.Table] = {}

    def positions(self, delete_file: FileRef, data_path: str) -> pa.Array:
        """The 0-based row positions ``delete_file`` deletes in the data file at ``data_path``."""
        if delete_file.content is FileContent.DELETION_VECTOR:
            return self._vector(delete_file)
        table = self._position_table(delete_file)
        mine = pc.equal(table.column(POSITION_DELETE_PATH_COLUMN), pa.scalar(data_path))
        return table.column(POSITION_DELETE_POS_COLUMN).filter(mine).combine_chunks().cast(pa.int64())

    def equality_deletes(self, deletes: Sequence[FileRef]) -> list[_EqualityDelete]:
        """The decoded rows of each equality delete file among ``deletes``."""
        return [
            _EqualityDelete(d.path, d.equality_ids, self.equality_rows(d))
            for d in deletes
            if d.content is FileContent.EQUALITY_DELETES
        ]

    def targets(self, delete_file: FileRef) -> frozenset[str]:
        """The data files a position delete file holds rows for.

        A ``DeleteIndex`` resolver that answers from here reads the file once for both
        questions: which data files it names, and which positions it deletes in them.
        """
        paths = self._position_table(delete_file).column(POSITION_DELETE_PATH_COLUMN)
        return frozenset(pc.unique(paths).to_pylist())

    def _position_table(self, delete_file: FileRef) -> pa.Table:
        table = self._position_tables.get(delete_file.path)
        if table is None:
            columns = [POSITION_DELETE_PATH_COLUMN, POSITION_DELETE_POS_COLUMN]
            table = read_delete_parquet(self._store, delete_file, columns, self._max_delete_file_bytes)
            self._position_tables[delete_file.path] = table
        return table

    def equality_rows(self, delete_file: FileRef) -> pa.Table:
        """The delete columns of an equality delete file, named by field id."""
        table = self._equality_tables.get(delete_file.path)
        if table is None:
            raw = read_delete_parquet(self._store, delete_file, None, self._max_delete_file_bytes)
            names = field_ids(raw.schema)
            missing = [field_id for field_id in delete_file.equality_ids if field_id not in names]
            if missing or not delete_file.equality_ids:
                raise UntrustedMetadataError(
                    f"equality delete file {delete_file.path} lacks columns for field ids {missing}"
                )
            table = pa.table({str(field_id): raw.column(names[field_id]) for field_id in delete_file.equality_ids})
            self._equality_tables[delete_file.path] = table
        return table

    def _vector(self, delete_file: FileRef) -> pa.Array:
        if delete_file.content_offset is None or delete_file.content_size_bytes is None:
            raise UntrustedMetadataError(f"deletion vector {delete_file.path} has no content offset and size")
        if delete_file.content_size_bytes > self._max_deletion_vector_bytes:
            raise UntrustedMetadataError(
                f"deletion vector in {delete_file.path} is {delete_file.content_size_bytes} bytes; "
                f"the limit is {self._max_deletion_vector_bytes}"
            )
        key = (delete_file.path, delete_file.content_offset)
        positions = self._vectors.get(key)
        if positions is None:
            blob = self._store.get_range(delete_file.path, delete_file.content_offset, delete_file.content_size_bytes)
            try:
                positions = compat.deletion_vector_positions(blob)
            except (ValueError, IndexError) as err:
                raise UntrustedMetadataError(f"cannot decode deletion vector in {delete_file.path}: {err}") from err
            self._vectors[key] = positions
        return positions


def batch_positions(first_row: int, num_rows: int) -> pa.Array:
    """The positions of a batch's rows within its data file. Positions start at 0."""
    return pa.arange(first_row, first_row + num_rows)


def position_mask(first_row: int, num_rows: int, deleted_positions: pa.Array) -> pa.Array:
    """True for each row of the batch whose position is in ``deleted_positions``."""
    return pc.is_in(batch_positions(first_row, num_rows), value_set=deleted_positions)


def equality_mask(columns: Sequence[pa.Array], delete_columns: Sequence[pa.ChunkedArray | pa.Array]) -> pa.Array:
    """True for each row equal to some delete row on every column. Null equals null."""
    if len(columns) == 1:
        return pc.is_in(columns[0], value_set=_as_array(delete_columns[0]), skip_nulls=False)
    num_rows = len(columns[0])
    rows = pa.arange(0, num_rows)
    left: dict[str, pa.Array] = {_ROW_COLUMN: rows}
    right: dict[str, pa.Array] = {}
    for index, (column, delete_column) in enumerate(zip(columns, delete_columns, strict=True)):
        deletes = _as_array(delete_column)
        left[f"null{index}"] = pc.is_null(column)
        right[f"null{index}"] = pc.is_null(deletes)
        valid = pc.drop_null(pa.concat_arrays([column, deletes]))
        if len(valid) > 0:
            left[f"value{index}"] = pc.fill_null(column, valid[0])
            right[f"value{index}"] = pc.fill_null(deletes, valid[0])
    keys = list(right)
    matched = pa.table(left).join(pa.table(right), keys=keys, join_type="left semi").column(_ROW_COLUMN)
    return pc.is_in(rows, value_set=matched.combine_chunks())


def _as_array(values: pa.ChunkedArray | pa.Array) -> pa.Array:
    return values.combine_chunks() if isinstance(values, pa.ChunkedArray) else values


@dataclass(frozen=True, slots=True)
class _EqualityDelete:
    path: str
    equality_ids: tuple[int, ...]
    rows: pa.Table


def _equality_keep(
    batch: pa.RecordBatch, names: dict[int, str], delete: _EqualityDelete, keep: pa.Array, counts: DeleteCounts
) -> pa.Array:
    columns: list[pa.Array] = []
    delete_columns: list[pa.Array] = []
    for field_id in delete.equality_ids:
        delete_column = _as_array(delete.rows.column(str(field_id)))
        if field_id in names:
            column = batch.column(names[field_id])
            delete_column = delete_column.cast(column.type)
        else:
            # A delete column added after this data file was written reads as null (spec).
            column = pa.nulls(batch.num_rows, delete_column.type)
        columns.append(column)
        delete_columns.append(delete_column)
    return _remove(keep, equality_mask(columns, delete_columns), delete.path, counts)


def _remove(keep: pa.Array, mask: pa.Array, delete_path: str, counts: DeleteCounts) -> pa.Array:
    """Clear ``keep`` where ``mask`` is set and count the rows this delete file removed."""
    removed = pc.sum(pc.and_(keep, mask)).as_py() or 0
    counts.add(delete_path, removed)
    return pc.and_not(keep, mask)


def _project(batch: pa.RecordBatch, names: dict[int, str], target: pa.Schema, data_path: str) -> pa.RecordBatch:
    """Reorder and cast the batch to the table schema by field id; absent optional columns are null."""
    arrays: list[pa.Array] = []
    for target_field in target:
        field_id = int(target_field.metadata[FIELD_ID_KEY])
        if field_id in names:
            arrays.append(batch.column(names[field_id]).cast(target_field.type))
        elif target_field.nullable:
            arrays.append(pa.nulls(batch.num_rows, target_field.type))
        else:
            raise UntrustedMetadataError(f"data file {data_path} lacks required field {target_field.name}")
    return pa.RecordBatch.from_arrays(arrays, schema=target)


@dataclass(frozen=True, slots=True)
class ReadOptions:
    """How one data file is read.

    Rows removed by each delete file are added to ``counts``. ``cache`` keeps decoded delete
    files, so one delete file is read once for the many data files it applies to.
    """

    batch_size: int = DEFAULT_BATCH_SIZE
    counts: DeleteCounts | None = None
    cache: DeleteFileCache | None = None


DEFAULT_READ = ReadOptions()


def read_data_file(
    store: ObjectStore,
    schema: Schema,
    data_file: FileRef,
    deletes: Sequence[FileRef],
    options: ReadOptions = DEFAULT_READ,
) -> Iterator[pa.RecordBatch]:
    """Yield the live rows of ``data_file`` in file order, projected to ``schema`` by field id.

    ``deletes`` are the delete files that apply (``DeleteIndex.deletes_for``).
    """
    delete_cache = options.cache if options.cache is not None else DeleteFileCache(store)
    tally = options.counts if options.counts is not None else DeleteCounts()
    positional = [
        (d.path, delete_cache.positions(d, data_file.path))
        for d in deletes
        if d.content is not FileContent.EQUALITY_DELETES
    ]
    equality = delete_cache.equality_deletes(deletes)
    target = compat.arrow_schema(schema)
    with open_input(store, data_file.path, size=data_file.size_bytes) as source:
        parquet = pq.ParquetFile(source)
        names = field_ids(parquet.schema_arrow)
        if not names:
            raise RefusedError(f"data file {data_file.path} carries no Iceberg field ids")
        wanted = {int(f.metadata[FIELD_ID_KEY]) for f in target} | {i for d in equality for i in d.equality_ids}
        columns = [name for field_id, name in names.items() if field_id in wanted]
        first_row = 0
        for batch in parquet.iter_batches(batch_size=options.batch_size, columns=columns):
            keep = pa.repeat(pa.scalar(True), batch.num_rows)  # noqa: FBT003 - Arrow scalar value
            for delete_path, positions in positional:
                keep = _remove(keep, position_mask(first_row, batch.num_rows, positions), delete_path, tally)
            for delete in equality:
                keep = _equality_keep(batch, names, delete, keep, tally)
            first_row += batch.num_rows
            live = _project(batch.filter(keep), names, target, data_file.path)
            if live.num_rows > 0:
                yield live
