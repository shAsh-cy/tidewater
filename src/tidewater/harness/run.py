"""Running an operation list against a fresh world, and the result of a run."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tidewater.core.errors import TidewaterError, UsageError
from tidewater.core.invariants import InvariantId
from tidewater.harness.checker import Evidence
from tidewater.harness.invariants import Violation
from tidewater.harness.ops import Op
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.world import EngineFactory, World, WorldConfig

_PRIORITY = (InvariantId.I5.value, InvariantId.I3.value, InvariantId.I1.value)


class InvariantViolatedError(TidewaterError):
    """Raised by callers that turn a violation into a failure (the state machine does)."""

    def __init__(self, violations: Sequence[Violation]) -> None:
        first = primary(violations)
        super().__init__(f"{first.invariant}: {first.summary}" if first is not None else "invariant violated")
        self.violations = tuple(violations)


def primary(violations: Sequence[Violation]) -> Violation | None:
    """The violation a report leads with: a resurrection first, then a missing file, then wrong
    current content, otherwise the first found."""
    for invariant in _PRIORITY:
        for violation in violations:
            if violation.invariant == invariant:
                return violation
    return violations[0] if violations else None


def invariants_of(violations: Iterable[Violation]) -> list[str]:
    """Distinct invariant ids, in the order they first fired."""
    return list(dict.fromkeys(violation.invariant for violation in violations))


@dataclass(frozen=True, slots=True)
class RunResult:
    """Everything a finished run leaves behind. The world itself is closed."""

    root: Path
    seed: int
    engine: str
    engine_version: str
    ops: tuple[Op, ...]
    steps: tuple[dict[str, Any], ...]
    frames: tuple[dict[str, Any], ...]
    violations: tuple[Violation, ...]
    evidence: Evidence | None
    snapshots_read: int = 0
    facts: Mapping[str, int] = field(default_factory=dict)
    """What happened in the run that a scenario's subject may require."""
    observations: tuple[str, ...] = ()
    """Things seen that are not violations, in the harness's words."""

    @property
    def violation(self) -> Violation | None:
        return primary(self.violations)

    @property
    def passed(self) -> bool:
        return not self.violations


def result_of(world: World) -> RunResult:
    return RunResult(
        root=world.root,
        seed=world.config.seed,
        engine=world.engine_name(0),
        engine_version=world.engine_version(0),
        ops=tuple(world.ops),
        steps=tuple(world.steps),
        frames=tuple(world.frames),
        violations=tuple(world.violations),
        evidence=world.checker.evidence,
        snapshots_read=world.checker.snapshots_read,
        facts=dict(world.facts),
        observations=tuple(world.observations),
    )


Script = Callable[[World], None]
"""Drives a world. Scripts stop on their own when ``world.violations`` is not empty."""


def run_script(
    root: Path,
    engines: Sequence[EngineFactory],
    config: WorldConfig,
    script: Script,
    *,
    duckdb_reader: DuckDBReader | None = None,
) -> RunResult:
    """Create a world under ``root``, let ``script`` drive it, close it and return the result."""
    world = World(root, engines, config, duckdb_reader=duckdb_reader)
    try:
        script(world)
        return result_of(world)
    finally:
        world.close()


def replay(
    root: Path,
    engines: Sequence[EngineFactory],
    config: WorldConfig,
    ops: Sequence[Op],
    *,
    duckdb_reader: DuckDBReader | None = None,
) -> RunResult:
    """Apply ``ops`` in order to a fresh world, stopping at the first violation."""

    def script(world: World) -> None:
        for op in ops:
            if world.apply(op).violations:
                return

    return run_script(root, engines, config, script, duckdb_reader=duckdb_reader)


def load_factory(spec: str) -> EngineFactory:
    """Resolve ``package.module:function`` to an engine factory."""
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise UsageError(f"an engine factory is named as module:function, got {spec!r}")
    try:
        factory = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as err:
        raise UsageError(f"cannot load engine factory {spec!r}: {err}") from err
    if not callable(factory):
        raise UsageError(f"{spec!r} is not callable")
    result: EngineFactory = factory
    return result
