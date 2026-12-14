"""Which delete files apply to which data files (plan section 3.2, spec "Scan Planning").

Each rule is one small function so that it can be read, tested and mutated on its own.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from tidewater.core.errors import UntrustedMetadataError
from tidewater.core.protocols import ObjectStore
from tidewater.core.types import FileContent, FileRef, TableView
from tidewater.core.units import MIB
from tidewater.store.fileio import open_input

POSITION_DELETE_PATH_COLUMN = "file_path"
POSITION_DELETE_POS_COLUMN = "pos"
DEFAULT_MAX_DELETE_FILE_BYTES = 1024 * MIB

PositionTargets = Callable[[FileRef], frozenset[str]]
"""Returns the data file paths a position delete file holds rows for."""

_PartitionKey = tuple[int, tuple[Any, ...]]


def position_sequence_applies(data_sequence: int, delete_sequence: int) -> bool:
    """Position deletes and deletion vectors apply to data of the same or an older commit."""
    return data_sequence <= delete_sequence


def equality_sequence_applies(data_sequence: int, delete_sequence: int) -> bool:
    """Equality deletes apply only to data of a strictly older commit."""
    return data_sequence < delete_sequence


def same_partition(data_file: FileRef, delete_file: FileRef) -> bool:
    """Spec id and partition values are both equal."""
    return data_file.spec_id == delete_file.spec_id and data_file.partition == delete_file.partition


def is_global_delete(delete_file: FileRef) -> bool:
    """An equality delete written under an unpartitioned spec applies to every partition.

    Unpartitioned is a property of the spec, not of the tuple: a spec whose fields are all
    void transforms is unpartitioned although its partition tuple holds one null per field.
    """
    return delete_file.unpartitioned_spec or len(delete_file.partition) == 0


_ARROW_ERRORS = (pa.ArrowException, ValueError, KeyError)
"""What Arrow raises for a Parquet file it cannot read. Store errors are not among them."""


def read_delete_parquet(
    store: ObjectStore, delete_file: FileRef, columns: Sequence[str] | None, max_bytes: int
) -> pa.Table:
    """Read a Parquet delete file whole, after checking the size it will take.

    The size in the manifest entry and the uncompressed size in the file's own footer must
    both be within ``max_bytes``. A file Arrow cannot read is untrusted metadata.
    """
    if delete_file.size_bytes > max_bytes:
        raise UntrustedMetadataError(
            f"delete file {delete_file.path} is {delete_file.size_bytes} bytes; the limit is {max_bytes}"
        )
    try:
        with open_input(store, delete_file.path, size=delete_file.size_bytes) as source:
            parquet = pq.ParquetFile(source)
            footer = parquet.metadata
            decoded = sum(footer.row_group(number).total_byte_size for number in range(footer.num_row_groups))
            if decoded > max_bytes:
                raise UntrustedMetadataError(
                    f"delete file {delete_file.path} decodes to {decoded} bytes; the limit is {max_bytes}"
                )
            absent = [name for name in columns or () if name not in parquet.schema_arrow.names]
            if absent:
                raise KeyError(f"no column {absent[0]}")
            return parquet.read(columns=list(columns) if columns is not None else None)
    except _ARROW_ERRORS as err:
        raise UntrustedMetadataError(
            f"cannot read delete file {delete_file.path}: {type(err).__name__}: {err}"
        ) from err


def position_delete_targets(store: ObjectStore, delete_file: FileRef) -> frozenset[str]:
    """The distinct ``file_path`` values in a position delete file, read with pyarrow."""
    table = read_delete_parquet(store, delete_file, [POSITION_DELETE_PATH_COLUMN], DEFAULT_MAX_DELETE_FILE_BYTES)
    return frozenset(pc.unique(table.column(POSITION_DELETE_PATH_COLUMN)).to_pylist())


def _partition_key(file: FileRef) -> _PartitionKey:
    return (file.spec_id, file.partition)


def _ordered(files: list[FileRef]) -> tuple[FileRef, ...]:
    return tuple(sorted(files, key=lambda f: (f.data_sequence_number, f.path)))


class DeleteIndex:
    """Delete applicability for the live files of one snapshot.

    Without a ``resolver``, a position delete file that names no ``referenced_data_file`` is
    taken to apply to every data file of its partition that is old enough: the conservative
    answer available from metadata alone. With a resolver (for example
    ``lambda f: position_delete_targets(store, f)``) the answer is exact, at the cost of
    reading those delete files.
    """

    def __init__(self, view: TableView, resolver: PositionTargets | None = None) -> None:
        self._data_files = view.data_files
        self._delete_files = view.delete_files
        self._resolver = resolver
        self._targets: dict[str, frozenset[str]] = {}
        self._vectors: dict[str, list[FileRef]] = defaultdict(list)
        self._scoped_position: dict[str, list[FileRef]] = defaultdict(list)
        self._partition_position: dict[_PartitionKey, list[FileRef]] = defaultdict(list)
        self._partition_equality: dict[_PartitionKey, list[FileRef]] = defaultdict(list)
        self._global_equality: list[FileRef] = []
        for delete_file in view.delete_files:
            self._add(delete_file)

    def _add(self, delete_file: FileRef) -> None:
        if delete_file.content is FileContent.DELETION_VECTOR:
            self._vectors[delete_file.referenced_data_file or ""].append(delete_file)
        elif delete_file.content is FileContent.EQUALITY_DELETES:
            if is_global_delete(delete_file):
                self._global_equality.append(delete_file)
            else:
                self._partition_equality[_partition_key(delete_file)].append(delete_file)
        elif delete_file.referenced_data_file is not None:
            self._scoped_position[delete_file.referenced_data_file].append(delete_file)
        else:
            self._partition_position[_partition_key(delete_file)].append(delete_file)

    def deletes_for(self, data_file: FileRef) -> tuple[FileRef, ...]:
        """Every delete file a reader must apply to ``data_file``, oldest first."""
        vectors = self._vectors_for(data_file)
        position = [] if vectors else self._position_deletes_for(data_file)
        return _ordered(vectors + position + self._equality_deletes_for(data_file))

    def dangling(self) -> tuple[FileRef, ...]:
        """Delete files that apply to no live data file of the snapshot."""
        applied: set[str] = set()
        for data_file in self._data_files:
            applied.update(delete_file.path for delete_file in self.deletes_for(data_file))
        return tuple(delete_file for delete_file in self._delete_files if delete_file.path not in applied)

    def _vectors_for(self, data_file: FileRef) -> list[FileRef]:
        return [
            vector
            for vector in self._vectors.get(data_file.path, ())
            if same_partition(data_file, vector)
            and position_sequence_applies(data_file.data_sequence_number, vector.data_sequence_number)
        ]

    def _position_deletes_for(self, data_file: FileRef) -> list[FileRef]:
        """Position delete files for a data file that has no deletion vector."""
        scoped = [
            delete_file
            for delete_file in self._scoped_position.get(data_file.path, ())
            if same_partition(data_file, delete_file)
        ]
        unscoped = [
            delete_file
            for delete_file in self._partition_position.get(_partition_key(data_file), ())
            if self._may_target(delete_file, data_file.path)
        ]
        return [
            delete_file
            for delete_file in scoped + unscoped
            if position_sequence_applies(data_file.data_sequence_number, delete_file.data_sequence_number)
        ]

    def _equality_deletes_for(self, data_file: FileRef) -> list[FileRef]:
        candidates = self._partition_equality.get(_partition_key(data_file), []) + self._global_equality
        return [
            delete_file
            for delete_file in candidates
            if equality_sequence_applies(data_file.data_sequence_number, delete_file.data_sequence_number)
        ]

    def _may_target(self, delete_file: FileRef, data_path: str) -> bool:
        if self._resolver is None:
            return True
        targets = self._targets.get(delete_file.path)
        if targets is None:
            targets = self._resolver(delete_file)
            self._targets[delete_file.path] = targets
        return data_path in targets
