"""The only module that touches PyIceberg private or semi-private APIs.

PyIceberg is pinned to an exact version. Every wrapped API has a probe in ``run_probes``, which
``tidewater doctor`` prints; a failing probe means the dependent feature must not be used.

What is wrapped, and why (docs/adr/0001, 0010, 0013):

- Manifest writing: a ``ManifestWriterV2`` subclass that can write delete manifests, keeps the
  optional v2 field ``referenced_data_file``, and writes a deterministic Avro sync marker.
- Manifest reading with the v3 entry layout, so ``referenced_data_file``, ``content_offset``
  and ``content_size_in_bytes`` are visible for v2 and v3 tables.
- Manifest list writing with a deterministic sync marker.
- Snapshot construction with a caller-chosen id, sequence number and timestamp.
- FileRef to DataFile conversion and partition records.
- A catalog whose table I/O goes through an ObjectStore (``py-io-impl``).
- Deletion vector decoding and parquet statistics helpers.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import zlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.avro.codecs import AvroCompressionCodec
from pyiceberg.avro.file import AvroFile, AvroOutputFile
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.io import PY_IO_IMPL, OutputFile
from pyiceberg.io.pyarrow import (
    compute_statistics_plan,
    data_file_statistics_from_parquet_metadata,
    parquet_path_to_id_mapping,
    schema_to_pyarrow,
)
from pyiceberg.manifest import (
    DATA_FILE_TYPE,
    DEFAULT_READ_VERSION,
    MANIFEST_ENTRY_SCHEMAS,
    MANIFEST_LIST_FILE_SCHEMAS,
    DataFile,
    DataFileContent,
    FileFormat,
    ManifestContent,
    ManifestEntry,
    ManifestEntryStatus,
    ManifestFile,
    ManifestListWriterV2,
    ManifestWriterV2,
    data_file_with_partition,
    manifest_entry_schema_with_data_file,
    read_manifest_list,
)
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table.deletion_vector import DeletionVector, _extract_vector_payload
from pyiceberg.table.metadata import TableMetadata, new_table_metadata
from pyiceberg.table.snapshots import Operation, Snapshot, Summary
from pyiceberg.table.sorting import UNSORTED_SORT_ORDER
from pyiceberg.table.update import AddSnapshotUpdate, update_table_metadata
from pyiceberg.transforms import VoidTransform
from pyiceberg.typedef import Properties, Record, TableVersion
from pyiceberg.types import LongType, NestedField, StringType, StructType
from pyroaring import BitMap

from tidewater.core.errors import EnvironmentProblemError, RefusedError, UntrustedMetadataError, UsageError
from tidewater.core.fakes import InMemoryStore
from tidewater.core.protocols import ObjectStore
from tidewater.core.types import FileContent, FileMetrics, FileRef
from tidewater.store.fileio import BytesInputFile, StoreFileIO

AVRO_CODEC: AvroCompressionCodec = "deflate"
STORE_PROPERTY = "tidewater.object-store"
UNASSIGNED_SEQUENCE = -1
MANIFEST_CONTENT_DATA = "data"
MANIFEST_CONTENT_DELETES = "deletes"

_RECORD_VERSION: TableVersion = 3
"""DataFile records use the v3 layout in memory, so the v3-only fields have a slot."""
_REFERENCED_DATA_FILE_ID = 143
_DV_MAGIC = bytes([0xD1, 0xD3, 0x39, 0x64])
_STALE_SEQUENCE_MARKER = "older than last sequence number"
_ENTRY_READ_TYPES: dict[int, Callable[..., Any]] = {-1: ManifestEntry, 2: DataFile}
_ENTRY_READ_ENUMS: dict[int, Callable[..., Any]] = {0: ManifestEntryStatus, 101: FileFormat, 134: DataFileContent}


@dataclass(frozen=True, slots=True)
class ProbeResult:
    name: str
    ok: bool
    detail: str


# --- data file records -------------------------------------------------------------------


def _slot(name: str) -> int:
    for position, field in enumerate(DATA_FILE_TYPE[_RECORD_VERSION].fields):
        if field.name == name:
            return position
    raise EnvironmentProblemError(f"PyIceberg data file layout has no field {name!r}")


def _optional_slot(data_file: DataFile, name: str) -> Any:
    position = _slot(name)
    return data_file[position] if position < len(data_file) else None


def partition_record(values: Sequence[Any]) -> Record:
    return Record(*values)


def partition_tuple(record: Record) -> tuple[Any, ...]:
    return tuple(record[position] for position in range(len(record)))


def partition_path(spec: PartitionSpec, schema: Schema, record: Record) -> str:
    """The display path of a partition tuple, ``""`` when the spec is unpartitioned."""
    if len(spec.fields) == 0:
        return ""
    return spec.partition_to_path(record, schema)


def content_of(data_file: DataFile) -> FileContent:
    if data_file.content == DataFileContent.DATA:
        return FileContent.DATA
    if data_file.content == DataFileContent.EQUALITY_DELETES:
        return FileContent.EQUALITY_DELETES
    if data_file.file_format == FileFormat.PUFFIN:
        return FileContent.DELETION_VECTOR
    return FileContent.POSITION_DELETES


def _metrics_of(data_file: DataFile) -> FileMetrics:
    return FileMetrics(
        column_sizes=dict(data_file.column_sizes or {}),
        value_counts=dict(data_file.value_counts or {}),
        null_value_counts=dict(data_file.null_value_counts or {}),
        nan_value_counts=dict(data_file.nan_value_counts or {}),
        lower_bounds=dict(data_file.lower_bounds or {}),
        upper_bounds=dict(data_file.upper_bounds or {}),
        split_offsets=tuple(data_file.split_offsets) if data_file.split_offsets is not None else None,
        sort_order_id=data_file.sort_order_id,
    )


def spec_is_unpartitioned(spec: PartitionSpec) -> bool:
    """True when the spec partitions nothing: no field, or every transform is void.

    Removing a partition field from a v1 table leaves the field in place with a void
    transform, and the spec keeps it after an upgrade to v2. The Java reference
    (``PartitionSpec.isUnpartitioned``) treats such a spec as unpartitioned.
    """
    return all(isinstance(partition_field.transform, VoidTransform) for partition_field in spec.fields)


def file_ref_from_entry(entry: ManifestEntry, spec: PartitionSpec, schema: Schema) -> FileRef:
    """Convert a manifest entry whose sequence numbers were already inherited.

    An entry that still has no data sequence number could not inherit one (it was not added
    by its manifest, and the manifest is not from a v1 table). Reading that as 0 would make
    every equality delete apply to the file, so it is refused.
    """
    data_file = entry.data_file
    if entry.sequence_number is None:
        raise UntrustedMetadataError(
            f"manifest entry {data_file.file_path} has no data sequence number and cannot inherit one"
        )
    return FileRef(
        path=data_file.file_path,
        content=content_of(data_file),
        spec_id=data_file.spec_id,
        partition=partition_tuple(data_file.partition),
        partition_path=partition_path(spec, schema, data_file.partition),
        record_count=data_file.record_count,
        size_bytes=data_file.file_size_in_bytes,
        data_sequence_number=entry.sequence_number,
        file_sequence_number=entry.file_sequence_number,
        added_snapshot_id=entry.snapshot_id,
        equality_ids=tuple(data_file.equality_ids or ()),
        referenced_data_file=_optional_slot(data_file, "referenced_data_file"),
        content_offset=_optional_slot(data_file, "content_offset"),
        content_size_bytes=_optional_slot(data_file, "content_size_in_bytes"),
        file_format=str(data_file.file_format.value),
        metrics=_metrics_of(data_file),
        unpartitioned_spec=spec_is_unpartitioned(spec),
    )


_WRITABLE_CONTENT = {
    FileContent.DATA: DataFileContent.DATA,
    FileContent.POSITION_DELETES: DataFileContent.POSITION_DELETES,
    FileContent.EQUALITY_DELETES: DataFileContent.EQUALITY_DELETES,
}


def data_file_from_ref(ref: FileRef) -> DataFile:
    """Build the PyIceberg record for a file Tidewater adds. Deletion vectors are refused."""
    content = _WRITABLE_CONTENT.get(ref.content)
    if content is None:
        raise RefusedError(f"cannot write a manifest entry for {ref.content.value}: {ref.path}")
    metrics = ref.metrics or FileMetrics()
    data_file = DataFile.from_args(
        _table_format_version=_RECORD_VERSION,
        content=content,
        file_path=ref.path,
        file_format=FileFormat(ref.file_format),
        partition=partition_record(ref.partition),
        record_count=ref.record_count,
        file_size_in_bytes=ref.size_bytes,
        column_sizes=dict(metrics.column_sizes),
        value_counts=dict(metrics.value_counts),
        null_value_counts=dict(metrics.null_value_counts),
        nan_value_counts=dict(metrics.nan_value_counts),
        lower_bounds=dict(metrics.lower_bounds),
        upper_bounds=dict(metrics.upper_bounds),
        key_metadata=None,
        split_offsets=list(metrics.split_offsets) if metrics.split_offsets is not None else None,
        equality_ids=list(ref.equality_ids) if ref.equality_ids else None,
        sort_order_id=metrics.sort_order_id,
        referenced_data_file=ref.referenced_data_file,
    )
    data_file.spec_id = ref.spec_id
    return data_file


def added_entry(snapshot_id: int, data_file: DataFile, sequence_number: int | None) -> ManifestEntry:
    """An ADDED entry. ``sequence_number=None`` leaves the data sequence number to inheritance."""
    return ManifestEntry.from_args(
        status=ManifestEntryStatus.ADDED,
        snapshot_id=snapshot_id,
        sequence_number=sequence_number,
        file_sequence_number=None,
        data_file=data_file,
    )


# --- manifests ---------------------------------------------------------------------------


def _sync_marker(location: str) -> bytes:
    """A stable Avro sync marker, so the same writes produce the same bytes."""
    return hashlib.sha256(location.encode()).digest()[:16]


def _v2_file_struct(partition_type: StructType) -> StructType:
    """The v2 data_file struct plus the optional v2 field ``referenced_data_file`` (id 143)."""
    base = data_file_with_partition(partition_type=partition_type, format_version=2)
    extra = [field for field in DATA_FILE_TYPE[_RECORD_VERSION].fields if field.field_id == _REFERENCED_DATA_FILE_ID]
    return StructType(*base.fields, *extra)


class _ManifestWriter(ManifestWriterV2):
    """A v2 manifest writer for data or delete manifests with deterministic output."""

    def __init__(
        self, content: ManifestContent, spec: PartitionSpec, schema: Schema, output_file: OutputFile, snapshot_id: int
    ) -> None:
        super().__init__(spec, schema, output_file, snapshot_id, AVRO_CODEC)
        self._tidewater_content = content

    def content(self) -> ManifestContent:
        return self._tidewater_content

    @property
    def _meta(self) -> dict[str, str]:
        label = (
            MANIFEST_CONTENT_DELETES if self._tidewater_content == ManifestContent.DELETES else MANIFEST_CONTENT_DATA
        )
        return {**super()._meta, "content": label}

    def new_writer(self) -> AvroOutputFile[ManifestEntry]:
        partition_type = self._spec.partition_type(self._schema)
        record_struct = data_file_with_partition(partition_type=partition_type, format_version=_RECORD_VERSION)
        writer = AvroOutputFile[ManifestEntry](
            output_file=self._output_file,
            file_schema=manifest_entry_schema_with_data_file(2, _v2_file_struct(partition_type)),
            record_schema=manifest_entry_schema_with_data_file(_RECORD_VERSION, record_struct),
            schema_name="manifest_entry",
            metadata=self._meta,
        )
        writer.sync_bytes = _sync_marker(self._output_file.location)
        return writer


def manifest_writer(
    content: str, spec: PartitionSpec, schema: Schema, output_file: OutputFile, snapshot_id: int
) -> ManifestWriterV2:
    """A v2 manifest writer. ``content`` is ``"data"`` or ``"deletes"``.

    Use ``add_entry`` for new files and ``existing`` / ``delete`` for carried entries, inside a
    ``with`` block, then ``to_manifest_file()``.
    """
    if content not in (MANIFEST_CONTENT_DATA, MANIFEST_CONTENT_DELETES):
        raise UsageError(f"unknown manifest content: {content!r}")
    kind = ManifestContent.DELETES if content == MANIFEST_CONTENT_DELETES else ManifestContent.DATA
    return _ManifestWriter(kind, spec, schema, output_file, snapshot_id)


class _ManifestListWriter(ManifestListWriterV2):
    """The v2 manifest list writer with a deterministic sync marker.

    ``__enter__`` repeats the parent's body because the parent creates the Avro writer and
    writes the header in one step, leaving no point at which to set the marker.
    """

    def __enter__(self) -> _ManifestListWriter:
        self._writer = AvroOutputFile[ManifestFile](
            output_file=self._output_file,
            record_schema=MANIFEST_LIST_FILE_SCHEMAS[DEFAULT_READ_VERSION],
            file_schema=MANIFEST_LIST_FILE_SCHEMAS[self._format_version],
            schema_name="manifest_file",
            metadata=self._meta,
        )
        self._writer.sync_bytes = _sync_marker(self._output_file.location)
        self._writer.__enter__()
        return self


def write_manifest_list(
    output_file: OutputFile,
    snapshot_id: int,
    parent_snapshot_id: int | None,
    sequence_number: int,
    manifests: Sequence[ManifestFile],
) -> None:
    """Write a v2 manifest list. Manifests without a sequence number get ``sequence_number``."""
    with _ManifestListWriter(output_file, snapshot_id, parent_snapshot_id, sequence_number, AVRO_CODEC) as writer:
        writer.add_manifests(list(manifests))


def manifest_content(manifest: ManifestFile) -> str:
    return MANIFEST_CONTENT_DELETES if manifest.content == ManifestContent.DELETES else MANIFEST_CONTENT_DATA


def counted[T](items: Iterable[T], limit: int | None, what: str) -> list[T]:
    """Collect ``items``, stopping with UntrustedMetadataError once more than ``limit`` came.

    The count is taken while iterating, so a file with more entries than allowed is never
    held in memory whole.
    """
    if limit is None:
        return list(items)
    collected = list(itertools.islice(items, limit + 1))
    if len(collected) > limit:
        raise UntrustedMetadataError(f"{what} holds more than {limit} entries, which is the limit")
    return collected


def parse_manifest_list(location: str, data: bytes, max_manifests: int | None = None) -> list[ManifestFile]:
    """Parse manifest list bytes. No cache is involved, unlike ``Snapshot.manifests``."""
    return counted(read_manifest_list(BytesInputFile(location, data)), max_manifests, f"manifest list {location}")


def _inherit(entry: ManifestEntry, manifest: ManifestFile) -> ManifestEntry:
    """Sequence number and snapshot id inheritance (spec: Sequence Number Inheritance)."""
    if entry.snapshot_id is None and manifest.added_snapshot_id is not None:
        entry.snapshot_id = manifest.added_snapshot_id
    inherits = manifest.sequence_number == 0 or entry.status == ManifestEntryStatus.ADDED
    if entry.sequence_number is None and inherits:
        entry.sequence_number = manifest.sequence_number
    if entry.file_sequence_number is None and inherits:
        entry.file_sequence_number = manifest.sequence_number
    entry.data_file.spec_id = manifest.partition_spec_id
    return entry


def parse_manifest(manifest: ManifestFile, data: bytes, max_entries: int | None = None) -> list[ManifestEntry]:
    """Parse manifest bytes into entries of every status, with inherited fields filled in."""
    with AvroFile[ManifestEntry](
        BytesInputFile(manifest.manifest_path, data),
        MANIFEST_ENTRY_SCHEMAS[_RECORD_VERSION],
        read_types=_ENTRY_READ_TYPES,
        read_enums=_ENTRY_READ_ENUMS,
    ) as reader:
        entries = counted(reader, max_entries, f"manifest {manifest.manifest_path}")
    return [_inherit(entry, manifest) for entry in entries]


def is_live(entry: ManifestEntry) -> bool:
    return entry.status != ManifestEntryStatus.DELETED


def is_added(entry: ManifestEntry) -> bool:
    return entry.status == ManifestEntryStatus.ADDED


# --- snapshots and metadata --------------------------------------------------------------


def new_snapshot(
    *,
    snapshot_id: int,
    parent_snapshot_id: int | None,
    sequence_number: int,
    timestamp_ms: int,
    manifest_list: str,
    operation: str,
    summary: Mapping[str, str],
    schema_id: int | None,
) -> Snapshot:
    try:
        parsed = Operation(operation)
    except ValueError as err:
        raise UsageError(f"unknown snapshot operation: {operation!r}") from err
    fields: dict[str, Any] = {
        "snapshot-id": snapshot_id,
        "parent-snapshot-id": parent_snapshot_id,
        "sequence-number": sequence_number,
        "timestamp-ms": timestamp_ms,
        "manifest-list": manifest_list,
        "summary": Summary(parsed, **dict(summary)),
        "schema-id": schema_id,
    }
    return Snapshot(**fields)


def summary_properties(snapshot: Snapshot) -> dict[str, str]:
    """The snapshot summary without the operation, or an empty dict when there is none."""
    return dict(snapshot.summary.additional_properties) if snapshot.summary is not None else {}


def next_sequence_number(metadata: TableMetadata) -> int:
    return metadata.next_sequence_number()


def is_stale_sequence_error(error: Exception) -> bool:
    """True for the error PyIceberg raises when another branch advanced the table's sequence number."""
    return isinstance(error, ValueError) and _STALE_SEQUENCE_MARKER in str(error)


