"""DuckDB sessions for the writer and reader adapters, and safe SQL text building.

DuckDB cannot bind identifiers or the arguments of ``CREATE SECRET`` and ``ATTACH`` as
parameters, so those statements are built as text. Every identifier goes through
``quote_identifier`` and every value through ``sql_literal``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Protocol

import duckdb

from tidewater.adapters.config import CatalogConfig
from tidewater.core.errors import EnvironmentProblemError, UsageError

CATALOG_ALIAS = "ice"
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXTENSIONS: tuple[str, ...] = ("httpfs", "iceberg")


class DuckConnection(Protocol):
    """The part of ``duckdb.DuckDBPyConnection`` the adapters use."""

    def execute(self, query: str) -> Any: ...

    def sql(self, query: str) -> Any: ...

    def register(self, _name: str, _value: object, /) -> Any: ...

    def unregister(self, _name: str, /) -> Any: ...

    def close(self) -> None: ...


def quote_identifier(name: str) -> str:
    """Quote a column, schema or table name after checking it is a plain identifier."""
    if not _IDENTIFIER.fullmatch(name):
        raise UsageError(f"not a plain SQL identifier: {name!r}")
    return f'"{name}"'


def sql_literal(value: str) -> str:
    """A single-quoted SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def qualified_table(table: str, alias: str = CATALOG_ALIAS) -> str:
    """``namespace.table`` as a quoted three-part name under the attached catalog."""
    parts = table.split(".")
    if len(parts) < 2:
        raise UsageError(f"table identifier must be namespace.table, got {table!r}")
    return ".".join([alias, *(quote_identifier(part) for part in parts)])


def _secret_statement(config: CatalogConfig) -> str:
    scheme, _, authority = config.s3_endpoint.partition("://")
    options = {
        "KEY_ID": sql_literal(config.s3_access_key_id),
        "SECRET": sql_literal(config.s3_secret_access_key),
        "ENDPOINT": sql_literal(authority.rstrip("/")),
        "URL_STYLE": sql_literal("path" if config.s3_path_style else "vhost"),
        "USE_SSL": "true" if scheme == "https" else "false",
        "REGION": sql_literal(config.s3_region),
    }
    body = ", ".join(f"{key} {value}" for key, value in options.items())
    return f"CREATE OR REPLACE SECRET tidewater_s3 (TYPE s3, {body})"


def _attach_statement(config: CatalogConfig, alias: str) -> str:
    return (
        f"ATTACH {sql_literal(config.warehouse)} AS {alias} (TYPE iceberg, ENDPOINT {sql_literal(config.uri)}, "
        "AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
    )


def _connect(extensions: Sequence[str], *, install: bool = False) -> duckdb.DuckDBPyConnection:
    """An in-memory connection with ``extensions`` loaded, and downloaded first with ``install``."""
    connection = duckdb.connect()
    try:
        for extension in extensions:
            if install:
                connection.execute(f"INSTALL {extension}")
            connection.execute(f"LOAD {extension}")
    except duckdb.Error as exc:
        connection.close()
        hint = "; ".join(f"INSTALL {extension}" for extension in extensions)
        raise EnvironmentProblemError(
            f"DuckDB extensions are not available (run {hint}; once in DuckDB): {exc}"
        ) from exc
    return connection


def open_local_session() -> DuckConnection:
    """An in-memory DuckDB connection that reads Iceberg tables from local files only."""
    session: DuckConnection = _connect(("iceberg",))
    return session


def open_session(config: CatalogConfig, *, attach: bool, install_extensions: bool = False) -> DuckConnection:
    """Open an in-memory DuckDB connection ready to read or write Iceberg tables.

    Loads the ``httpfs`` and ``iceberg`` extensions, creates the S3 secret when the config
    has an S3 endpoint, and with ``attach`` attaches the REST catalog as ``ice``.
    Extensions are only loaded, never downloaded, unless ``install_extensions`` is true.
    """
    if attach and config.kind != "rest":
        raise UsageError("DuckDB can attach only a REST catalog")
    connection = _connect(_EXTENSIONS, install=install_extensions)
    if config.uses_s3:
        connection.execute(_secret_statement(config))
    if attach:
        connection.execute(_attach_statement(config, CATALOG_ALIAS))
    session: DuckConnection = connection
    return session
