"""Format v3 fixtures for the engine tests.

PyIceberg 0.12.0 can neither write v3 manifests nor serialize v3 metadata, so a v3 table
lives in a small in-memory catalog and its manifests are written here from PyIceberg's v3
schemas. Tidewater itself never writes v3 manifests (docs/adr/0005).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pyiceberg.table.update import (
    TableRequirement,
    TableUpdate,
    update_table_metadata,
)

from tests.engine.support import Env
from tests.support.tables import SCHEMA, Row, arrow_rows
from tests.support.v3 import V3Commit, empty_v3_state, v3_snapshot_state
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import FileRef
from tidewater.iceberg.datafile import write_data_file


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
        location = self.state.metadata.location
        ref = write_data_file(self.store, f"{location}/data/{name}.parquet", SCHEMA, [arrow_rows(rows)])
        commit = V3Commit(
            env.writer_ids.snapshot_id(),
            env.clock.now_ms(),
            lambda _label: f"{name}-m0.avro",
            {"total-data-files": "1"},
        )
        self.state = v3_snapshot_state(self.store, self.state, commit, [ref], [])
        return ref


def v3_catalog(env: Env, identifier: str = "db.v3") -> MemoryCatalog:
    return MemoryCatalog(env.store, empty_v3_state(f"file://{env.root}/warehouse/db/v3", identifier))
