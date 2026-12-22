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
import uuid
import zlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.avro.codecs import AvroCompressionCodec
from pyiceberg.avro.decoder import new_decoder
from pyiceberg.avro.file import AvroFile, AvroOutputFile
from pyiceberg.avro.resolver import resolve_reader
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.exceptions import TableAlreadyExistsError
from pyiceberg.io import PY_IO_IMPL, OutputFile
from pyiceberg.io.pyarrow import (
    _dataframe_to_data_files,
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
    clear_manifest_cache,
    data_file_with_partition,
    manifest_entry_schema_with_data_file,
    read_manifest_list,
    write_manifest,
)
from pyiceberg.manifest import write_manifest_list as pyiceberg_write_manifest_list
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table import CreateTableTransaction, StagedTable, Table
from pyiceberg.table.deletion_vector import DeletionVector, _extract_vector_payload
from pyiceberg.table.locations import load_location_provider
from pyiceberg.table.metadata import TableMetadata, new_table_metadata
from pyiceberg.table.refs import MAIN_BRANCH
from pyiceberg.table.snapshots import Operation, Snapshot, Summary
from pyiceberg.table.sorting import UNSORTED_SORT_ORDER
from pyiceberg.table.update import (
    AddSnapshotUpdate,
    TableRequirement,
    TableUpdate,
    update_table_metadata,
)
from pyiceberg.transforms import VoidTransform
from pyiceberg.typedef import Identifier, Properties, Record, TableVersion
from pyiceberg.types import IntegerType, ListType, LongType, NestedField, StringType, StructType
from pyroaring import BitMap

from tidewater.core.deterministic import ManualClock, SeededIds
from tidewater.core.errors import EnvironmentProblemError, RefusedError, UntrustedMetadataError, UsageError
from tidewater.core.protocols import Clock, IdSource, ObjectStore
from tidewater.core.types import FileContent, FileMetrics, FileRef
from tidewater.store.fileio import BytesInputFile, StoreFileIO
from tidewater.store.memory import InMemoryStore

AVRO_CODEC: AvroCompressionCodec = "deflate"
STORE_PROPERTY = "tidewater.object-store"
UNASSIGNED_SEQUENCE = -1
MANIFEST_CONTENT_DATA = "data"
MANIFEST_CONTENT_DELETES = "deletes"

_RECORD_VERSION: TableVersion = 3
"""DataFile records use the v3 layout in memory, so the v3-only fields have a slot."""
_REFERENCED_DATA_FILE_ID = 143
_EQUALITY_IDS = NestedField(135, "equality_ids", ListType(136, IntegerType(), element_required=True), required=False)
_INT_MIN, _INT_MAX = -(2**31), 2**31 - 1
_DV_MAGIC = bytes([0xD1, 0xD3, 0x39, 0x64])
_STALE_SEQUENCE_MARKER = "older than last sequence number"
_ENTRY_READ_TYPES: Final[dict[int, Callable[..., Any]]] = {-1: ManifestEntry, 2: DataFile}
_ENTRY_READ_ENUMS: Final[dict[int, Callable[..., Any]]] = {
    0: ManifestEntryStatus,
    101: FileFormat,
    134: DataFileContent,
}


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


def _optional_slot(data_file: DataFile, position: int) -> Any:
    return data_file[position] if position < len(data_file) else None


_REFERENCED_DATA_FILE_SLOT: Final = _slot("referenced_data_file")
_CONTENT_OFFSET_SLOT: Final = _slot("content_offset")
_CONTENT_SIZE_SLOT: Final = _slot("content_size_in_bytes")


def partition_record(values: Sequence[Any]) -> Record:
    return Record(*values)


def partition_tuple(record: Record) -> tuple[Any, ...]:
    return tuple(map(record.__getitem__, range(len(record))))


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


def _map_of[K, V](found: dict[K, V] | None) -> dict[K, V]:
    """An absent map as an empty one. ``is None`` on purpose: a truth test would decode the map."""
    return found if found is not None else {}


