"""Writing a stream of record batches into data files of at most the target size.

Parquet is encoded into an in-memory buffer, one row group per batch. When one more row
group like the largest so far would take the closed file past the target, the buffer is
stored with one PUT and a new file starts. The footer is not written until the file is
closed, so its size is estimated per row group from the widest values and corrected by the
footers of the files already closed. A single batch larger than the target still becomes one
file. Memory held is one buffer of at most about the
target size, its copy during the PUT, and the batch in hand; never a whole group.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.schema import Schema

from tidewater.core.protocols import ObjectStore
from tidewater.core.types import FileContent, FileRef
from tidewater.iceberg import compat
from tidewater.iceberg.datafile import DEFAULT_COMPRESSION, PartitionTarget

COMPRESSION_PROPERTY = "write.parquet.compression-codec"


_FILE_FOOTER_BYTES = 512
_ROW_GROUP_FOOTER_BYTES = 32
_COLUMN_CHUNK_FOOTER_BYTES = 96
_STATISTICS_COPIES = 2
"""A column chunk keeps its minimum and its maximum value in the footer."""


def should_roll(buffered_bytes: int, largest_row_group_bytes: int, target_bytes: int) -> bool:
    """True when one more row group like the largest so far would reach the target.

    ``buffered_bytes`` is what the file would measure if it were closed now.
    """
    return buffered_bytes + largest_row_group_bytes >= target_bytes


def max_value_bytes(column: pa.Array) -> int:
    """The widest value of the column in bytes, which bounds the size of its statistics."""
    kind = column.type
    if (
        pa.types.is_string(kind)
        or pa.types.is_large_string(kind)
        or pa.types.is_binary(kind)
        or pa.types.is_large_binary(kind)
    ):
        widest: int | None = pc.max(pc.binary_length(column)).as_py()
        return widest or 0
    if pa.types.is_primitive(kind):
        return max(1, int(kind.bit_width) // 8)
    return _COLUMN_CHUNK_FOOTER_BYTES * max(1, int(kind.num_fields))


def row_group_footer_bytes(batch: pa.RecordBatch) -> int:
    """Estimate of what one row group holding ``batch`` adds to the parquet footer."""
    columns = sum(_COLUMN_CHUNK_FOOTER_BYTES + _STATISTICS_COPIES * max_value_bytes(column) for column in batch.columns)
    return _ROW_GROUP_FOOTER_BYTES + columns


@dataclass(frozen=True, slots=True)
class RollTarget:
    """What every file of one rolling write has in common: its partition, the size at which
    a file is closed, the data sequence number its entries carry and the table properties
    that control compression and metrics."""

    partition: PartitionTarget
    target_bytes: int
    data_sequence_number: int
    properties: Mapping[str, str]


class RollingWriter:
    """Writes batches into files named by ``next_path``, all under one partition and spec.

    ``written`` lists the files stored so far, also when a later write fails, so the caller
    knows what exists.
    """

    def __init__(self, store: ObjectStore, schema: Schema, target: RollTarget, next_path: Callable[[], str]) -> None:
        self._store = store
        self._schema = schema
        self._arrow_schema = compat.arrow_schema(schema)
        self._partition = target.partition
        self._next_path = next_path
        self._target_bytes = target.target_bytes
        self._data_sequence_number = target.data_sequence_number
        self._properties = target.properties
        self._compression = target.properties.get(COMPRESSION_PROPERTY, DEFAULT_COMPRESSION)
        self._sink: io.BytesIO | None = None
        self._writer: Any = None
        self._largest_row_group = 0
        self._footer_estimate = 0
        self._footer_scale = 1.0
        self.written: list[FileRef] = []

    def write(self, batch: pa.RecordBatch) -> None:
        if batch.num_rows == 0:
            return
        if self._sink is None:
            self._sink = io.BytesIO()
            self._writer = pq.ParquetWriter(self._sink, self._arrow_schema, compression=self._compression)
            self._footer_estimate = _FILE_FOOTER_BYTES + 2 * len(self._arrow_schema.serialize())
        before = self._sink.tell()
        self._writer.write_batch(batch)
        buffered = self._sink.tell()
        added_footer = row_group_footer_bytes(batch)
        self._footer_estimate += added_footer
        self._largest_row_group = max(self._largest_row_group, buffered - before + added_footer)
        if should_roll(buffered + self._closing_bytes(), self._largest_row_group, self._target_bytes):
            self._flush()

    def _closing_bytes(self) -> int:
        """Estimated size of the footer that closing the file would add now."""
        return int(self._footer_estimate * self._footer_scale)

    def finish(self) -> tuple[FileRef, ...]:
        """Store the last, partly filled file and return every file written."""
        self._flush()
        return tuple(self.written)

    def _flush(self) -> None:
        if self._sink is None:
            return
        before_footer = self._sink.tell()
        self._writer.close()
        data = self._sink.getvalue()
        # A footer larger than estimated raises the estimate for the files that follow.
        self._footer_scale = max(self._footer_scale, (len(data) - before_footer) / max(1, self._footer_estimate))
        parquet_metadata = self._writer.writer.metadata
        self._sink = None
        self._writer = None
        path = self._next_path()
        self._store.put(path, data)
        self.written.append(self._file_ref(path, len(data), parquet_metadata))

    def _file_ref(self, path: str, size: int, parquet_metadata: Any) -> FileRef:
        record_count, metrics = compat.parquet_metrics(parquet_metadata, self._schema, self._properties)
        return FileRef(
            path=path,
            content=FileContent.DATA,
            spec_id=self._partition.spec_id,
            partition=self._partition.partition,
            partition_path=self._partition.partition_path,
            record_count=record_count,
            size_bytes=size,
            data_sequence_number=self._data_sequence_number,
            metrics=metrics,
        )