# --- catalog over an ObjectStore ---------------------------------------------------------


class CatalogStoreFileIO(StoreFileIO):
    """The FileIO PyIceberg loads through ``py-io-impl``. It finds the store in the properties."""

    def __init__(self, properties: Properties) -> None:
        store: Any = properties.get(STORE_PROPERTY)
        if not isinstance(store, ObjectStore):
            raise EnvironmentProblemError(f"catalog property {STORE_PROPERTY!r} does not hold an ObjectStore")
        super().__init__(store, properties)


def store_io_properties(store: ObjectStore) -> dict[str, Any]:
    """Catalog properties that route all table I/O of a PyIceberg catalog through ``store``."""
    return {
        PY_IO_IMPL: f"{CatalogStoreFileIO.__module__}.{CatalogStoreFileIO.__qualname__}",
        STORE_PROPERTY: store,
    }


def sql_catalog(name: str, uri: str, warehouse: str, store: ObjectStore, **properties: str) -> SqlCatalog:
    """A SqlCatalog whose metadata, manifest and data file I/O goes through ``store``.

    The SQL database itself (``uri``) is opened directly by SQLAlchemy.
    """
    merged: dict[str, Any] = {**properties, "uri": uri, "warehouse": warehouse, **store_io_properties(store)}
    return SqlCatalog(name, **merged)


