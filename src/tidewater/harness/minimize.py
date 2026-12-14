"""Shrinking a failing operation list with delta debugging (ddmin).

The seeded scheduler and the scenarios record explicit operations, and the world skips an
operation whose target is gone, so any subsequence of a failing list can be replayed. The
state machine is shrunk by Hypothesis instead (``harness.machine``).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, Unpack

from tidewater.harness.ops import Op
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.run import RunResult, replay
from tidewater.harness.world import EngineFactory, WorldConfig

DEFAULT_MAX_TESTS = 120


def _chunks[T](items: Sequence[T], count: int) -> list[Sequence[T]]:
    size, extra = divmod(len(items), count)
    bounds = [0]
    for index in range(count):
        bounds.append(bounds[-1] + size + (1 if index < extra else 0))
    return [items[bounds[index] : bounds[index + 1]] for index in range(count)]


def ddmin[T](
    items: Sequence[T], fails: Callable[[Sequence[T]], bool], *, max_tests: int = DEFAULT_MAX_TESTS
) -> list[T]:
    """A smaller list for which ``fails`` still holds, found by removing chunks.

    ``fails(items)`` is assumed to be true. The result is 1-minimal when the test budget is
    not reached: removing any single element makes the failure go away.
    """
    current = list(items)
    granularity = 2
    tests = 0
    while len(current) >= 2 and tests < max_tests:
        reduced = False
        parts = _chunks(current, min(granularity, len(current)))
        for index in range(len(parts)):
            candidate = [item for position, part in enumerate(parts) if position != index for item in part]
            tests += 1
            if candidate and fails(candidate):
                current = candidate
                granularity = max(granularity - 1, 2)
                reduced = True
                break
            if tests >= max_tests:
                break
        if not reduced:
            if granularity >= len(current):
                break
            granularity = min(len(current), granularity * 2)
    return current


@dataclass(frozen=True, slots=True)
class Minimized:
    ops: tuple[Op, ...]
    result: RunResult
    replays: int


class MinimizeLimits(TypedDict, total=False):
    """The reader to share between replays and how many replays to spend."""

    duckdb_reader: DuckDBReader | None
    max_tests: int


def minimize(
    work_dir: Path,
    engines: Sequence[EngineFactory],
    config: WorldConfig,
    ops: Sequence[Op],
    invariant: str,
    **limits: Unpack[MinimizeLimits],
) -> Minimized:
    """Shrink ``ops`` while a replay still violates ``invariant``. Each replay gets a fresh
    warehouse under ``work_dir``, removed afterwards; the final one is kept for the caller."""
    counter = [0]
    duckdb_reader = limits.get("duckdb_reader")

    def run(candidate: Sequence[Op]) -> RunResult:
        counter[0] += 1
        return replay(work_dir / f"replay-{counter[0]:04d}", engines, config, candidate, duckdb_reader=duckdb_reader)

    def fails(candidate: Sequence[Op]) -> bool:
        result = run(candidate)
        shutil.rmtree(result.root, ignore_errors=True)
        return any(violation.invariant == invariant for violation in result.violations)

    smallest = ddmin(list(ops), fails, max_tests=limits.get("max_tests", DEFAULT_MAX_TESTS))
    final = run(smallest)
    return Minimized(ops=tuple(final.ops), result=final, replays=counter[0])
