"""The real clock for code that waits on real processes."""

from __future__ import annotations

import time


class SystemClock:
    """``core.protocols.Clock`` backed by the operating system."""

    def now_ms(self) -> int:
        return time.time_ns() // 1_000_000

    def sleep_ms(self, duration_ms: int) -> None:
        time.sleep(duration_ms / 1000)
