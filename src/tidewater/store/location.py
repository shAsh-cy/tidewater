"""The one parser for location strings. Pure: nothing here touches storage.

The path guard, the local store and the virtual clock store all build on ``parse_location``,
so they agree on which strings name the same object (docs/adr/0071). Nothing resolves ``..``
or ``.``; callers that must not meet them refuse them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from tidewater.core.errors import PathSafetyError

EQUAL_SCHEMES: Mapping[str, str] = {"s3": "s3", "s3a": "s3", "s3n": "s3"}
"""Schemes that name the same storage. Each maps to the form used for comparison."""

LOCAL_SCHEME = "file"
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):(.*)$", re.DOTALL)
_LOCAL_AUTHORITIES = ("", "localhost")


@dataclass(frozen=True, slots=True)
class Location:
    """A parsed location.

    ``scheme`` is lowercase, with ``s3a`` and ``s3n`` folded into ``s3``. ``authority`` is
    the bucket or host, empty for local files. ``path`` is what follows the authority: for
    local files the absolute filesystem path with repeated slashes collapsed; for object
    stores the key with its leading slash, kept byte for byte, or empty when there is none.
    """

    scheme: str
    authority: str
    path: str

    @property
    def is_local(self) -> bool:
        return self.scheme == LOCAL_SCHEME

    @property
    def normalized(self) -> str:
        """The comparison form: two locations name the same object when these are equal."""
        return f"{self.scheme}://{self.authority}{self.path}"


def parse_location(text: str) -> Location:
    """Parse a location as it appears in table metadata or on the command line.

    ``/x``, ``file:/x``, ``file:///x`` and ``file://localhost/x`` are the local file ``/x``.
    Everything else needs ``scheme://authority``. A string that is neither an absolute local
    path nor such a URI raises PathSafetyError.
    """
    match = _SCHEME.match(text)
    if match is None:
        if not text.startswith("/"):
            raise PathSafetyError(f"location is not absolute: {text!r}")
        return Location(LOCAL_SCHEME, "", _collapse_slashes(text))
    scheme = match.group(1).lower()
    rest = match.group(2)
    if scheme == LOCAL_SCHEME:
        return Location(LOCAL_SCHEME, "", _local_path(text, rest))
    if not rest.startswith("//"):
        raise PathSafetyError(f"location has no authority: {text!r}")
    authority, slash, key = rest[2:].partition("/")
    if not authority:
        raise PathSafetyError(f"location has an empty authority: {text!r}")
    return Location(EQUAL_SCHEMES.get(scheme, scheme), authority, slash + key)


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


def same_object_key(text: str) -> str:
    """A key under which every spelling of one location is found: the normalized form, or
    the text itself when it is not a location (an in-memory test store takes any string)."""
    try:
        return parse_location(text).normalized
    except PathSafetyError:
        return text