# --- arrow, parquet, deletion vectors ----------------------------------------------------


def arrow_schema(schema: Schema) -> pa.Schema:
    """The Arrow schema PyIceberg writes for ``schema``, with Iceberg field ids."""
    return schema_to_pyarrow(schema, include_field_ids=True)


def parquet_metrics(
    parquet_metadata: pq.FileMetaData, schema: Schema, properties: Mapping[str, str]
) -> tuple[int, FileMetrics]:
    """Record count and column metrics of a parquet file written with ``schema``."""
    statistics = data_file_statistics_from_parquet_metadata(
        parquet_metadata=parquet_metadata,
        stats_columns=compute_statistics_plan(schema, dict(properties)),
        parquet_column_mapping=parquet_path_to_id_mapping(schema),
    )
    fields = statistics.to_serialized_dict()
    metrics = FileMetrics(
        column_sizes=dict(fields["column_sizes"]),
        value_counts=dict(fields["value_counts"]),
        null_value_counts=dict(fields["null_value_counts"]),
        nan_value_counts=dict(fields["nan_value_counts"]),
        lower_bounds=dict(fields["lower_bounds"]),
        upper_bounds=dict(fields["upper_bounds"]),
        split_offsets=tuple(fields["split_offsets"]) if fields.get("split_offsets") is not None else None,
    )
    return int(fields["record_count"]), metrics


