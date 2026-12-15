"""Where a model-tier warehouse says it is, and where its files really are (docs/adr/0097).

Every location in a model-tier table starts with one fixed root, ``VIRTUAL_ROOT``. The
directory a run was given is behind it: ``PlacedStore`` puts the directory in place of the
root on the way to the local store and takes it out again on the way back. So the bytes of
every metadata file and manifest, the sizes computed from them and every location in a
published string are the same wherever the run happens.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from tidewater.core.errors import ReaderUnsupportedError, ReadFailedError, StoreError
from tidewater.core.protocols import ObjectStore
from tidewater.core.types import ObjectInfo

VIRTUAL_ROOT = "/tidewater/model"
"""The root every model-tier location names. No such directory needs to exist."""
VIRTUAL_WAREHOUSE = f"file://{VIRTUAL_ROOT}/warehouse"


@dataclass(frozen=True, slots=True)
class Placement:
    """The directory that stands behind ``VIRTUAL_ROOT`` in one run."""

    real_root: str

    @staticmethod
    def at(root: Path) -> Placement:
        return Placement(str(root.resolve()).rstrip("/"))

    def real(self, location: str) -> str:
        """The location with the run's directory in place of the fixed root.

        The spelling around the root is kept as it is (scheme, doubled slashes, ``..``
        segments, a trailing slash): what the store makes of a spelling is for the store to
        decide. A location that does not name the fixed root is returned unchanged.
        """
        return location.replace(VIRTUAL_ROOT, self.real_root, 1)

    def virtual(self, text: str) -> str:
        """``text`` with the fixed root in place of every mention of the run's directory."""
        return text.replace(self.real_root, VIRTUAL_ROOT)

    @contextmanager
    def errors(self) -> Iterator[None]:
        """Store and reader errors raised inside speak of the fixed root, not of the run's
        directory. The error keeps its type; the original is its cause."""
        try:
            yield
        except (StoreError, ReaderUnsupportedError, ReadFailedError) as err:
            message = str(err)
            shown = self.virtual(message)
            if shown == message:
                raise
            raise type(err)(shown) from err


class PlacedStore:
    """An object store whose locations under ``VIRTUAL_ROOT`` are files under a real directory."""

    def __init__(self, inner: ObjectStore, placement: Placement) -> None:
        self._inner = inner
        self._placement = placement

    def put(self, path: str, data: bytes) -> None:
        with self._placement.errors():
            self._inner.put(self._placement.real(path), data)

    def get(self, path: str) -> bytes:
        with self._placement.errors():
            return self._inner.get(self._placement.real(path))

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        with self._placement.errors():
            return self._inner.get_range(self._placement.real(path), offset, length)

    def head(self, path: str) -> ObjectInfo:
        with self._placement.errors():
            return replace(self._inner.head(self._placement.real(path)), path=path)

    def exists(self, path: str) -> bool:
        with self._placement.errors():
            return self._inner.exists(self._placement.real(path))

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        with self._placement.errors():
            for info in self._inner.list(self._placement.real(prefix)):
                yield replace(info, path=self._placement.virtual(info.path))

    def delete(self, path: str) -> None:
        with self._placement.errors():
            self._inner.delete(self._placement.real(path))
