"""Building the engine's collaborators from PyIceberg's standard catalog configuration.

This is the edge: the only place of the command line that constructs stores, clocks and
catalogs. Configuration comes from ``~/.pyiceberg.yaml`` and ``PYICEBERG_CATALOG__*``
environment variables, exactly as PyIceberg reads them.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypedDict, Unpack

from pyiceberg.catalog import load_catalog
from pyiceberg.utils.config import Config

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.protocols import ObjectStore
from tidewater.engine.audit import AuditLog, FileAuditLog
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.priced_cost import PricedCostPredictor
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.meter.null import NullMeter
from tidewater.store.clock import SystemClock, SystemIds
from tidewater.store.local import LocalStore
from tidewater.store.s3 import S3Store

DEFAULT_CATALOG = "default"
_S3_REQUIRED = ("s3.endpoint", "s3.access-key-id", "s3.secret-access-key")


def catalog_properties(name: str) -> dict[str, str]:
    """The catalog's properties as PyIceberg resolves them now, from file and environment."""
    found = Config().get_catalog_config(name)
    if not found:
        raise EnvironmentProblemError(
            f"catalog {name!r} is not configured; set it in ~/.pyiceberg.yaml or PYICEBERG_CATALOG__* variables"
        )
    return {str(key): str(value) for key, value in found.items()}


def is_local_warehouse(warehouse: str) -> bool:
    return warehouse.startswith(("file:", "/"))


def build_store(properties: Mapping[str, str]) -> ObjectStore:
    """A LocalStore confined to a ``file:`` warehouse, else an S3Store from the ``s3.*`` properties."""
    warehouse = properties.get("warehouse", "")
    if is_local_warehouse(warehouse):
        return LocalStore(warehouse)
    missing = [key for key in _S3_REQUIRED if not properties.get(key)]
    if missing:
        raise EnvironmentProblemError(f"catalog configuration lacks {', '.join(missing)} for an S3 warehouse")
    return S3Store(
        properties["s3.endpoint"],
        properties["s3.access-key-id"],
        properties["s3.secret-access-key"],
        properties.get("s3.region", "us-east-1"),
        path_style=properties.get("s3.force-virtual-addressing", "false").lower() != "true",
    )


def state_directory() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    return (Path(base) if base else Path.home() / ".local" / "state") / "tidewater"


class ContextSettings(TypedDict, total=False):
    """What a caller of ``system_context`` may set; the rest keeps the default of the context."""

    config: EngineConfig
    audit: AuditLog


def audit_directory() -> Path:
    return state_directory() / "audit"


def system_context(catalog: Any, store: ObjectStore, **settings: Unpack[ContextSettings]) -> EngineContext:
    """The engine context of a run against a real catalog: the system clock and id source,
    no meter, and the cost predictor with price tables. ``catalog`` is a PyIceberg catalog."""
    return EngineContext(
        catalog=PyIcebergCatalog(catalog, store),
        store=store,
        clock=SystemClock(),
        ids=SystemIds(),
        meter=NullMeter(),
        cost=PricedCostPredictor(),
        **settings,
    )


@contextmanager
def open_context(catalog_name: str, config: EngineConfig | None = None) -> Iterator[EngineContext]:
    """The engine context for one command. The catalog connection is closed on the way out."""
    properties = catalog_properties(catalog_name)
    store = build_store(properties)
    merged: dict[str, Any] = {**properties, **compat.store_io_properties(store)}
    try:
        catalog = load_catalog(catalog_name, **merged)
    except (ValueError, ImportError, OSError) as err:
        raise EnvironmentProblemError(f"cannot load catalog {catalog_name!r}: {type(err).__name__}: {err}") from err
    ctx = system_context(
        catalog, store, config=config if config is not None else EngineConfig(), audit=FileAuditLog(audit_directory())
    )
    try:
        yield ctx
    finally:
        catalog.close()


def table_identifier(text: str) -> str:
    """``namespace.table`` as given on the command line."""
    if "." not in text.strip("."):
        raise UsageError(f"table must be given as namespace.table, got {text!r}")
    return text