def deletion_vector_positions(blob: bytes) -> pa.Array:
    """Decode a ``deletion-vector-v1`` blob into sorted int64 row positions."""
    bitmaps = DeletionVector._deserialize_bitmap(_extract_vector_payload(blob))
    parts: list[pa.Array] = []
    for key, bitmap in enumerate(bitmaps):
        if len(bitmap) == 0:
            continue
        low = bitmap.to_array()
        sub_positions = pa.Array.from_buffers(pa.uint32(), len(low), [None, pa.py_buffer(low)])
        parts.append(pc.add(sub_positions.cast(pa.int64()), pa.scalar(key << 32, pa.int64())))
    if not parts:
        return pa.array([], pa.int64())
    return pa.concat_arrays(parts)


def encode_deletion_vector(positions: Iterable[int]) -> bytes:
    """Encode row positions as a ``deletion-vector-v1`` blob. Used by tests and the probe."""
    by_key: dict[int, BitMap] = {}
    for position in positions:
        by_key.setdefault(position >> 32, BitMap()).add(position & 0xFFFFFFFF)
    vector = len(by_key).to_bytes(8, "little")
    for key in sorted(by_key):
        vector += key.to_bytes(4, "little") + by_key[key].serialize()
    framed = _DV_MAGIC + vector
    return len(framed).to_bytes(4, "big") + framed + zlib.crc32(framed).to_bytes(4, "big")


