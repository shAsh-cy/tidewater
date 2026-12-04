from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest
from pyiceberg.catalog import Catalog, load_catalog

from tidewater.adapters.config import CatalogConfig
from tidewater.core.protocols import TableState


def rows(start: int, stop: int, tag: str = "a") -> pa.Table:
    """Rows with keys ``start`` to ``stop - 1``."""
    keys = list(range(start, stop))
    return pa.table({"k": pa.array(keys, pa.int64()), "s": pa.array([f"{tag}{key}" for key in keys], pa.string())})


def sorted_rows(table: pa.Table) -> list[dict[str, object]]:
    ordered: list[dict[str, object]] = table.sort_by("k").to_pylist()
    return ordered


def duckdb_iceberg_installed() -> bool:
    """True when the iceberg extension is already on this machine (it is never downloaded here)."""
    connection = duckdb.connect()
    try:
        connection.execute("LOAD iceberg")
    except duckdb.Error:
        return False
    finally:
        connection.close()
    return True


needs_duckdb_iceberg = pytest.mark.skipif(
    not duckdb_iceberg_installed(), reason="DuckDB iceberg extension is not installed locally"
)


@dataclass(frozen=True)
class Local:
    """A SqlCatalog on SQLite with local files, as in the model tier."""

    config: CatalogConfig
    catalog: Catalog

    def create(self, name: str, data: pa.Table | None = None, *, format_version: int = 2) -> str:
        identifier = f"ns.{name}"
        table = self.catalog.create_table(
            identifier, schema=rows(0, 1).schema, properties={"format-version": str(format_version)}
        )
        if data is not None:
            table.append(data)
        return identifier

    def state(self, identifier: str) -> TableState:
        table = self.catalog.load_table(identifier)
        return TableState(identifier, table.metadata, table.metadata_location)

    def snapshot_ids(self, identifier: str) -> list[int]:
        return [s.snapshot_id for s in self.catalog.load_table(identifier).metadata.snapshots]


@pytest.fixture
def local(tmp_path: Path) -> Local:
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    config = CatalogConfig(kind="sql", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{warehouse}")
    catalog = load_catalog(config.catalog_name, **config.pyiceberg_properties())
    catalog.create_namespace("ns")
    return Local(config, catalog)
