"""The clock and the id source of a deterministic run.

The model tier of the harness, the benchmarks and the probes of ``tidewater doctor`` run on
these on purpose: a run that takes its time and its identifiers from here gives the same
bytes on every machine and on every date (docs/adr/0091, docs/adr/0121). Tests use them for
the same reason.
"""

from __future__ import annotations

import hashlib


class ManualClock:
    """A clock that moves only when told to."""

    def __init__(self, start_ms: int = 1_796_342_400_000) -> None:
        self._now_ms = start_ms

    def now_ms(self) -> int:
        return self._now_ms

    def sleep_ms(self, duration_ms: int) -> None:
        self.advance(duration_ms)

    def advance(self, duration_ms: int) -> None:
        if duration_ms < 0:
            raise ValueError("clock cannot move backwards")
        self._now_ms += duration_ms


class SeededIds:
    """Deterministic identifiers derived from a seed and a counter."""

    def __init__(self, seed: int = 0) -> None:
        self._seed = seed
        self._counter = 0

    def _digest(self, label: str) -> bytes:
        self._counter += 1
        return hashlib.sha256(f"{self._seed}:{label}:{self._counter}".encode()).digest()

    def uuid(self) -> str:
        h = self._digest("uuid").hex()
        return f"{h[0:8]}-{h[8:12]}-4{h[13:16]}-8{h[17:20]}-{h[20:32]}"

    def snapshot_id(self) -> int:
        return int.from_bytes(self._digest("snapshot")[:8], "big") >> 1 or 1

    def attempt_id(self) -> str:
        return self._digest("attempt").hex()[:16]

    def random(self) -> float:
        return int.from_bytes(self._digest("random")[:7], "big") / float(1 << 56)
