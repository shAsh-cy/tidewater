"""Writing data files and delete files as parquet with Iceberg field ids.

The caller chooses every path. Files are buffered in memory and stored with one PUT, so a
file is either fully present or absent. The returned FileRef carries column metrics; its
``data_sequence_number`` is ``UNASSIGNED_SEQUENCE`` unless the caller passes one.
"""

from __future__ import annotations

import dataclasses
import io
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.schema import Schema

from tidewater.core.errors import UsageError
from tidewater.core.protocols import ObjectStore
from tidewater.core.types import FileContent, FileMetrics, FileRef
from tidewater.iceberg import compat
from tidewater.iceberg.delete_index import POSITION_DELETE_PATH_COLUMN, POSITION_DELETE_POS_COLUMN
from tidewater.iceberg.scan import FIELD_ID_KEY

UNASSIGNED_SEQUENCE = compat.UNASSIGNED_SEQUENCE
POSITION_DELETE_PATH_ID = 2147483546
POSITION_DELETE_POS_ID = 2147483545
DEFAULT_COMPRESSION = "zstd"

POSITION_DELETE_SCHEMA = pa.schema(
    [
        pa.field(
            POSITION_DELETE_PATH_COLUMN,
            pa.string(),
            nullable=False,
            metadata={FIELD_ID_KEY: str(POSITION_DELETE_PATH_ID).encode()},
        ),
        pa.field(
            POSITION_DELETE_POS_COLUMN,
            pa.int64(),
            nullable=False,
            metadata={FIELD_ID_KEY: str(POSITION_DELETE_POS_ID).encode()},
        ),
    ]
)


@dataclass(frozen=True, slots=True)
class PartitionTarget:
    """Where a file belongs: the spec, the raw partition tuple and its display path."""

    spec_id: int = 0
    partition: tuple[Any, ...] = ()
    partition_path: str = ""


UNPARTITIONED = PartitionTarget()


def _write_parquet(
    store: ObjectStore, path: str, schema: pa.Schema, tables: Iterable[pa.Table | pa.RecordBatch], compression: str
) -> tuple[pq.FileMetaData, int]:
    sink = io.BytesIO()
    writer = pq.ParquetWriter(sink, schema, compression=compression)
    try:
        for table in tables:
            if isinstance(table, pa.RecordBatch):
                writer.write_batch(table.cast(schema))
            else:
                writer.write_table(table.cast(schema))
    finally:
        writer.close()
    data = sink.getvalue()
    store.put(path, data)
    return writer.writer.metadata, len(data)


def write_data_file(  # noqa: PLR0913 - signature fixed by the workstream contract
    store: ObjectStore,
    path: str,
    schema: Schema,
    spec_id: int,
    partition: tuple[Any, ...],
    partition_path: str,
    batches: Iterable[pa.RecordBatch | pa.Table],
    *,
    compression: str = DEFAULT_COMPRESSION,
    properties: Mapping[str, str] | None = None,
    data_sequence_number: int = UNASSIGNED_SEQUENCE,
    sort_order_id: int | None = None,
) -> FileRef:
    """Write record batches as one parquet data file and return its FileRef with metrics.

    Batches are cast to the table schema. ``properties`` are the table properties that
    control metrics collection (``write.metadata.metrics.*``).
    """
    parquet_metadata, size = _write_parquet(store, path, compat.arrow_schema(schema), batches, compression)
    record_count, metrics = compat.parquet_metrics(parquet_metadata, schema, properties or {})
    return FileRef(
        path=path,
        content=FileContent.DATA,
        spec_id=spec_id,
        partition=partition,
        partition_path=partition_path,
        record_count=record_count,
        size_bytes=size,
        data_sequence_number=data_sequence_number,
        metrics=dataclasses.replace(metrics, sort_order_id=sort_order_id),
    )


def _position_delete_table(rows: Mapping[str, Sequence[int] | pa.Array]) -> pa.Table:
    """One table of (file_path, pos) sorted by path then position. Loops over files, not rows."""
    paths: list[pa.Array] = []
    positions: list[pa.Array] = []
    for data_path in sorted(rows):
        file_positions = pc.unique(pa.array(rows[data_path], pa.int64()))
        file_positions = file_positions.take(pc.sort_indices(file_positions))
        positions.append(file_positions)
        paths.append(pa.repeat(pa.scalar(data_path, pa.string()), len(file_positions)))
    if not positions:
        raise UsageError("a position delete file needs at least one data file path")
    return pa.Table.from_arrays([pa.concat_arrays(paths), pa.concat_arrays(positions)], schema=POSITION_DELETE_SCHEMA)