# --- probes ------------------------------------------------------------------------------

_PROBE_SCHEMA = Schema(
    NestedField(1, "k", LongType(), required=True), NestedField(2, "v", StringType(), required=False)
)
_PROBE_ROOT = "mem://probe/t"


def _probe_ref(content: FileContent, name: str) -> FileRef:
    return FileRef(
        path=f"{_PROBE_ROOT}/data/{name}",
        content=content,
        spec_id=0,
        partition=(),
        partition_path="",
        record_count=3,
        size_bytes=100,
        data_sequence_number=UNASSIGNED_SEQUENCE,
        referenced_data_file=f"{_PROBE_ROOT}/data/a.parquet" if content is FileContent.POSITION_DELETES else None,
    )


def _probe_write_manifest(store: ObjectStore, name: str, content: str, sequence_number: int | None) -> ManifestFile:
    file_io = StoreFileIO(store)
    ref = _probe_ref(FileContent.DATA if content == MANIFEST_CONTENT_DATA else FileContent.POSITION_DELETES, "f")
    output = file_io.new_output(f"{_PROBE_ROOT}/metadata/{name}")
    with manifest_writer(content, UNPARTITIONED_PARTITION_SPEC, _PROBE_SCHEMA, output, 7) as writer:
        writer.add_entry(added_entry(7, data_file_from_ref(ref), sequence_number))
    return writer.to_manifest_file()


