"""Location normalization and the path safety guard (plan section 3.1).

Locations are compared as strings after normalization. Nothing here touches storage, and
nothing resolves ``..``: a location that contains it is refused instead.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from tidewater.core.errors import PathSafetyError

EQUAL_SCHEMES: Mapping[str, str] = {"s3": "s3", "s3a": "s3", "s3n": "s3"}
"""Schemes that name the same storage. Each maps to the form used for comparison."""

_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):(.*)$", re.DOTALL)
_LOCAL_AUTHORITIES = ("", "localhost")


def normalize_location(path: str) -> str:
    """The comparison form of a location.

    ``/x``, ``file:/x`` and ``file:///x`` become ``file:///x``. ``s3a://b/k`` and ``s3n://b/k``
    become ``s3://b/k``. Other schemes are lowercased and kept. A location that is neither an
    absolute local path nor a URI with a scheme raises PathSafetyError.
    """
    match = _SCHEME.match(path)
    if match is None:
        if not path.startswith("/"):
            raise PathSafetyError(f"location is not absolute: {path!r}")
        return "file://" + _collapse_slashes(path)
    scheme = match.group(1).lower()
    rest = match.group(2)
    if scheme == "file":
        return "file://" + _local_path(path, rest)
    if not rest.startswith("//"):
        raise PathSafetyError(f"location has no authority: {path!r}")
    authority, slash, key = rest[2:].partition("/")
    if not authority:
        raise PathSafetyError(f"location has an empty authority: {path!r}")
    return f"{EQUAL_SCHEMES.get(scheme, scheme)}://{authority}{slash}{key}"


def _local_path(original: str, rest: str) -> str:
    if rest.startswith("//"):
        authority, slash, tail = rest[2:].partition("/")
        if authority not in _LOCAL_AUTHORITIES:
            raise PathSafetyError(f"file location with a remote authority: {original!r}")
        rest = slash + tail
    if not rest.startswith("/"):
        raise PathSafetyError(f"file location is not absolute: {original!r}")
    return _collapse_slashes(rest)


def _collapse_slashes(path: str) -> str:
    return re.sub(r"/{2,}", "/", path)


def _split(normalized: str) -> tuple[str, list[str]]:
    """Split a normalized location into ``scheme://authority`` and its path segments."""
    scheme, _sep, rest = normalized.partition("://")
    authority, _slash, key = rest.partition("/")
    return f"{scheme}://{authority}", key.split("/")


def is_inside(location: str, root: str) -> bool:
    """True when normalized ``location`` lies under normalized ``root`` on a segment boundary."""
    trimmed = root.rstrip("/")
    return location.startswith(trimmed + "/") and len(location) > len(trimmed) + 1


class PathGuard:
    """Checks that a location may be read, written or deleted on behalf of one table."""

    def __init__(self, table_location: str) -> None:
        self._root = normalize_location(table_location).rstrip("/")
        self._origin, root_segments = _split(self._root)
        if any(segment in ("..", ".") for segment in root_segments):
            raise PathSafetyError(f"table location contains a relative segment: {table_location!r}")
        if not any(root_segments):
            raise PathSafetyError(f"table location is a storage root: {table_location!r}")

    @property
    def root(self) -> str:
        return self._root

    def check(self, path: str) -> str:
        """Return the normalized location, or raise PathSafetyError."""
        normalized = normalize_location(path)
        origin, segments = _split(normalized)
        if any(segment in ("..", ".") for segment in segments):
            raise PathSafetyError(f"location contains a relative segment: {path!r}")
        if origin != self._origin:
            raise PathSafetyError(f"location {path!r} is on a different authority than the table ({self._origin})")
        if not is_inside(normalized, self._root):
            raise PathSafetyError(f"location {path!r} is outside the table location {self._root}")
        return normalized


def nested_tables(
    table_location: str, other_locations: Mapping[str, str], *, own_identifier: str | None = None
) -> list[str]:
    """Identifiers whose location equals, contains, or lies inside ``table_location``.

    ``other_locations`` maps identifier to location, as ``Catalog.table_locations`` returns it.
    Pass ``own_identifier`` to leave the table itself out of the answer.
    """
    mine = normalize_location(table_location).rstrip("/")
    nested: list[str] = []
    for identifier in sorted(other_locations):
        if identifier == own_identifier:
            continue
        theirs = normalize_location(other_locations[identifier]).rstrip("/")
        if theirs == mine or is_inside(theirs, mine) or is_inside(mine, theirs):
            nested.append(identifier)
    return nested