def _position_delete_metrics(table: pa.Table) -> FileMetrics:
    """Counts and bounds of both columns. The path bounds let readers and validation prune by path."""
    path_range = pc.min_max(table.column(POSITION_DELETE_PATH_COLUMN)).as_py()
    pos_range = pc.min_max(table.column(POSITION_DELETE_POS_COLUMN)).as_py()
    return FileMetrics(
        value_counts={POSITION_DELETE_PATH_ID: table.num_rows, POSITION_DELETE_POS_ID: table.num_rows},
        null_value_counts={POSITION_DELETE_PATH_ID: 0, POSITION_DELETE_POS_ID: 0},
        lower_bounds={
            POSITION_DELETE_PATH_ID: path_range["min"].encode(),
            POSITION_DELETE_POS_ID: pos_range["min"].to_bytes(8, "little", signed=True),
        },
        upper_bounds={
            POSITION_DELETE_PATH_ID: path_range["max"].encode(),
            POSITION_DELETE_POS_ID: pos_range["max"].to_bytes(8, "little", signed=True),
        },
    )


def write_position_delete_file(
    store: ObjectStore,
    path: str,
    rows: Mapping[str, Sequence[int] | pa.Array],
    target: PartitionTarget = UNPARTITIONED,
    *,
    referenced_data_file: str | None = None,
) -> FileRef:
    """Write a position delete file for ``{data file path: 0-based positions}``.

    ``referenced_data_file`` may be set only when every row targets that one data file. The
    file path bounds are recorded so that readers and validation can prune by path.
    """
    if referenced_data_file is not None and set(rows) != {referenced_data_file}:
        raise UsageError("referenced_data_file must be the only data file the delete file targets")
    table = _position_delete_table(rows)
    if table.num_rows == 0:
        raise UsageError("a position delete file needs at least one position")
    _metadata, size = _write_parquet(store, path, POSITION_DELETE_SCHEMA, [table], DEFAULT_COMPRESSION)
    return FileRef(
        path=path,
        content=FileContent.POSITION_DELETES,
        spec_id=target.spec_id,
        partition=target.partition,
        partition_path=target.partition_path,
        record_count=table.num_rows,
        size_bytes=size,
        data_sequence_number=UNASSIGNED_SEQUENCE,
        referenced_data_file=referenced_data_file,
        metrics=_position_delete_metrics(table),
    )


def _equality_delete_schema(schema: Schema, equality_ids: Sequence[int], table: pa.Table) -> pa.Schema:
    """The Arrow fields of ``equality_ids``, each of which must be a column of ``table``."""
    if not equality_ids:
        raise UsageError("an equality delete file needs at least one equality field id")
    by_id = {int(f.metadata[FIELD_ID_KEY]): f for f in compat.arrow_schema(schema)}
    missing = [
        field_id for field_id in equality_ids if field_id not in by_id or by_id[field_id].name not in table.column_names
    ]
    if missing:
        raise UsageError(f"equality field ids {missing} are not columns of the schema and the delete rows")
    return pa.schema([by_id[field_id] for field_id in equality_ids])


def write_equality_delete_file(
    store: ObjectStore,
    path: str,
    schema: Schema,
    equality_ids: Sequence[int],
    table: pa.Table,
    target: PartitionTarget = UNPARTITIONED,
    *,
    compression: str = DEFAULT_COMPRESSION,
) -> FileRef:
    """Write an equality delete file holding the ``equality_ids`` columns of ``table``.

    ``table`` columns are matched by name to the table schema's fields. With
    ``UNPARTITIONED`` as the target on a partitioned table this is a global delete.
    """
    delete_schema = _equality_delete_schema(schema, equality_ids, table)
    rows = table.select([f.name for f in delete_schema])
    parquet_metadata, size = _write_parquet(store, path, delete_schema, [rows], compression)
    record_count, metrics = compat.parquet_metrics(
        parquet_metadata, schema.select(*[f.name for f in delete_schema]), {}
    )
    return FileRef(
        path=path,
        content=FileContent.EQUALITY_DELETES,
        spec_id=target.spec_id,
        partition=target.partition,
        partition_path=target.partition_path,
        record_count=record_count,
        size_bytes=size,
        data_sequence_number=UNASSIGNED_SEQUENCE,
        equality_ids=tuple(equality_ids),
        metrics=metrics,
    )
