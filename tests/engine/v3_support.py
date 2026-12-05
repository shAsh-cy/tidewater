"""Format v3 fixtures for the engine tests.

PyIceberg 0.12.0 can neither write v3 manifests nor serialize v3 metadata, so a v3 table
lives in a small in-memory catalog and its manifests are written here from PyIceberg's v3
schemas. Tidewater itself never writes v3 manifests (docs/adr/0005).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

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
from pyiceberg.table.update import (
    AddSnapshotUpdate,
    SetSnapshotRefUpdate,
    TableRequirement,
    TableUpdate,
    update_table_metadata,
)
from pyiceberg.typedef import Record, TableVersion

from tests.engine.support import SCHEMA, Env, Row, arrow_rows
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import FileRef
from tidewater.iceberg import compat
from tidewater.iceberg.datafile import write_data_file
from tidewater.store.fileio import StoreFileIO


class _V3ManifestWriter(ManifestWriterV2):
    @property
    def version(self) -> TableVersion:
        return 3

    def content(self) -> ManifestContent:
        return ManifestContent.DATA

    @property
    def _meta(self) -> dict[str, str]:
        return {**super()._meta, "content": "data"}

    def new_writer(self) -> AvroOutputFile[ManifestEntry]:
        return AvroOutputFile[ManifestEntry](
            output_file=self._output_file,
            file_schema=self._with_partition(3),
            record_schema=self._with_partition(3),
            schema_name="manifest_entry",
            metadata=self._meta,
        )


def _v3_data_file(ref: FileRef) -> DataFile:
    data_file = DataFile.from_args(
        _table_format_version=3,
        content=DataFileContent.DATA,
        file_path=ref.path,
        file_format=FileFormat(ref.file_format),
        partition=Record(*ref.partition),
        record_count=ref.record_count,
        file_size_in_bytes=ref.size_bytes,
    )
    data_file.spec_id = ref.spec_id
    return data_file


@dataclass
class MemoryCatalog:
    """A Catalog that keeps one table's metadata in memory and stores a marker per version."""

    store: ObjectStore
    state: TableState
    version: int = 0

    def __post_init__(self) -> None:
        self.store.put(self.state.metadata_location, b"{}")

    def load(self, identifier: str) -> TableState:
        assert identifier == self.state.identifier
        return self.state

    def commit(
        self, identifier: str, requirements: Sequence[TableRequirement], updates: Sequence[TableUpdate]
    ) -> TableState:
        for requirement in requirements:
            requirement.validate(self.state.metadata)
        self.version += 1
        location = f"{self.state.metadata.location}/metadata/v{self.version}.metadata.json"
        self.store.put(location, b"{}")
        # Like a real catalog, record the metadata file this commit replaces in the metadata log.
        metadata = update_table_metadata(
            self.state.metadata, tuple(updates), metadata_location=self.state.metadata_location
        )
        self.state = TableState(identifier=identifier, metadata=metadata, metadata_location=location)
        return self.state

    def table_locations(self) -> Mapping[str, str]:
        return {self.state.identifier: self.state.metadata.location}

    def add_snapshot(self, env: Env, rows: Sequence[Row], name: str) -> FileRef:
        """Write one data file and a v3 snapshot that holds exactly that file."""
        metadata = self.state.metadata
        assert isinstance(metadata, TableMetadataV3)
        ref = write_data_file(
            self.store, f"{metadata.location}/data/{name}.parquet", SCHEMA, 0, (), "", [arrow_rows(rows)]
        )
        file_io = StoreFileIO(self.store)
        snapshot_id = env.writer_ids.snapshot_id()
        sequence_number = metadata.last_sequence_number + 1
        output = file_io.new_output(f"{metadata.location}/metadata/{name}-m0.avro")
        with _V3ManifestWriter(metadata.spec(), metadata.schema(), output, snapshot_id, "deflate") as writer:
            writer.add_entry(
                ManifestEntry.from_args(
                    status=ManifestEntryStatus.ADDED,
                    snapshot_id=snapshot_id,
                    sequence_number=None,
                    file_sequence_number=None,
                    data_file=_v3_data_file(ref),
                )
            )
        manifest: ManifestFile = writer.to_manifest_file()
        manifest.sequence_number = sequence_number
        manifest.min_sequence_number = sequence_number
        list_location = f"{metadata.location}/metadata/snap-{snapshot_id}.avro"
        with AvroOutputFile[ManifestFile](
            output_file=file_io.new_output(list_location),
            file_schema=MANIFEST_LIST_FILE_SCHEMAS[3],
            record_schema=MANIFEST_LIST_FILE_SCHEMAS[2],
            schema_name="manifest_file",
            metadata={"snapshot-id": str(snapshot_id), "sequence-number": str(sequence_number), "format-version": "3"},
        ) as list_writer:
            list_writer.write_block([manifest])
        snapshot = compat.new_snapshot(
            snapshot_id=snapshot_id,
            parent_snapshot_id=metadata.current_snapshot_id,
            sequence_number=sequence_number,
            timestamp_ms=env.clock.now_ms(),
            manifest_list=list_location,
            operation="append",
            summary={"total-data-files": "1"},
            schema_id=metadata.current_schema_id,
        ).model_copy(update={"first_row_id": metadata.next_row_id or 0, "added_rows": ref.record_count})
        updated = update_table_metadata(
            metadata,
            (
                AddSnapshotUpdate(snapshot=snapshot),
                SetSnapshotRefUpdate.model_validate({"ref-name": "main", "type": "branch", "snapshot-id": snapshot_id}),
            ),
        )
        self.state = TableState(self.state.identifier, updated, self.state.metadata_location)
        return ref


def v3_catalog(env: Env, identifier: str = "db.v3") -> MemoryCatalog:
    location = f"file://{env.root}/warehouse/db/v3"
    metadata = new_table_metadata(
        schema=SCHEMA,
        partition_spec=UNPARTITIONED_PARTITION_SPEC,
        sort_order=UNSORTED_SORT_ORDER,
        location=location,
        properties={"format-version": "3"},
    )
    state = TableState(
        identifier=identifier, metadata=metadata, metadata_location=f"{location}/metadata/v0.metadata.json"
    )
    return MemoryCatalog(env.store, state)
