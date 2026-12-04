"""The real clock and id source. The only library code allowed to read time, uuid and random."""

from __future__ import annotations

import random
import time
import uuid

_MAX_LONG = (1 << 63) - 1


class SystemClock:
    """Wall-clock time and real sleeping."""

    def now_ms(self) -> int:
        return time.time_ns() // 1_000_000

    def sleep_ms(self, duration_ms: int) -> None:
        if duration_ms > 0:
            time.sleep(duration_ms / 1000.0)


class SystemIds:
    """Random identifiers from the operating system."""

    def __init__(self) -> None:
        self._random = random.SystemRandom()

    def uuid(self) -> str:
        return str(uuid.uuid4())

    def snapshot_id(self) -> int:
        """A positive 63-bit id built the way the Java implementation does (spec appendix F)."""
        value = uuid.uuid4().int
        folded = ((value >> 64) ^ (value & ((1 << 64) - 1))) & _MAX_LONG
        return folded or 1

    def attempt_id(self) -> str:
        return uuid.uuid4().hex[:16]

    def random(self) -> float:
        return self._random.random()
