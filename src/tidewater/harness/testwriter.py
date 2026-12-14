"""The model-tier test writer: appends, position deletes, equality deletes and upserts.

Every commit carries the property ``tidewater.harness.op-id``, so the harness can decide
whether an operation is in the table by looking at the table, including after an ambiguous
commit. Deletion vectors are out of scope (docs/adr/0005).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import pyarrow as pa
import pyarrow.compute as pc
from pyiceberg.manifest import DataFile, DataFileContent, FileFormat
from pyiceberg.typedef import Record

from tidewater.core.errors import AmbiguousCommitError, CommitConflictError, UsageError
from tidewater.core.fakes import NullMeter
from tidewater.core.protocols import Clock, DeleteMode, IdSource, ObjectStore, TableState, WriteResult
from tidewater.core.types import FileRef, SnapshotChange
from tidewater.harness.canonical import KEY, canonicalize
from tidewater.harness.manifests import Entry, ManifestStore
from tidewater.harness.readers import FILE_COLUMN, POS_COLUMN, ReferenceScan
from tidewater.harness.workloads import day_ordinals
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.committer import Committer
from tidewater.iceberg.datafile import (
    PartitionTarget,
    write_data_file,
    write_equality_delete_file,
    write_position_delete_file,
)

OP_ID_PROPERTY = "tidewater.harness.op-id"
REASON_AMBIGUOUS = "ambiguous"
REASON_CONFLICT = "conflict"
REASON_NO_ROWS = "no matching rows"


@dataclass(frozen=True, slots=True)
class PreparedWrite:
    """Files already in storage and the change that will commit them: an in-flight write."""

    op_id: str
    change: SnapshotChange
    paths: tuple[str, ...]


def find_op_snapshot(state: TableState, op_id: str) -> int | None:
    """The id of the snapshot that carries ``op_id``, or None when the operation is not in the table."""
    for snapshot in state.metadata.snapshots:
        if compat.summary_properties(snapshot).get(OP_ID_PROPERTY) == op_id:
            return snapshot.snapshot_id
    return None


class HarnessWriter:
    """Implements ``core.protocols.Writer`` on the store-backed catalog."""

    def __init__(self, name: str, catalog: PyIcebergCatalog, store: ObjectStore, clock: Clock, ids: IdSource) -> None:
        self.name = name
        self._catalog = catalog
        self._store = store
        self._ids = ids
        self._committer = Committer(catalog, store, clock, ids, NullMeter())
        self._manifests = ManifestStore(store)
        self._scan = ReferenceScan(store)
        self._op_counter = 0
        self._file_counter = 0
        self.last_op_id = ""

    # --- Writer protocol -----------------------------------------------------------------

    def append(self, table: str, rows: pa.Table) -> WriteResult:
        return self.append_files(table, rows, files=1)

    def delete(self, table: str, keys: Sequence[int], mode: DeleteMode) -> WriteResult:
        op_id = self._next_op()
        state = self._catalog.load(table)
        deletes = self._delete_files(state, op_id, keys, mode)
        if not deletes:
            return WriteResult(committed=False, reason=REASON_NO_ROWS)
        change = SnapshotChange(operation="delete", add=tuple(deletes), summary={OP_ID_PROPERTY: op_id})
        return self._commit(table, change)

    def upsert(self, table: str, rows: pa.Table, mode: DeleteMode) -> WriteResult:
        op_id = self._next_op()
        state = self._catalog.load(table)
        keys = rows.column(KEY).to_pylist()
        deletes = self._delete_files(state, op_id, keys, mode)
        data = self._data_files(state, op_id, rows, files=1)
        change = SnapshotChange(operation="overwrite", add=(*data, *deletes), summary={OP_ID_PROPERTY: op_id})
        return self._commit(table, change)

    # --- more ways to append -------------------------------------------------------------

    def append_files(self, table: str, rows: pa.Table, files: int) -> WriteResult:
        """One commit that adds ``rows`` as at least ``files`` data files (more when they span days)."""
        return self.commit_prepared(table, self.prepare_append(table, rows, files))

    def prepare_append(self, table: str, rows: pa.Table, files: int) -> PreparedWrite:
        """Write the data files and stop before the commit."""
        op_id = self._next_op()
        data = self._data_files(self._catalog.load(table), op_id, rows, files)
        change = SnapshotChange(operation="append", add=tuple(data), summary={OP_ID_PROPERTY: op_id})
        return PreparedWrite(op_id=op_id, change=change, paths=tuple(ref.path for ref in data))

    def commit_prepared(self, table: str, prepared: PreparedWrite) -> WriteResult:
        self.last_op_id = prepared.op_id
        return self._commit(table, prepared.change)

    def drop_files(self, table: str, paths: Sequence[str]) -> WriteResult:
        """One commit that removes the data files ``paths`` and nothing else: delete files that
        pointed into them stay in the table."""
        op_id = self._next_op()
        change = SnapshotChange(operation="delete", remove=tuple(paths), summary={OP_ID_PROPERTY: op_id})
        return self._commit(table, change)

    def commit_reference(self, table: str, ref: FileRef, branch: str) -> WriteResult:
        """Commit a snapshot on ``branch`` that names ``ref`` exactly as it is spelled.

        The project's own committer refuses misleading spellings, so the snapshot is built with
        PyIceberg's snapshot producer, which writes the path it is given and opens no file. Its
        snapshot id and file names are drawn from the writer's id source.
        """
        op_id = self._next_op()
        target = self._catalog.pyiceberg_table(table)
        data_file = DataFile.from_args(
            content=DataFileContent.DATA,
            file_path=ref.path,
            file_format=FileFormat.PARQUET,
            partition=Record(*ref.partition),
            record_count=ref.record_count,
            file_size_in_bytes=ref.size_bytes,
        )
        data_file.spec_id = ref.spec_id
        compat.pyiceberg_fast_append(
            target,
            snapshot_id=self._ids.snapshot_id(),
            commit_uuid=self._ids.uuid(),
            data_files=[data_file],
            properties={OP_ID_PROPERTY: op_id},
            branch=branch,
        )
        snapshot_id = find_op_snapshot(self._catalog.load(table), op_id)
        return WriteResult(committed=snapshot_id is not None, snapshot_id=snapshot_id)

    def append_pyiceberg(self, table: str, rows: pa.Table) -> WriteResult:
        """Append through PyIceberg's own writer and snapshot producer. The snapshot id and the
        UUID in the file names are drawn from the writer's id source."""
        op_id = self._next_op()
        target = self._catalog.pyiceberg_table(table)
        arrow_rows = canonicalize(rows).cast(compat.arrow_schema(target.schema()))
        compat.pyiceberg_fast_append(
            target,
            snapshot_id=self._ids.snapshot_id(),
            commit_uuid=self._ids.uuid(),
            rows=arrow_rows,
            properties={OP_ID_PROPERTY: op_id},
        )
        snapshot_id = find_op_snapshot(self._catalog.load(table), op_id)
        return WriteResult(committed=snapshot_id is not None, snapshot_id=snapshot_id)

    # --- internals -----------------------------------------------------------------------

    def _next_op(self) -> str:
        self._op_counter += 1
        self.last_op_id = f"{self.name}-{self._op_counter:05d}"
        return self.last_op_id

    def _commit(self, table: str, change: SnapshotChange) -> WriteResult:
        paths = tuple(ref.path for ref in change.add)
        try:
            result = self._committer.commit(table, change, run_id=self.name)
        except AmbiguousCommitError:
            return WriteResult(committed=False, reason=REASON_AMBIGUOUS, written_paths=paths)
        except CommitConflictError:
            return WriteResult(committed=False, reason=REASON_CONFLICT, written_paths=paths)
        return WriteResult(committed=True, snapshot_id=result.snapshot_id, written_paths=paths)

    def _path(self, state: TableState, partition_path: str, op_id: str, kind: str) -> str:
        self._file_counter += 1
        middle = f"{partition_path}/" if partition_path else ""
        location = state.metadata.location.rstrip("/")
        return f"{location}/data/{middle}{op_id}-{kind}-{self._file_counter:06d}.parquet"

    def _data_files(self, state: TableState, op_id: str, rows: pa.Table, files: int) -> list[FileRef]:
        if rows.num_rows == 0 or files < 1:
            raise UsageError("an append needs at least one row and one file")
        ordered = canonicalize(rows)
        schema = state.metadata.schema()
        spec = state.metadata.spec()
        chunk = -(-ordered.num_rows // files)
        refs: list[FileRef] = []
        for start in range(0, ordered.num_rows, chunk):
            part = ordered.slice(start, chunk)
            days = day_ordinals(part)
            for day in pc.unique(days).to_pylist():
                partition_path = compat.partition_path(spec, schema, compat.partition_record([day]))
                refs.append(
                    write_data_file(
                        self._store,
                        self._path(state, partition_path, op_id, "data"),
                        schema,
                        spec.spec_id,
                        (day,),
                        partition_path,
                        [part.filter(pc.equal(days, day))],
                    )
                )
        return refs

    def _delete_files(self, state: TableState, op_id: str, keys: Sequence[int], mode: DeleteMode) -> list[FileRef]:
        """One delete file per partition that holds a live row with one of ``keys``."""
        snapshot = state.metadata.snapshot_by_name("main")
        if snapshot is None or not keys:
            return []
        files = self._manifests.snapshot(snapshot)
        located = self._scan.live_rows(files).select([KEY, FILE_COLUMN, POS_COLUMN])
        located = located.filter(pc.is_in(located.column(KEY), value_set=pa.array(keys, pa.int64())))
        by_partition: dict[tuple[int, tuple[object, ...]], list[Entry]] = {}
        hit_paths = set(pc.unique(located.column(FILE_COLUMN)).to_pylist())
        for entry in files.data_files:
            if entry.path in hit_paths:
                by_partition.setdefault(entry.partition_key, []).append(entry)
        return [
            self._delete_file(state, op_id, entries, located, mode)
            for _key, entries in sorted(by_partition.items(), key=lambda item: item[1][0].partition_path)
        ]

    def _delete_file(
        self, state: TableState, op_id: str, entries: Sequence[Entry], located: pa.Table, mode: DeleteMode
    ) -> FileRef:
        first = entries[0]
        target = PartitionTarget(first.spec_id, tuple(value for _name, value in first.partition), first.partition_path)
        files = located.column(FILE_COLUMN)
        if mode is DeleteMode.POSITION:
            positions = {
                entry.path: located.column(POS_COLUMN).filter(pc.equal(files, entry.path)).combine_chunks()
                for entry in entries
            }
            path = self._path(state, first.partition_path, op_id, "posdel")
            return write_position_delete_file(self._store, path, positions, target)
        if mode is DeleteMode.EQUALITY:
            here = pc.is_in(files, value_set=pa.array([entry.path for entry in entries], pa.string()))
            rows = pa.table({KEY: pc.unique(located.column(KEY).filter(here).combine_chunks())})
            schema = state.metadata.schema()
            path = self._path(state, first.partition_path, op_id, "eqdel")
            return write_equality_delete_file(
                self._store, path, schema, [schema.find_field(KEY).field_id], rows, target
            )
        raise UsageError(f"the test writer does not write {mode.value} deletes (docs/adr/0005)")
