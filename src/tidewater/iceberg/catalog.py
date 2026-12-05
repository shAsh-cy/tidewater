"""The core Catalog protocol over a PyIceberg catalog.

``commit`` classifies every failure of the catalog call as either a definite conflict
(CommitConflictError: the catalog rejected the commit, nothing changed) or an ambiguous
outcome (AmbiguousCommitError: the commit may have been applied). A failure it cannot place
is ambiguous.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

import requests.exceptions
import sqlalchemy.exc
from pyiceberg.catalog import Catalog as IcebergCatalog
from pyiceberg.exceptions import (
    CommitFailedException,
    CommitStateUnknownException,
    NoSuchTableError,
    ServerError,
    ServiceUnavailableError,
)
from pyiceberg.table import Table
from pyiceberg.table.update import TableRequirement, TableUpdate

from tidewater.core.errors import (
    AmbiguousCommitError,
    CommitConflictError,
    StoreError,
    UntrustedMetadataError,
    UsageError,
)
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.iceberg import compat

_AMBIGUOUS_ERRORS: tuple[type[Exception], ...] = (
    CommitStateUnknownException,
    ServerError,
    ServiceUnavailableError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    sqlalchemy.exc.OperationalError,
    sqlalchemy.exc.DBAPIError,
    ConnectionError,
    TimeoutError,
    StoreError,
)
"""Failures after which the commit may or may not have been applied.

A store error counts: a catalog may write the new metadata file before or after it swaps
the pointer, so a failed write does not prove the swap did not happen.
"""


_MISSING_SNAPSHOT = re.compile(r"^Snapshot with snapshot id \d+ does not exist")


def is_missing_snapshot_error(error: Exception) -> bool:
    """True for the error PyIceberg raises when an update removes a snapshot that is already gone.

    The update is applied to the current metadata before the pointer is swapped, so nothing
    changed: a definite conflict (another process expired the same snapshot).
    """
    return isinstance(error, ValueError) and _MISSING_SNAPSHOT.match(str(error)) is not None


class PyIcebergCatalog:
    """Loads and commits tables through a PyIceberg catalog.

    ``store`` is the ObjectStore the catalog's table I/O was built on (see
    ``compat.sql_catalog`` and ``compat.store_io_properties``); it is kept so that callers
    that receive this facade can reach the same store.
    """

    def __init__(self, catalog: IcebergCatalog, store: ObjectStore) -> None:
        self._catalog = catalog
        self._store = store
        self._tables: dict[str, Table] = {}

    @property
    def store(self) -> ObjectStore:
        return self._store

    def pyiceberg_table(self, identifier: str) -> Table:
        """The PyIceberg table, for writers that use PyIceberg's own appends."""
        try:
            table = self._catalog.load_table(identifier)
        except NoSuchTableError as err:
            raise UsageError(f"no such table: {identifier}") from err
        except ValueError as err:
            # PyIceberg reports metadata it cannot parse or accept as a plain ValueError.
            raise UntrustedMetadataError(f"{identifier}: the table metadata cannot be loaded: {err}") from err
        self._tables[identifier] = table
        return table

    def load(self, identifier: str) -> TableState:
        table = self.pyiceberg_table(identifier)
        return TableState(identifier=identifier, metadata=table.metadata, metadata_location=table.metadata_location)

    def commit(
        self,
        identifier: str,
        requirements: Sequence[TableRequirement],
        updates: Sequence[TableUpdate],
    ) -> TableState:
        # commit_table only uses the table's name; the catalog checks requirements on fresh state.
        table = self._tables.get(identifier) or self.pyiceberg_table(identifier)
        try:
            response = self._catalog.commit_table(table, tuple(requirements), tuple(updates))
        except CommitFailedException as err:
            raise CommitConflictError(f"{identifier}: {err}") from err
        except _AMBIGUOUS_ERRORS as err:
            raise AmbiguousCommitError(f"{identifier}: {type(err).__name__}: {err}") from err
        except ValueError as err:
            if compat.is_stale_sequence_error(err) or is_missing_snapshot_error(err):
                raise CommitConflictError(f"{identifier}: {err}") from err
            # Any other ValueError can come from before the swap or from reading the answer.
            raise AmbiguousCommitError(f"{identifier}: {type(err).__name__}: {err}") from err
        return TableState(
            identifier=identifier, metadata=response.metadata, metadata_location=response.metadata_location
        )

    def table_locations(self) -> Mapping[str, str]:
        locations: dict[str, str] = {}
        for namespace in self._namespaces():
            for table_identifier in self._catalog.list_tables(namespace):
                name = ".".join(table_identifier)
                locations[name] = self._catalog.load_table(table_identifier).metadata.location
        return locations

    def _namespaces(self) -> list[tuple[str, ...]]:
        found: list[tuple[str, ...]] = []
        pending = list(self._catalog.list_namespaces())
        while pending:
            namespace = pending.pop()
            if namespace in found:
                continue
            found.append(namespace)
            pending.extend(child for child in self._catalog.list_namespaces(namespace) if len(child) > len(namespace))
        return sorted(found)
