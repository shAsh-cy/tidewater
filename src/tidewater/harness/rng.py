"""A small seeded generator, so every harness decision derives from the seed.

SplitMix64 is used because it is a few lines, has no hidden state and gives the same sequence
on every platform. Nothing here is used for security.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from tidewater.core.errors import UsageError

_MASK = (1 << 64) - 1
_GAMMA = 0x9E3779B97F4A7C15


def derive_seed(seed: int, label: str) -> int:
    """A 48-bit seed for a named sub-stream of ``seed``."""
    return int.from_bytes(hashlib.sha256(f"{seed}:{label}".encode()).digest()[:6], "big")


class SeededRng:
    """Deterministic draws from one integer seed."""

    def __init__(self, seed: int) -> None:
        self._state = seed & _MASK

    def next_u64(self) -> int:
        self._state = (self._state + _GAMMA) & _MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
        return z ^ (z >> 31)

    def random(self) -> float:
        return (self.next_u64() >> 11) / float(1 << 53)

    def randint(self, low: int, high: int) -> int:
        """A draw from ``low`` to ``high``, both included."""
        if high < low:
            raise UsageError(f"empty range {low}..{high}")
        return low + self.next_u64() % (high - low + 1)

    def percent(self, chance: int) -> bool:
        """True with ``chance`` in 100."""
        return self.next_u64() % 100 < chance

    def choice[T](self, items: Sequence[T]) -> T:
        if not items:
            raise UsageError("cannot choose from an empty sequence")
        return items[self.next_u64() % len(items)]

    def weighted[T](self, items: Sequence[tuple[T, int]]) -> T:
        """One item, with probability proportional to its weight. Zero weights never win."""
        total = sum(weight for _item, weight in items)
        if total <= 0:
            raise UsageError("weights sum to zero")
        point = self.next_u64() % total
        for item, weight in items:
            if point < weight:
                return item
            point -= weight
        raise AssertionError("unreachable: point is below the total weight")

    def sample[T](self, items: Sequence[T], count: int) -> list[T]:
        """Up to ``count`` distinct items, in their original order."""
        pool = list(range(len(items)))
        chosen = [pool.pop(self.next_u64() % len(pool)) for _ in range(min(count, len(pool)))]
        return [items[index] for index in sorted(chosen)]
