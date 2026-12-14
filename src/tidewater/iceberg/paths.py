"""Location normalization and the path safety guard (plan section 3.1).

Locations are compared as strings after normalization. Nothing here touches storage, and
nothing resolves ``..``: a location that contains it is refused instead. Parsing is done by
``tidewater.store.location``, the same parser the stores use, so the guard and the stores
agree on which strings name the same object (docs/adr/0071).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from tidewater.core.errors import PathSafetyError
from tidewater.store.location import EQUAL_SCHEMES, parse_location

__all__ = ["EQUAL_SCHEMES", "PathGuard", "is_inside", "nested_tables", "normalize_location", "unsafe_spelling"]

_ENCODED_SEPARATOR = re.compile(r"%(2e|2f|5c)", re.IGNORECASE)
_CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f]")
_PLAIN_NAME = re.compile(r"[^\x00-\x1f\x7f%/]+")
_RELATIVE_SEGMENTS = ("..", ".")


def normalize_location(path: str) -> str:
    """The comparison form of a location.

    ``/x``, ``file:/x`` and ``file:///x`` become ``file:///x``. ``s3a://b/k`` and ``s3n://b/k``
    become ``s3://b/k``. Other schemes are lowercased and kept. A location that is neither an
    absolute local path nor a URI with a scheme raises PathSafetyError.
    """
    return parse_location(path).normalized


def unsafe_spelling(path: str) -> str | None:
    """Why the spelling of a file location cannot be trusted, or None.

    A store, a gateway or a filesystem may map such a spelling to another object than the
    string says: a trailing slash (``x.parquet/`` opens ``x.parquet`` on a filesystem), a
    control character, or a percent-encoded dot, slash or backslash that a decoding gateway
    turns into a path separator or a ``..`` segment.
    """
    if _CONTROL_CHARACTER.search(path) is not None:
        return "contains a control character"
    if _ENCODED_SEPARATOR.search(path) is not None:
        return "contains a percent-encoded dot or slash"
    if path.endswith("/"):
        return "ends with a slash, so it names no file"
    return None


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
        if any(segment in _RELATIVE_SEGMENTS for segment in root_segments):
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
        if any(segment in _RELATIVE_SEGMENTS for segment in segments):
            raise PathSafetyError(f"location contains a relative segment: {path!r}")
        problem = unsafe_spelling(path)
        if problem is not None:
            raise PathSafetyError(f"location {path!r} {problem}")
        if origin != self._origin:
            raise PathSafetyError(f"location {path!r} is on a different authority than the table ({self._origin})")
        if not is_inside(normalized, self._root):
            raise PathSafetyError(f"location {path!r} is outside the table location {self._root}")
        return normalized

    def check_file(self, path: str, checked_directories: set[str]) -> None:
        """``check`` for the many files of one table, most of which share a directory.

        Everything ``check`` looks at is a property of the directory part of the location,
        except the last segment. So once a file of a directory has passed, a second file of
        the same directory passes when its name is plain: not empty, not ``.`` or ``..``,
        and without a control character, a percent sign or a slash. Any other path gets the
        full check. ``checked_directories`` is the caller's memory of directories that
        passed; it belongs to one reader of one table.
        """
        directory, separator, name = path.rpartition("/")
        plain = bool(separator) and name not in _RELATIVE_SEGMENTS and _PLAIN_NAME.fullmatch(name) is not None
        if plain and directory in checked_directories:
            return
        self.check(path)
        if plain:
            checked_directories.add(directory)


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