def _metrics_of(data_file: DataFile) -> FileMetrics:
    """The metrics of an entry, without decoding them.

    PyIceberg hands each map out as a mapping that builds its dictionary on first use. The
    maps are passed on as they are: a plan reads the metrics of no file, validation reads
    the bounds of the few delete files a concurrent writer added, and a copy here was a
    fifth of the planning time. A map compares equal to the ``dict`` with the same items.
    """
    return FileMetrics(
        column_sizes=_map_of(data_file.column_sizes),
        value_counts=_map_of(data_file.value_counts),
        null_value_counts=_map_of(data_file.null_value_counts),
        nan_value_counts=_map_of(data_file.nan_value_counts),
        lower_bounds=_map_of(data_file.lower_bounds),
        upper_bounds=_map_of(data_file.upper_bounds),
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


type PartitionPathFn = Callable[[PartitionSpec, tuple[Any, ...], Record], str]
"""Renders the display path of a partition tuple of a spec. A reader passes one that
remembers its answers, because every file of a partition renders the same path."""


def file_ref_from_entry(entry: ManifestEntry, spec: PartitionSpec, path_of: Schema | PartitionPathFn) -> FileRef:
    """Convert a manifest entry whose sequence numbers were already inherited.

    ``path_of`` is the table schema, or a function that renders the partition path.

    An entry that still has no data sequence number could not inherit one (it was not added
    by its manifest, and the manifest is not from a v1 table). Reading that as 0 would make
    every equality delete apply to the file, so it is refused.
    """
    data_file = entry.data_file
    if entry.sequence_number is None:
        raise UntrustedMetadataError(
            f"manifest entry {data_file.file_path} has no data sequence number and cannot inherit one"
        )
    partition = partition_tuple(data_file.partition)
    if isinstance(path_of, Schema):
        rendered = partition_path(spec, path_of, data_file.partition)
    else:
        rendered = path_of(spec, partition, data_file.partition)
    return FileRef(
        path=data_file.file_path,
        content=content_of(data_file),
        spec_id=data_file.spec_id,
        partition=partition,
        partition_path=rendered,
        record_count=data_file.record_count,
        size_bytes=data_file.file_size_in_bytes,
        data_sequence_number=entry.sequence_number,
        file_sequence_number=entry.file_sequence_number,
        added_snapshot_id=entry.snapshot_id,
        equality_ids=tuple(data_file.equality_ids or ()),
        referenced_data_file=_optional_slot(data_file, _REFERENCED_DATA_FILE_SLOT),
        content_offset=_optional_slot(data_file, _CONTENT_OFFSET_SLOT),
        content_size_bytes=_optional_slot(data_file, _CONTENT_SIZE_SLOT),
        file_format=str(data_file.file_format.value),
        metrics=_metrics_of(data_file),
        unpartitioned_spec=spec_is_unpartitioned(spec),
    )


_WRITABLE_CONTENT: Mapping[FileContent, DataFileContent] = {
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


def _file_struct(partition_type: StructType, version: TableVersion) -> StructType:
    """PyIceberg's data_file struct with ``equality_ids`` as the ``list<136: int>`` of the spec.

    The struct this starts from declares a list of long. Iceberg's Java library, and so Spark,
    fails on a manifest that declares that.
    """
    base = data_file_with_partition(partition_type=partition_type, format_version=version)
    return StructType(*(_EQUALITY_IDS if field.field_id == _EQUALITY_IDS.field_id else field for field in base.fields))


def _v2_file_struct(partition_type: StructType) -> StructType:
    """The v2 data_file struct plus the optional v2 field ``referenced_data_file`` (id 143)."""
    base = _file_struct(partition_type, 2)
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

    def prepare_entry(self, entry: ManifestEntry) -> ManifestEntry:
        """Refuse an equality id the declared ``int`` cannot hold. A carried entry can come with one."""
        for field_id in entry.data_file.equality_ids or ():
            if not _INT_MIN <= field_id <= _INT_MAX:
                raise UntrustedMetadataError(f"equality id {field_id} of {entry.data_file.file_path} is not an int")
        return super().prepare_entry(entry)

    def new_writer(self) -> AvroOutputFile[ManifestEntry]:
        partition_type = self._spec.partition_type(self._schema)
        record_struct = _file_struct(partition_type, _RECORD_VERSION)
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


_AVRO_SCHEMA_KEY = "avro.schema"

type EntryReaders = dict[str, tuple[Schema, Any]]
"""Resolved manifest entry readers by the writer schema text of an Avro header. One
``MetadataReader`` owns one, so the manifests it reads share the readers."""


class _ManifestAvroFile(AvroFile[ManifestEntry]):
    """An ``AvroFile`` of manifest entries that resolves its reader once per writer schema.

    ``AvroFile.__enter__`` converts the writer schema of the header and resolves a reader
    against the entry schema for every file. The manifests of a table are written with a
    handful of schemas, and a resolved reader keeps no state of the file it read, so the
    result is kept in ``readers`` by the schema text.
    """

    __slots__ = ("readers",)

    def __init__(self, input_file: BytesInputFile, readers: EntryReaders) -> None:
        super().__init__(
            input_file,
            MANIFEST_ENTRY_SCHEMAS[_RECORD_VERSION],
            read_types=_ENTRY_READ_TYPES,
            read_enums=_ENTRY_READ_ENUMS,
        )
        self.readers = readers

    def __enter__(self) -> _ManifestAvroFile:
        with self.input_file.open() as stream:
            self.decoder = new_decoder(stream.read())
        self.header = self._read_header()
        text = self.header.meta.get(_AVRO_SCHEMA_KEY, "")
        known = self.readers.get(text)
        if known is None:
            schema = self.header.get_schema()
            known = (schema, resolve_reader(schema, self.read_schema or schema, self.read_types, self.read_enums))
            self.readers[text] = known
        self.schema, self.reader = known
        return self


def parse_manifest(
    manifest: ManifestFile, data: bytes, max_entries: int | None = None, readers: EntryReaders | None = None
) -> list[ManifestEntry]:
    """Parse manifest bytes into entries of every status, with inherited fields filled in.

    ``readers`` is shared by a caller that parses many manifests of one table.
    """
    source = BytesInputFile(manifest.manifest_path, data)
    with _ManifestAvroFile(source, readers if readers is not None else {}) as reader:
        entries = counted(reader, max_entries, f"manifest {manifest.manifest_path}")
    return [_inherit(entry, manifest) for entry in entries]


def is_live(entry: ManifestEntry) -> bool:
    return entry.status != ManifestEntryStatus.DELETED


def is_added(entry: ManifestEntry) -> bool:
    return entry.status == ManifestEntryStatus.ADDED


# --- snapshots and metadata --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SnapshotIdentity:
    """Where a new snapshot sits in the table: its id, parent, sequence number and schema."""

    snapshot_id: int
    parent_snapshot_id: int | None
    sequence_number: int
    schema_id: int | None


def new_snapshot(
    identity: SnapshotIdentity, *, timestamp_ms: int, manifest_list: str, operation: str, summary: Mapping[str, str]
) -> Snapshot:
    try:
        parsed = Operation(operation)
    except ValueError as err:
        raise UsageError(f"unknown snapshot operation: {operation!r}") from err
    fields: dict[str, Any] = {
        "snapshot-id": identity.snapshot_id,
        "parent-snapshot-id": identity.parent_snapshot_id,
        "sequence-number": identity.sequence_number,
        "timestamp-ms": timestamp_ms,
        "manifest-list": manifest_list,
        "summary": Summary(parsed, **dict(summary)),
        "schema-id": identity.schema_id,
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


def _snapshot_stamped_by(update: TableUpdate, base: TableMetadata | None, now_ms: int) -> TableUpdate:
    """Give a snapshot that was built without a time (PyIceberg then takes the wall clock)
    the time ``now_ms``, kept later than its parent's as the project's own committer does."""
    if not isinstance(update, AddSnapshotUpdate) or "timestamp_ms" in update.snapshot.model_fields_set:
        return update
    parent_id = update.snapshot.parent_snapshot_id
    parent = base.snapshot_by_id(parent_id) if base is not None and parent_id is not None else None
    stamp = now_ms if parent is None else max(now_ms, parent.timestamp_ms + 1)
    return AddSnapshotUpdate(snapshot=update.snapshot.model_copy(update={"timestamp_ms": stamp}))


def _without_wall_clock(
    staged: TableMetadata, base: TableMetadata | None, updates: Sequence[TableUpdate], now_ms: int
) -> TableMetadata:
    """Replace the times PyIceberg read from the wall clock while it applied ``updates``:
    ``last-updated-ms`` and the snapshot log entry of a commit that added no snapshot."""
    given = {update.snapshot.timestamp_ms for update in updates if isinstance(update, AddSnapshotUpdate)}
    if base is not None and staged == base:
        return staged
    if staged.last_updated_ms in given:
        return staged
    stamp = now_ms if base is None else max(now_ms, base.last_updated_ms)
    kept = len(base.snapshot_log) if base is not None else 0
    log = [
        entry if index < kept or entry.timestamp_ms in given else entry.model_copy(update={"timestamp_ms": stamp})
        for index, entry in enumerate(staged.snapshot_log)
    ]
    return staged.model_copy(update={"last_updated_ms": stamp, "snapshot_log": log})


@dataclass(frozen=True, slots=True)
class Stamps:
    """The sources a catalog takes its times and its identities from in place of the wall
    clock and ``uuid4``. None leaves PyIceberg's own source in place."""

    clock: Clock | None = None
    ids: IdSource | None = None


NO_STAMPS = Stamps()


class _InjectedSqlCatalog(SqlCatalog):
    """A SqlCatalog that takes from ``clock`` and ``ids`` what PyIceberg would otherwise take
    from the wall clock and from ``uuid4`` when it creates a table or commits.

    Times: a snapshot built by PyIceberg's own snapshot producer, the ``last-updated-ms`` of
    a commit that adds no snapshot (and of a new table), and the snapshot log entry of a
    change of ``main`` that adds no snapshot. Identity: the UUID of a new table and the name
    of every metadata file. The snapshot id and the file names of PyIceberg's own snapshot
    producer are chosen before the catalog is called; ``pyiceberg_fast_append`` injects those.
    """

    stamps: Stamps = NO_STAMPS

    @property
    def clock(self) -> Clock | None:
        return self.stamps.clock

    @property
    def ids(self) -> IdSource | None:
        return self.stamps.ids

    def create_table(
        self, identifier: str | Identifier, schema: Schema | pa.Schema, *layout: Any, **named: Any
    ) -> Table:
        """``layout`` and ``named`` are the location, partition spec, sort order and properties
        of PyIceberg's own signature, handed on as they came."""
        if self.clock is None and self.ids is None:
            return super().create_table(identifier, schema, *layout, **named)
        # The plain method writes the first metadata file itself, under a name and with a UUID
        # and a time of its own. A create transaction goes through the commit below instead.
        if self.table_exists(identifier):
            raise TableAlreadyExistsError(f"Table {identifier} already exists")
        staged = self._create_staged_table(identifier, schema, *layout, **named)
        if self.ids is not None:
            staged.metadata = staged.metadata.model_copy(update={"table_uuid": uuid.UUID(self.ids.uuid())})
        return CreateTableTransaction(staged).commit_transaction()

    def _update_and_stage_table(
        self,
        current_table: Table | None,
        table_identifier: Identifier,
        requirements: tuple[TableRequirement, ...],
        updates: tuple[TableUpdate, ...],
    ) -> StagedTable:
        base = current_table.metadata if current_table is not None else None
        now_ms = self.clock.now_ms() if self.clock is not None else None
        if now_ms is not None:
            updates = tuple(_snapshot_stamped_by(update, base, now_ms) for update in updates)
        staged = super()._update_and_stage_table(current_table, table_identifier, requirements, updates)
        if now_ms is not None:
            staged.metadata = _without_wall_clock(staged.metadata, base, updates, now_ms)
        if self.ids is not None and (base is None or staged.metadata != base):
            version = self._parse_metadata_version(current_table.metadata_location) + 1 if current_table else 0
            provider = load_location_provider(staged.metadata.location, staged.metadata.properties)
            name = f"{version:05d}-{self.ids.uuid()}.metadata.json"
            staged.metadata_location = provider.new_metadata_location(name)
        return staged


def sql_catalog(
    name: str, uri: str, warehouse: str, store: ObjectStore, stamps: Stamps = NO_STAMPS, **properties: str
) -> SqlCatalog:
    """A SqlCatalog whose metadata, manifest and data file I/O goes through ``store``.

    The SQL database itself (``uri``) is opened directly by SQLAlchemy. With a clock in
    ``stamps``, every time PyIceberg would take from the wall clock when it commits comes
    from that clock; with ids, so do the table UUID and the metadata file names it would
    draw with ``uuid4``.
    """
    merged: dict[str, Any] = {**properties, "uri": uri, "warehouse": warehouse, **store_io_properties(store)}
    catalog = _InjectedSqlCatalog(name, **merged)
    catalog.stamps = stamps
    return catalog


@dataclass(frozen=True, slots=True)
class AppendIdentity:
    """What PyIceberg's snapshot producer would draw at random: the snapshot id, and the UUID
    in the names of its manifest, manifest list and data files."""

    snapshot_id: int
    commit_uuid: str


def forget_cached_manifests() -> None:
    """Empty PyIceberg's cache of manifest-list rows.

    PyIceberg keeps the rows of the manifest lists it has read (path, length, counts of one
    manifest) in one cache for the whole process, keyed by the manifest path alone, and
    hands the kept row out in place of the one it has just read. That is sound while one
    path means one file. Two warehouses that use the same locations (model-tier worlds,
    docs/adr/0097) would be given each other's rows, so whoever lets PyIceberg read the
    manifests of such a warehouse calls this first. The manifest list is read again either
    way, so nothing is read twice because of it.
    """
    clear_manifest_cache()


def pyiceberg_fast_append(
    table: Table,
    identity: AppendIdentity,
    content: pa.Table | Sequence[DataFile],
    properties: Mapping[str, str],
    branch: str = MAIN_BRANCH,
) -> None:
    """Append through PyIceberg's own snapshot producer with a chosen identity.

    Rows (an Arrow table) are written as data files by PyIceberg's writer; data files are
    added as they are, their paths unopened. The time of the snapshot is the catalog's concern.
    """
    chosen = uuid.UUID(identity.commit_uuid)
    forget_cached_manifests()
    transaction = table.transaction()
    with transaction.update_snapshot(snapshot_properties=dict(properties), branch=branch).fast_append() as producer:
        producer.commit_uuid = chosen
        producer._snapshot_id = identity.snapshot_id
        data_files: Iterable[DataFile] = content if not isinstance(content, pa.Table) else ()
        if isinstance(content, pa.Table) and content.num_rows > 0:
            data_files = _dataframe_to_data_files(
                table_metadata=transaction.table_metadata, df=content, io=table.io, write_uuid=chosen
            )
        for data_file in data_files:
            producer.append_data_file(data_file)
    transaction.commit_transaction()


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


def _probe_shared_entry_reader() -> str:
    store = InMemoryStore()
    first = _probe_write_manifest(store, "s1.avro", MANIFEST_CONTENT_DATA, 4)
    second = _probe_write_manifest(store, "s2.avro", MANIFEST_CONTENT_DELETES, None)
    readers: EntryReaders = {}
    for manifest in (first, second, first):
        data = store.get(manifest.manifest_path)
        shared = [repr(entry) for entry in parse_manifest(manifest, data, readers=readers)]
        if shared != [repr(entry) for entry in parse_manifest(manifest, data)]:
            raise EnvironmentProblemError("a shared Avro reader decoded a manifest differently from a fresh one")
    if not 1 <= len(readers) <= 2:
        raise EnvironmentProblemError("the Avro readers were not kept by writer schema")
    return f"three manifests decoded with {len(readers)} resolved reader(s), same entries as with fresh readers"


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
        SnapshotIdentity(7, None, next_sequence_number(metadata), 0),
        timestamp_ms=1,
        manifest_list=f"{_PROBE_ROOT}/metadata/snap.avro",
        operation="append",
        summary={"tidewater.attempt-id": "probe"},
    )
    updated = update_table_metadata(metadata, (AddSnapshotUpdate(snapshot=snapshot),))
    found = updated.snapshot_by_id(7)
    if found is None or summary_properties(found).get("tidewater.attempt-id") != "probe":
        raise EnvironmentProblemError("snapshot summary property did not survive a metadata update")
    stale = new_snapshot(
        SnapshotIdentity(8, 7, 1, 0),
        timestamp_ms=2,
        manifest_list=f"{_PROBE_ROOT}/metadata/snap2.avro",
        operation="append",
        summary={},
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


def _probe_injected_catalog_run() -> list[object]:
    """Create a table, append through PyIceberg's producer, tag: everything PyIceberg would
    stamp or draw, as it ends up in the catalog."""
    clock, ids = ManualClock(start_ms=5_000), SeededIds(7)
    store = InMemoryStore()
    catalog = sql_catalog("probe-injected", "sqlite:///:memory:", "mem://probe/warehouse", store, Stamps(clock, ids))
    catalog.create_namespace("probe")
    table = catalog.create_table("probe.t", _PROBE_SCHEMA, properties={"format-version": "2"})
    seen: list[object] = [table.metadata.last_updated_ms, str(table.metadata.table_uuid), table.metadata_location]
    clock.advance(1_000)
    rows = pa.table({"k": [1], "v": ["a"]}, schema=arrow_schema(table.schema()))
    pyiceberg_fast_append(table, AppendIdentity(ids.snapshot_id(), ids.uuid()), rows, {})
    appended = catalog.load_table("probe.t")
    snapshot = appended.metadata.snapshots[-1]
    seen += [snapshot.snapshot_id, snapshot.timestamp_ms, appended.metadata.last_updated_ms]
    clock.advance(1_000)
    appended.manage_snapshots().create_tag(snapshot.snapshot_id, "probe").commit()
    tagged = catalog.load_table("probe.t")
    seen += [tagged.metadata.last_updated_ms, tagged.metadata_location]
    return [*seen, sorted(info.path for info in store.list("mem://probe/"))]


def _probe_injected_catalog() -> str:
    untimed: dict[str, Any] = {"snapshot-id": 1, "manifest-list": f"{_PROBE_ROOT}/metadata/snap.avro"}
    if "timestamp_ms" in Snapshot(**untimed).model_fields_set:
        raise EnvironmentProblemError("a snapshot built without a time reports the time as given")
    first, second = _probe_injected_catalog_run(), _probe_injected_catalog_run()
    if first != second:
        raise EnvironmentProblemError(f"two runs through an injected catalog differ: {first} and {second}")
    times = [first[0], first[4], first[5], first[6]]
    if times != [5_000, 6_000, 6_000, 7_000]:
        raise EnvironmentProblemError(f"times written through an injected catalog: {times}")
    return "an injected SqlCatalog takes times, ids, UUIDs and file names from the clock and the id source"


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


def _v3_writers() -> dict[str, Callable[[], object]]:
    """The PyIceberg calls a rewrite of a format v3 table needs, by the name of the API."""
    output = StoreFileIO(InMemoryStore()).new_output(f"{_PROBE_ROOT}/metadata/v3.avro")
    metadata = new_table_metadata(
        _PROBE_SCHEMA, UNPARTITIONED_PARTITION_SPEC, UNSORTED_SORT_ORDER, _PROBE_ROOT, {"format-version": "3"}
    )
    return {
        "manifest.write_manifest": lambda: write_manifest(
            3, UNPARTITIONED_PARTITION_SPEC, _PROBE_SCHEMA, output, 1, AVRO_CODEC
        ),
        "manifest.write_manifest_list": lambda: pyiceberg_write_manifest_list(3, output, 1, None, 1, AVRO_CODEC),
        "table.metadata.TableMetadataV3.model_dump_json": metadata.model_dump_json,
    }


def _probe_v3_writers_absent() -> str:
    """Compaction of format v3 is refused because these calls refuse it (docs/adr/0132). The
    probe fails once one of them works, so that the refusal is decided again."""
    writers = _v3_writers()
    for name, write in writers.items():
        try:
            write()
        except (ValueError, NotImplementedError):
            continue
        raise EnvironmentProblemError(f"pyiceberg.{name} now accepts format v3; decide docs/adr/0132 again")
    return f"no format v3 writer in {', '.join(writers)}; rewrites of v3 tables stay refused"


_PROBES: tuple[tuple[str, Callable[[], str]], ...] = (
    ("delete-manifest-writer", _probe_delete_manifest),
    ("explicit-sequence-number", _probe_explicit_sequence),
    ("shared-manifest-entry-reader", _probe_shared_entry_reader),
    ("manifest-list-writer", _probe_manifest_list),
    ("snapshot-construction", _probe_snapshot),
    ("store-backed-catalog", _probe_catalog),
    ("injected-catalog", _probe_injected_catalog),
    ("deletion-vector-reader", _probe_deletion_vector),
    ("parquet-statistics", _probe_parquet_metrics),
    ("format-v3-writers-absent", _probe_v3_writers_absent),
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
