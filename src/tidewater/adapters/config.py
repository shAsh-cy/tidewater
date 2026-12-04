"""Connection settings shared by every adapter. Secrets never leave this object unredacted."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from tidewater.core.errors import UsageError
from tidewater.stack.stack import Endpoints

REDACTED = "***"


def _without_password(uri: str) -> str:
    """Remove a password embedded in a URI (``scheme://user:password@host``)."""
    parts = urlsplit(uri)
    if parts.password is None:
        return uri
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port is not None else ""
    return urlunsplit(
        (parts.scheme, f"{parts.username}:{REDACTED}@{host}{port}", parts.path, parts.query, parts.fragment)
    )


@dataclass(frozen=True, slots=True)
class CatalogConfig:
    """How to reach one catalog and its object store.

    ``kind`` is ``rest`` (Iceberg REST catalog; ``uri`` is its base URL and ``warehouse``
    its warehouse name) or ``sql`` (PyIceberg SqlCatalog; ``uri`` is the database URL and
    ``warehouse`` the warehouse location). The S3 fields are empty for local-file tables.
    ``catalog_name`` is the name PyIceberg registers the catalog under; a SqlCatalog stores
    it with every table, so all clients of one SQL catalog must use the same name.
    """

    kind: Literal["rest", "sql"]
    uri: str
    warehouse: str
    s3_endpoint: str = ""
    s3_access_key_id: str = field(default="", repr=False)
    s3_secret_access_key: str = field(default="", repr=False)
    s3_region: str = "us-east-1"
    s3_path_style: bool = True
    catalog_name: str = "tidewater"

    def __post_init__(self) -> None:
        if self.kind not in ("rest", "sql"):
            raise UsageError(f"unknown catalog kind {self.kind!r}")

    @staticmethod
    def for_stack(endpoints: Endpoints, warehouse: str) -> CatalogConfig:
        """Settings for one client of the local stack, through that client's proxy listeners."""
        return CatalogConfig(
            kind="rest",
            uri=endpoints.catalog_uri,
            warehouse=warehouse,
            s3_endpoint=endpoints.s3_endpoint,
            s3_access_key_id=endpoints.access_key_id,
            s3_secret_access_key=endpoints.secret_access_key,
            s3_region=endpoints.region,
        )

    @property
    def uses_s3(self) -> bool:
        return bool(self.s3_endpoint)

    def pyiceberg_properties(self) -> dict[str, str]:
        """Properties for ``pyiceberg.catalog.load_catalog``. Contains the secret key."""
        properties = {"type": self.kind, "uri": self.uri, "warehouse": self.warehouse}
        if self.uses_s3:
            properties.update(
                {
                    "s3.endpoint": self.s3_endpoint,
                    "s3.access-key-id": self.s3_access_key_id,
                    "s3.secret-access-key": self.s3_secret_access_key,
                    "s3.region": self.s3_region,
                    "s3.path-style-access": "true" if self.s3_path_style else "false",
                }
            )
        return properties

    def secrets(self) -> tuple[str, ...]:
        """Values that must never appear in logs, plans, reports or captured output."""
        return tuple(value for value in (self.s3_secret_access_key, self.s3_access_key_id) if value)

    def redacted(self) -> dict[str, object]:
        """The settings in a form that is safe to log."""
        return {
            "kind": self.kind,
            "uri": _without_password(self.uri),
            "warehouse": self.warehouse,
            "s3_endpoint": self.s3_endpoint,
            "s3_access_key_id": REDACTED if self.s3_access_key_id else "",
            "s3_secret_access_key": REDACTED if self.s3_secret_access_key else "",
            "s3_region": self.s3_region,
            "s3_path_style": self.s3_path_style,
            "catalog_name": self.catalog_name,
        }