def _probe_delete_manifest() -> str:
    store = InMemoryStore()
    manifest = _probe_write_manifest(store, "d.avro", MANIFEST_CONTENT_DELETES, None)
    entries = parse_manifest(manifest, store.get(manifest.manifest_path))
    ref = file_ref_from_entry(entries[0], UNPARTITIONED_PARTITION_SPEC, _PROBE_SCHEMA)
    if manifest_content(manifest) != MANIFEST_CONTENT_DELETES or ref.content is not FileContent.POSITION_DELETES:
        raise EnvironmentProblemError("delete manifest did not read back as a delete manifest")
    if ref.referenced_data_file != f"{_PROBE_ROOT}/data/a.parquet":
        raise EnvironmentProblemError("referenced_data_file was not kept in a v2 delete manifest")
    return "delete manifest written and read back with referenced_data_file"


def _probe_explicit_sequence() -> str:
    store = InMemoryStore()
    explicit = _probe_write_manifest(store, "e.avro", MANIFEST_CONTENT_DATA, 4)
    inherited = _probe_write_manifest(store, "i.avro", MANIFEST_CONTENT_DATA, None)
    read_back = parse_manifest(explicit, store.get(explicit.manifest_path))[0]
    if read_back.sequence_number != 4 or explicit.min_sequence_number != 4:
        raise EnvironmentProblemError("explicit data sequence number was not kept")
    if inherited.min_sequence_number != UNASSIGNED_SEQUENCE:
        raise EnvironmentProblemError("an inherited entry did not leave the manifest sequence number unassigned")
    return "explicit sequence number kept; inherited entry left unassigned"


def _probe_manifest_list() -> str:
    first, second = InMemoryStore(), InMemoryStore()
    for store in (first, second):
        manifest = _probe_write_manifest(store, "m.avro", MANIFEST_CONTENT_DATA, None)
        output = StoreFileIO(store).new_output(f"{_PROBE_ROOT}/metadata/snap.avro")
        write_manifest_list(output, 7, None, 9, [manifest])
    location = f"{_PROBE_ROOT}/metadata/snap.avro"
    listed = parse_manifest_list(location, first.get(location))
    if [m.sequence_number for m in listed] != [9] or [m.min_sequence_number for m in listed] != [9]:
        raise EnvironmentProblemError("manifest list did not assign the snapshot sequence number")
    for path in (location, f"{_PROBE_ROOT}/metadata/m.avro"):
        if first.get(path) != second.get(path):
            raise EnvironmentProblemError(f"two writes of {path} differ byte for byte")
    return "manifest list assigns sequence numbers; output is byte-identical across writes"


