"""ObjectStore over the local filesystem, for ``file://`` URIs and bare absolute paths."""

from __future__ import annotations

import contextlib
import itertools
import os
from collections.abc import Iterator
from pathlib import Path

from tidewater.core.errors import ObjectNotFoundError, PermanentStoreError
from tidewater.core.types import ObjectInfo


def local_fs_path(path: str) -> str:
    """The filesystem path of ``file:///x``, ``file:/x``, ``file://localhost/x`` or ``/x``."""
    rest = path
    if path.startswith("file:"):
        rest = path[len("file:") :]
        if rest.startswith("//"):
            authority, slash, tail = rest[2:].partition("/")
            if authority not in ("", "localhost"):
                raise PermanentStoreError(f"not a local file location: {path}")
            rest = slash + tail
    if not rest.startswith("/"):
        raise PermanentStoreError(f"not an absolute local file location: {path}")
    return rest


class LocalStore:
    """Files on local disk. ``created_ms`` is the file modification time."""

    def __init__(self) -> None:
        self._temp_counter = itertools.count()

    def put(self, path: str, data: bytes) -> None:
        target = Path(local_fs_path(path))
        temp = target.with_name(f".{target.name}.{os.getpid()}.{next(self._temp_counter)}.tmp")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temp.write_bytes(data)
            temp.replace(target)
        except OSError as err:
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)
            raise PermanentStoreError(f"cannot write {path}: {err}") from err

    def get(self, path: str) -> bytes:
        try:
            return Path(local_fs_path(path)).read_bytes()
        except OSError as err:
            raise _classified(path, err) from err

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise PermanentStoreError(f"invalid range {offset}+{length} for {path}")
        try:
            with Path(local_fs_path(path)).open("rb") as handle:
                handle.seek(offset)
                # Cap at what the file holds: read(n) reserves n bytes before it shrinks.
                remaining = max(0, os.fstat(handle.fileno()).st_size - offset)
                return handle.read(min(length, remaining))
        except OSError as err:
            raise _classified(path, err) from err

    def head(self, path: str) -> ObjectInfo:
        try:
            stat = Path(local_fs_path(path)).stat()
        except OSError as err:
            raise _classified(path, err) from err
        return ObjectInfo(path=path, size_bytes=stat.st_size, created_ms=stat.st_mtime_ns // 1_000_000)

    def exists(self, path: str) -> bool:
        return Path(local_fs_path(path)).is_file()

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        """Yield every file whose location starts with ``prefix``, in sorted order.

        Locations are yielded in the form of the prefix: asking with ``file:///a/`` yields
        ``file:///a/...`` and asking with ``/a/`` yields ``/a/...``.
        """
        fs_prefix = local_fs_path(prefix)
        shown_prefix = prefix[: len(prefix) - len(fs_prefix)]
        try:
            for fs_path in sorted(_walk_prefix(fs_prefix)):
                stat = Path(fs_path).stat()
                yield ObjectInfo(
                    path=shown_prefix + fs_path, size_bytes=stat.st_size, created_ms=stat.st_mtime_ns // 1_000_000
                )
        except OSError as err:
            raise PermanentStoreError(f"cannot list {prefix}: {err}") from err

    def delete(self, path: str) -> None:
        try:
            Path(local_fs_path(path)).unlink(missing_ok=True)
        except OSError as err:
            raise PermanentStoreError(f"cannot delete {path}: {err}") from err


def _walk_prefix(fs_prefix: str) -> Iterator[str]:
    """Every file path starting with ``fs_prefix``: a directory tree, or siblings sharing a name prefix."""
    if fs_prefix.endswith("/"):
        yield from _walk_tree(Path(fs_prefix))
        return
    parent = Path(fs_prefix).parent
    if not parent.is_dir():
        return
    name_prefix = Path(fs_prefix).name
    for child in parent.iterdir():
        if not child.name.startswith(name_prefix):
            continue
        if child.is_dir():
            yield from _walk_tree(child)
        elif child.is_file():
            yield str(child)


def _walk_tree(root: Path) -> Iterator[str]:
    if not root.is_dir():
        return
    for directory, _subdirs, names in os.walk(root, onerror=_raise):
        base = directory.rstrip("/")
        for name in names:
            yield f"{base}/{name}"


def _raise(err: OSError) -> None:
    raise err


def _classified(path: str, err: OSError) -> PermanentStoreError:
    if isinstance(err, FileNotFoundError | NotADirectoryError | IsADirectoryError):
        return ObjectNotFoundError(path)
    return PermanentStoreError(f"cannot read {path}: {err}")
