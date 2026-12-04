"""ObjectStore decorators: virtual creation times, request counting and fault injection.

Each decorator wraps any ObjectStore and adds one concern. They compose in any order.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Protocol

from tidewater.core.protocols import Clock, Meter, ObjectStore, StoreOp
from tidewater.core.types import ObjectInfo

LIST_PAGE_SIZE = 1000


def _clock_key(path: str) -> str:
    """One key for ``file:///x``, ``file:/x`` and ``/x`` so local forms share a creation time."""
    if path.startswith("file:"):
        return "/" + path[len("file:") :].lstrip("/")
    return path


class VirtualClockStore:
    """Reports creation times from an injected clock instead of the inner store's.

    Every ``put`` records ``clock.now_ms()``. Objects this store did not see written keep the
    inner store's time.
    """

    def __init__(self, inner: ObjectStore, clock: Clock) -> None:
        self._inner = inner
        self._clock = clock
        self._created: dict[str, int] = {}

    def set_created(self, path: str, created_ms: int) -> None:
        self._created[_clock_key(path)] = created_ms

    def put(self, path: str, data: bytes) -> None:
        self._inner.put(path, data)
        self._created[_clock_key(path)] = self._clock.now_ms()

    def get(self, path: str) -> bytes:
        return self._inner.get(path)

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        return self._inner.get_range(path, offset, length)

    def head(self, path: str) -> ObjectInfo:
        return self._with_virtual_time(self._inner.head(path))

    def exists(self, path: str) -> bool:
        return self._inner.exists(path)

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        for info in self._inner.list(prefix):
            yield self._with_virtual_time(info)

    def delete(self, path: str) -> None:
        self._inner.delete(path)
        self._created.pop(_clock_key(path), None)

    def _with_virtual_time(self, info: ObjectInfo) -> ObjectInfo:
        created = self._created.get(_clock_key(info.path))
        return info if created is None else replace(info, created_ms=created)


class CountingStore:
    """Reports every request to a Meter, including requests that fail.

    ``get_range`` counts as GET and ``exists`` as HEAD. A ``list`` call counts one LIST per
    1000 results, at least one.
    """

    def __init__(self, inner: ObjectStore, meter: Meter) -> None:
        self._inner = inner
        self._meter = meter

    def _measured[T](self, op: StoreOp, path: str, call: Callable[[], T], nbytes_of: Callable[[T], int]) -> T:
        started = time.perf_counter_ns()
        nbytes = 0
        try:
            result = call()
            nbytes = nbytes_of(result)
            return result
        finally:
            self._meter.record(op, path, nbytes, time.perf_counter_ns() - started)

    def put(self, path: str, data: bytes) -> None:
        self._measured(StoreOp.PUT, path, lambda: self._inner.put(path, data), lambda _none: len(data))

    def get(self, path: str) -> bytes:
        return self._measured(StoreOp.GET, path, lambda: self._inner.get(path), len)

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        return self._measured(StoreOp.GET, path, lambda: self._inner.get_range(path, offset, length), len)

    def head(self, path: str) -> ObjectInfo:
        return self._measured(StoreOp.HEAD, path, lambda: self._inner.head(path), _no_bytes)

    def exists(self, path: str) -> bool:
        return self._measured(StoreOp.HEAD, path, lambda: self._inner.exists(path), _no_bytes)

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        started = time.perf_counter_ns()
        pages = 0
        try:
            for index, info in enumerate(self._inner.list(prefix)):
                if index % LIST_PAGE_SIZE == 0:
                    pages += 1
                    self._meter.record(StoreOp.LIST, prefix, 0, time.perf_counter_ns() - started)
                    started = time.perf_counter_ns()
                yield info
        finally:
            if pages == 0:
                self._meter.record(StoreOp.LIST, prefix, 0, time.perf_counter_ns() - started)

    def delete(self, path: str) -> None:
        self._measured(StoreOp.DELETE, path, lambda: self._inner.delete(path), _no_bytes)


def _no_bytes(_result: object) -> int:
    return 0


class FaultPolicy(Protocol):
    """Decides whether a request fails. Raises to fail it, returns to let it through."""

    def before(self, op: StoreOp, path: str) -> None: ...


class FaultyStore:
    """Asks a FaultPolicy before every request. Holds no fault logic of its own."""

    def __init__(self, inner: ObjectStore, policy: FaultPolicy) -> None:
        self._inner = inner
        self._policy = policy

    def put(self, path: str, data: bytes) -> None:
        self._policy.before(StoreOp.PUT, path)
        self._inner.put(path, data)

    def get(self, path: str) -> bytes:
        self._policy.before(StoreOp.GET, path)
        return self._inner.get(path)

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        self._policy.before(StoreOp.GET, path)
        return self._inner.get_range(path, offset, length)

    def head(self, path: str) -> ObjectInfo:
        self._policy.before(StoreOp.HEAD, path)
        return self._inner.head(path)

    def exists(self, path: str) -> bool:
        self._policy.before(StoreOp.HEAD, path)
        return self._inner.exists(path)

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        self._policy.before(StoreOp.LIST, prefix)
        yield from self._inner.list(prefix)

    def delete(self, path: str) -> None:
        self._policy.before(StoreOp.DELETE, path)
        self._inner.delete(path)