def _probe_metadata() -> TableMetadata:
    return new_table_metadata(
        schema=_PROBE_SCHEMA,
        partition_spec=UNPARTITIONED_PARTITION_SPEC,
        sort_order=UNSORTED_SORT_ORDER,
        location=_PROBE_ROOT,
        properties={"format-version": "2"},
    )


def _probe_snapshot() -> str:
    metadata = _probe_metadata()
    snapshot = new_snapshot(
        snapshot_id=7,
        parent_snapshot_id=None,
        sequence_number=next_sequence_number(metadata),
        timestamp_ms=1,
        manifest_list=f"{_PROBE_ROOT}/metadata/snap.avro",
        operation="append",
        summary={"tidewater.attempt-id": "probe"},
        schema_id=0,
    )
    updated = update_table_metadata(metadata, (AddSnapshotUpdate(snapshot=snapshot),))
    found = updated.snapshot_by_id(7)
    if found is None or summary_properties(found).get("tidewater.attempt-id") != "probe":
        raise EnvironmentProblemError("snapshot summary property did not survive a metadata update")
    stale = new_snapshot(
        snapshot_id=8,
        parent_snapshot_id=7,
        sequence_number=1,
        timestamp_ms=2,
        manifest_list=f"{_PROBE_ROOT}/metadata/snap2.avro",
        operation="append",
        summary={},
        schema_id=0,
    )
    try:
        update_table_metadata(updated, (AddSnapshotUpdate(snapshot=stale),))
    except ValueError as err:
        if not is_stale_sequence_error(err):
            raise EnvironmentProblemError(f"stale sequence number error not recognized: {err}") from err
        return "snapshot built with chosen id; stale sequence number error recognized"
    raise EnvironmentProblemError("a stale sequence number was accepted")


def _probe_catalog() -> str:
    store = InMemoryStore()
    catalog = sql_catalog("probe", "sqlite:///:memory:", "mem://probe/warehouse", store)
    catalog.create_namespace("probe")
    table = catalog.create_table("probe.t", _PROBE_SCHEMA, properties={"format-version": "2"})
    if not isinstance(table.io, CatalogStoreFileIO) or not store.exists(table.metadata_location):
        raise EnvironmentProblemError("catalog metadata was not written through the object store")
    loaded = catalog.load_table("probe.t")
    if not isinstance(loaded.io, CatalogStoreFileIO):
        raise EnvironmentProblemError("loaded table does not use the object store FileIO")
    return "SqlCatalog reads and writes table files through the object store"


def _probe_deletion_vector() -> str:
    wanted = [0, 5, 70_000, (3 << 32) + 9]
    decoded = deletion_vector_positions(encode_deletion_vector(wanted)).to_pylist()
    if decoded != wanted:
        raise EnvironmentProblemError(f"deletion vector decoded as {decoded}")
    return "deletion vector blob decoded"


def _probe_parquet_metrics() -> str:
    schema = arrow_schema(_PROBE_SCHEMA)
    sink = io.BytesIO()
    writer = pq.ParquetWriter(sink, schema)
    writer.write_table(pa.table({"k": [1, 2, 3], "v": ["a", None, "c"]}).cast(schema))
    writer.close()
    count, metrics = parquet_metrics(writer.writer.metadata, _PROBE_SCHEMA, {})
    if count != 3 or metrics.null_value_counts.get(2) != 1 or 1 not in metrics.lower_bounds:
        raise EnvironmentProblemError("parquet statistics are not what the file holds")
    return "parquet statistics computed with field ids"


_PROBES: tuple[tuple[str, Callable[[], str]], ...] = (
    ("delete-manifest-writer", _probe_delete_manifest),
    ("explicit-sequence-number", _probe_explicit_sequence),
    ("manifest-list-writer", _probe_manifest_list),
    ("snapshot-construction", _probe_snapshot),
    ("store-backed-catalog", _probe_catalog),
    ("deletion-vector-reader", _probe_deletion_vector),
    ("parquet-statistics", _probe_parquet_metrics),
)


def run_probes() -> list[ProbeResult]:
    """Exercise every wrapped PyIceberg API against an in-memory store."""
    results: list[ProbeResult] = []
    for name, probe in _PROBES:
        try:
            results.append(ProbeResult(name=name, ok=True, detail=probe()))
        except Exception as err:  # noqa: BLE001 - a probe reports whatever a private API raises
            results.append(ProbeResult(name=name, ok=False, detail=f"{type(err).__name__}: {err}"))
    return results
