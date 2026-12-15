"""A fault policy double that raises what a test queued."""

from __future__ import annotations

from dataclasses import dataclass, field

from tidewater.core.protocols import StoreOp


@dataclass
class ScriptedFaults:
    """A FaultPolicy that raises the queued exception for the next matching request."""

    queued: list[tuple[StoreOp, str, Exception]] = field(default_factory=list)
    seen: list[tuple[StoreOp, str]] = field(default_factory=list)

    def fail_next(self, op: StoreOp, path_part: str, error: Exception) -> None:
        self.queued.append((op, path_part, error))

    def before(self, op: StoreOp, path: str) -> None:
        self.seen.append((op, path))
        for index, (wanted_op, path_part, error) in enumerate(self.queued):
            if wanted_op is op and path_part in path:
                del self.queued[index]
                raise error
