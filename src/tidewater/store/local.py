"""ObjectStore over the local filesystem, for ``file://`` URIs and bare absolute paths."""

from __future__ import annotations

import contextlib
import itertools
import os
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from tidewater.core.errors import ObjectNotFoundError, PathSafetyError, PermanentStoreError
from tidewater.core.types import ObjectInfo
from tidewater.store.location import parse_location


def local_fs_path(path: str) -> str:
    """The filesystem path of ``file:///x``, ``file:/x``, ``file://localhost/x`` or ``/x``.

    Repeated slashes are collapsed, as ``tidewater.store.location`` does for every caller.
    """
    try:
        location = parse_location(path)
    except PathSafetyError as err:
        raise PermanentStoreError(f"not an absolute local file location: {path}") from err
    if not location.is_local:
        raise PermanentStoreError(f"not a local file location: {path}")
    return location.path


def object_fs_path(path: str) -> str:
    """The filesystem path of one object, refused when the filesystem would open another name.

    ``pathlib`` and the kernel drop a trailing slash and ``.`` segments, so ``x.parquet/``
    and ``./x.parquet`` would open ``x.parquet`` although the location strings differ, and
    the kernel follows a ``..`` segment to the directory above. Such a location is not an
    object of this store. A doubled slash is not refused: ``local_fs_path`` has already
    reduced it, and both spellings are one location everywhere in Tidewater.
    """
    fs_path = local_fs_path(path)
    if str(PurePosixPath(fs_path)) != fs_path or ".." in fs_path.split("/"):
        raise PermanentStoreError(f"not an object location (the filesystem would rewrite it): {path}")
    return fs_path


def resolves_in_place(fs_path: str, root: str) -> bool:
    """True when no directory between ``root`` and the file is a symbolic link.

    The directory that holds the file must resolve to its own spelling below the resolved
    root. A link above the root (a warehouse reached through a link) is not followed here; a
    link inside it points somewhere the location string does not say.
    """
    parent = os.path.dirname(fs_path)  # noqa: PTH120 (string paths: no rewriting wanted here)
    if parent != root and not parent.startswith(root.rstrip("/") + "/"):
        return False
    below_root = parent[len(root.rstrip("/")) :]
    return os.path.realpath(parent) == os.path.realpath(root).rstrip("/") + below_root


class LocalStore:
    """Files on local disk. ``created_ms`` is the file modification time.

    ``root`` is the directory deletes are confined to (the warehouse): an object is deleted
    only when its directory resolves to itself below that root, so a symbolic link planted
    inside a table cannot redirect a delete. Without ``root`` the whole path must be free of
    linked directories.
    """

    def __init__(self, root: str | None = None) -> None:
        self._temp_counter = itertools.count()
        self._root = local_fs_path(root).rstrip("/") or "/" if root is not None else "/"

    def put(self, path: str, data: bytes) -> None:
        target = Path(object_fs_path(path))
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
            return Path(object_fs_path(path)).read_bytes()
        except OSError as err:
            raise _classified(path, err) from err

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise PermanentStoreError(f"invalid range {offset}+{length} for {path}")
        try:
            with Path(object_fs_path(path)).open("rb") as handle:
                handle.seek(offset)
                # Cap at what the file holds: read(n) reserves n bytes before it shrinks.
                remaining = max(0, os.fstat(handle.fileno()).st_size - offset)
                return handle.read(min(length, remaining))
        except OSError as err:
            raise _classified(path, err) from err

    def head(self, path: str) -> ObjectInfo:
        try:
            stat = Path(object_fs_path(path)).stat()
        except OSError as err:
            raise _classified(path, err) from err
        return ObjectInfo(path=path, size_bytes=stat.st_size, created_ms=stat.st_mtime_ns // 1_000_000)

    def exists(self, path: str) -> bool:
        return Path(object_fs_path(path)).is_file()

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        """Yield every file whose location starts with ``prefix``, in sorted order.

        Locations are yielded in the form of the prefix: asking with ``file:///a/`` yields
        ``file:///a/...`` and asking with ``/a/`` yields ``/a/...``.
        """
        fs_prefix = local_fs_path(prefix)
        # The asked form is kept when the prefix is spelled plainly; otherwise file:// is used.
        shown_prefix = prefix[: len(prefix) - len(fs_prefix)] if prefix.endswith(fs_prefix) else "file://"
        try:
            for fs_path in sorted(_walk_prefix(fs_prefix)):
                stat = Path(fs_path).stat()
                yield ObjectInfo(
                    path=shown_prefix + fs_path, size_bytes=stat.st_size, created_ms=stat.st_mtime_ns // 1_000_000
                )
        except OSError as err:
            raise PermanentStoreError(f"cannot list {prefix}: {err}") from err

    def delete(self, path: str) -> None:
        fs_path = object_fs_path(path)
        root = self._root if fs_path.startswith(self._root.rstrip("/") + "/") else "/"
        try:
            if not resolves_in_place(fs_path, root):
                raise PermanentStoreError(f"refusing to delete {path}: its directory is reached through a link")
            Path(fs_path).unlink(missing_ok=True)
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
