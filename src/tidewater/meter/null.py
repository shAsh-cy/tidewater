"""The meter of a run that is not metered."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from tidewater.core.protocols import Stage, StoreOp


class NullMeter:
    """A meter that records nothing: the null object of ``core.protocols.Meter``.

    The command line runs on it unless a command asks for request counts, and so do the
    writers and readers of the harness, whose requests are not the engine's.
    """

    @contextmanager
    def scope(self, operation: str, stage: Stage) -> Iterator[None]:
        del operation, stage
        yield

    def record(self, op: StoreOp, path: str, nbytes: int, latency_ns: int) -> None:
        del op, path, nbytes, latency_ns
