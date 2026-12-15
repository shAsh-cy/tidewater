"""Test-only writers for format v3 fixtures: a Puffin file with deletion vectors and v3 manifests.

Tidewater itself never writes v3 (docs/adr/0005). PyIceberg 0.12.0 cannot write v3 manifests
either, so the fixtures are built here from PyIceberg's v3 schemas.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from pyiceberg.avro.file import AvroOutputFile
from pyiceberg.manifest import (
    MANIFEST_LIST_FILE_SCHEMAS,
    DataFile,
    DataFileContent,
    FileFormat,
    ManifestContent,
    ManifestEntry,
    ManifestEntryStatus,
    ManifestFile,
    ManifestWriterV2,
)
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC
from pyiceberg.table.metadata import TableMetadataV3, new_table_metadata
from pyiceberg.table.sorting import UNSORTED_SORT_ORDER
from pyiceberg.table.update import AddSnapshotUpdate, SetSnapshotRefUpdate, update_table_metadata
from pyiceberg.typedef import Record, TableVersion

from tests.support.env import Env
from tests.support.tables import SCHEMA
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import FileContent, FileRef
from tidewater.iceberg import compat
from tidewater.store.fileio import StoreFileIO

PUFFIN_MAGIC = b"PFA1"


def write_puffin(store: ObjectStore, path: str, vectors: Mapping[str, Sequence[int]]) -> dict[str, tuple[int, int]]:
    """Write one Puffin file with a deletion vector per data file. Returns blob (offset, length)."""
    body = bytearray(PUFFIN_MAGIC)
    blobs = []
    placed: dict[str, tuple[int, int]] = {}
    for data_path, positions in vectors.items():
        blob = compat.encode_deletion_vector(positions)
        placed[data_path] = (len(body), len(blob))
        blobs.append(
            {
                "type": "deletion-vector-v1",
                "fields": [2147483645],
                "snapshot-id": -1,
                "sequence-number": -1,
                "offset": len(body),
                "length": len(blob),
                "properties": {"referenced-data-file": data_path, "cardinality": str(len(set(positions)))},
            }
        )
        body += blob
    footer = json.dumps({"blobs": blobs, "properties": {}}).encode()
    body += PUFFIN_MAGIC + footer + len(footer).to_bytes(4, "little") + bytes(4) + PUFFIN_MAGIC
    store.put(path, bytes(body))
    return placed


class _V3ManifestWriter(ManifestWriterV2):
    def __init__(self, content: ManifestContent, *args: object) -> None:
        super().__init__(*args)  # type: ignore[arg-type]  # test fixture forwards the parent's arguments
        self._fixture_content = content

    def content(self) -> ManifestContent:
        return self._fixture_content

    @property
    def version(self) -> TableVersion:
        return 3

    @property
    def _meta(self) -> dict[str, str]:
        label = "deletes" if self._fixture_content == ManifestContent.DELETES else "data"
        return {**super()._meta, "content": label}

    def new_writer(self) -> AvroOutputFile[ManifestEntry]:
        return AvroOutputFile[ManifestEntry](
            output_file=self._output_file,
            file_schema=self._with_partition(3),
            record_schema=self._with_partition(3),
            schema_name="manifest_entry",
            metadata=self._meta,
        )


def _v3_data_file(ref: FileRef) -> DataFile:
    is_data = ref.is_data
    data_file = DataFile.from_args(
        _table_format_version=3,
        content=DataFileContent.DATA if is_data else DataFileContent.POSITION_DELETES,
        file_path=ref.path,
        file_format=FileFormat(ref.file_format),
        partition=Record(*ref.partition),
        record_count=ref.record_count,
        file_size_in_bytes=ref.size_bytes,
        referenced_data_file=ref.referenced_data_file,
        content_offset=ref.content_offset,
        content_size_in_bytes=ref.content_size_bytes,
    )
    data_file.spec_id = ref.spec_id
    return data_file


def empty_v3_state(location: str, identifier: str = "db.v3") -> TableState:
    """A format v3 table that exists only in memory: PyIceberg 0.12.0 cannot serialize v3 metadata."""
    metadata = new_table_metadata(
        schema=SCHEMA,
        partition_spec=UNPARTITIONED_PARTITION_SPEC,
        sort_order=UNSORTED_SORT_ORDER,
        location=location,
        properties={"format-version": "3"},
    )
    return TableState(
        identifier=identifier, metadata=metadata, metadata_location=f"{location}/metadata/v0.metadata.json"
    )


@dataclass(frozen=True)
class V3Commit:
    """What a fixture snapshot is made of besides its files. ``manifest_name`` is asked once
    per manifest, with ``"d"`` for the data manifest and ``"x"`` for the delete manifest."""

    snapshot_id: int
    timestamp_ms: int
    manifest_name: Callable[[str], str]
    summary: Mapping[str, str] = field(default_factory=dict)


def _write_v3_manifest(
    file_io: StoreFileIO, metadata: TableMetadataV3, commit: V3Commit, content: ManifestContent, refs: Sequence[FileRef]
) -> ManifestFile:
    label = "x" if content == ManifestContent.DELETES else "d"
    output = file_io.new_output(f"{metadata.location}/metadata/{commit.manifest_name(label)}")
    spec, schema = metadata.spec(), metadata.schema()
    with _V3ManifestWriter(content, spec, schema, output, commit.snapshot_id, "deflate") as writer:
        for ref in refs:
            writer.add_entry(
                ManifestEntry.from_args(
                    status=ManifestEntryStatus.ADDED,
                    snapshot_id=commit.snapshot_id,
                    sequence_number=None,
                    file_sequence_number=None,
                    data_file=_v3_data_file(ref),
                )
            )
    manifest = writer.to_manifest_file()
    manifest.sequence_number = metadata.last_sequence_number + 1
    manifest.min_sequence_number = metadata.last_sequence_number + 1
    return manifest


def v3_snapshot_state(
    store: ObjectStore, state: TableState, commit: V3Commit, data: Sequence[FileRef], deletes: Sequence[FileRef]
) -> TableState:
    """Write one v3 snapshot holding exactly the given files (all ADDED) and return the new state."""
    metadata = state.metadata
    assert isinstance(metadata, TableMetadataV3)
    file_io = StoreFileIO(store)
    snapshot_id = commit.snapshot_id
    sequence_number = metadata.last_sequence_number + 1
    manifests = [
        _write_v3_manifest(file_io, metadata, commit, content, refs)
        for content, refs in ((ManifestContent.DATA, data), (ManifestContent.DELETES, deletes))
        if refs
    ]
    list_location = f"{metadata.location}/metadata/snap-{snapshot_id}.avro"
    with AvroOutputFile[ManifestFile](
        output_file=file_io.new_output(list_location),
        file_schema=MANIFEST_LIST_FILE_SCHEMAS[3],
        record_schema=MANIFEST_LIST_FILE_SCHEMAS[2],
        schema_name="manifest_file",
        metadata={"snapshot-id": str(snapshot_id), "sequence-number": str(sequence_number), "format-version": "3"},
    ) as list_writer:
        list_writer.write_block(manifests)
    identity = compat.SnapshotIdentity(
        snapshot_id, metadata.current_snapshot_id, sequence_number, metadata.current_schema_id
    )
    snapshot = compat.new_snapshot(
        identity,
        timestamp_ms=commit.timestamp_ms,
        manifest_list=list_location,
        operation="append",
        summary=dict(commit.summary),
    ).model_copy(
        update={"first_row_id": metadata.next_row_id or 0, "added_rows": sum(ref.record_count for ref in data)}
    )
    updated = update_table_metadata(
        metadata,
        (
            AddSnapshotUpdate(snapshot=snapshot),
            SetSnapshotRefUpdate.model_validate({"ref-name": "main", "type": "branch", "snapshot-id": snapshot_id}),
        ),
    )
    return TableState(identifier=state.identifier, metadata=updated, metadata_location=state.metadata_location)


def add_v3_snapshot(env: Env, state: TableState, data: Sequence[FileRef], deletes: Sequence[FileRef]) -> TableState:
    """Add one v3 snapshot with ids from the environment and return the new state."""
    commit = V3Commit(env.ids.snapshot_id(), env.clock.now_ms(), lambda label: f"{env.ids.uuid()}-{label}.avro")
    return v3_snapshot_state(env.store, state, commit, data, deletes)


def deletion_vector_ref(env: Env, puffin_path: str, data_file: FileRef, placed: tuple[int, int], count: int) -> FileRef:
    return FileRef(
        path=puffin_path,
        content=FileContent.DELETION_VECTOR,
        spec_id=data_file.spec_id,
        partition=data_file.partition,
        partition_path=data_file.partition_path,
        record_count=count,
        size_bytes=env.store.head(puffin_path).size_bytes,
        data_sequence_number=-1,
        referenced_data_file=data_file.path,
        content_offset=placed[0],
        content_size_bytes=placed[1],
        file_format="PUFFIN",
    )
