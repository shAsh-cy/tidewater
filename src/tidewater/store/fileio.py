"""PyIceberg FileIO over an ObjectStore, and seekable range readers.

Everything PyIceberg reads or writes through ``StoreFileIO`` becomes ObjectStore calls, so
manifest and metadata I/O is counted by ``CountingStore`` and can fail through ``FaultyStore``.
"""

from __future__ import annotations

import io
from types import TracebackType
from typing import Any

from pyiceberg.io import FileIO, InputFile, InputStream, OutputFile, OutputStream
from pyiceberg.typedef import EMPTY_DICT, Properties

from tidewater.core.errors import ObjectNotFoundError
from tidewater.core.protocols import ObjectStore

DEFAULT_READ_AHEAD_BYTES = 1 << 20


class RangeReader(io.RawIOBase):
    """A seekable binary reader over ``ObjectStore.get_range``.

    One window of bytes is kept. A read outside the window fetches at least ``read_ahead``
    bytes, so a file smaller than ``read_ahead`` costs one GET and no HEAD.
    """

    def __init__(self, store: ObjectStore, path: str, read_ahead: int = DEFAULT_READ_AHEAD_BYTES) -> None:
        super().__init__()
        self._store = store
        self._path = path
        self._read_ahead = max(1, read_ahead)
        self._position = 0
        self._size: int | None = None
        self._window_start = 0
        self._window = b""
        self._fill(0, 0)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._position

    def size(self) -> int:
        if self._size is None:
            self._size = self._store.head(self._path).size_bytes
        return self._size

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._position + offset
        elif whence == io.SEEK_END:
            target = self.size() + offset
        else:
            raise ValueError(f"invalid whence: {whence}")
        if target < 0:
            raise ValueError(f"negative seek position: {target}")
        self._position = target
        return target

    def read(self, size: int | None = -1) -> bytes:
        """Read exactly ``size`` bytes unless the end of the object comes first."""
        wanted = None if size is None or size < 0 else size
        parts: list[bytes] = []
        while wanted is None or wanted > 0:
            chunk = self._read_some(self._read_ahead if wanted is None else wanted)
            if not chunk:
                break
            parts.append(chunk)
            if wanted is not None:
                wanted -= len(chunk)
        return b"".join(parts)

    def readall(self) -> bytes:
        return self.read(-1)

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def _read_some(self, length: int) -> bytes:
        if self._size is not None and self._position >= self._size:
            return b""
        if not self._window_start <= self._position < self._window_start + len(self._window):
            self._fill(self._position, length)
        start = self._position - self._window_start
        chunk = self._window[start : start + length]
        self._position += len(chunk)
        return chunk

    def _fill(self, offset: int, length: int) -> None:
        wanted = max(length, self._read_ahead)
        data = self._store.get_range(self._path, offset, wanted)
        self._window_start = offset
        self._window = data
        if len(data) < wanted and (data or offset == 0):
            self._size = offset + len(data)


def open_input(store: ObjectStore, path: str, *, read_ahead: int = DEFAULT_READ_AHEAD_BYTES) -> RangeReader:
    """A seekable binary file over ``store``, usable by ``pyarrow.parquet.ParquetFile``.

    Raises ObjectNotFoundError when the object does not exist.
    """
    return RangeReader(store, path, read_ahead)


class StoreInputFile(InputFile):
    def __init__(self, location: str, store: ObjectStore) -> None:
        super().__init__(location)
        self._store = store

    def __len__(self) -> int:
        return self._store.head(self.location).size_bytes

    def exists(self) -> bool:
        return self._store.exists(self.location)

    def open(self, seekable: bool = True) -> InputStream:
        del seekable
        try:
            return RangeReader(self._store, self.location)
        except ObjectNotFoundError as err:
            # PyIceberg's FileIO contract asks for FileNotFoundError here.
            raise FileNotFoundError(self.location) from err


class BytesInputFile(InputFile):
    """An InputFile over bytes already fetched, so a caller can bound and count the fetch itself."""

    def __init__(self, location: str, data: bytes) -> None:
        super().__init__(location)
        self._data = data

    def __len__(self) -> int:
        return len(self._data)

    def exists(self) -> bool:
        return True

    def open(self, seekable: bool = True) -> InputStream:
        del seekable
        return io.BytesIO(self._data)


class _StoreOutputStream(io.BytesIO):
    """Buffers writes and puts the object when closed. Nothing is stored if the block raised."""

    def __init__(self, store: ObjectStore, location: str) -> None:
        super().__init__()
        self._store = store
        self._location = location
        self._abandoned = False

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        if exc_type is not None:
            self._abandoned = True
        self.close()

    def close(self) -> None:
        """Store the object once. If the put fails the stream is closed all the same, so a
        later ``close`` (for example from the finalizer) cannot store the object after the
        caller has already cleaned up."""
        if self.closed or self._abandoned:
            super().close()
            return
        self._abandoned = True
        try:
            self._store.put(self._location, self.getvalue())
        finally:
            super().close()


class StoreOutputFile(OutputFile):
    def __init__(self, location: str, store: ObjectStore) -> None:
        super().__init__(location)
        self._store = store

    def __len__(self) -> int:
        return self._store.head(self.location).size_bytes

    def exists(self) -> bool:
        return self._store.exists(self.location)

    def to_input_file(self) -> InputFile:
        return StoreInputFile(self.location, self._store)

    def create(self, overwrite: bool = False) -> OutputStream:
        if not overwrite and self._store.exists(self.location):
            raise FileExistsError(self.location)
        return _StoreOutputStream(self._store, self.location)


class StoreFileIO(FileIO):
    """A PyIceberg FileIO whose reads, writes and deletes go through an ObjectStore."""

    def __init__(self, store: ObjectStore, properties: Properties = EMPTY_DICT) -> None:
        super().__init__(properties)
        self._store = store

    @property
    def store(self) -> ObjectStore:
        return self._store

    def new_input(self, location: str) -> InputFile:
        return StoreInputFile(location, self._store)

    def new_output(self, location: str) -> OutputFile:
        return StoreOutputFile(location, self._store)

    def delete(self, location: str | InputFile | OutputFile) -> None:
        target = location if isinstance(location, str) else location.location
        self._store.delete(target)
