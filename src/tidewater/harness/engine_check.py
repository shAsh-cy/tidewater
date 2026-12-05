"""The engine-tier matrix: every curated scenario against every engine, on the local stack.

One stack is started for the whole matrix; every cell gets its own warehouse. A violated
invariant is run again in fresh warehouses, and it becomes a ``finding`` only when the same
invariant is violated every time (three runs by default). Anything seen less often is
recorded as an observation in the cell's reason and not counted as a finding: the cell
passes when the rerun was clean and is ``not_run`` when the reruns disagree.
"""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tidewater.core.errors import EnvironmentProblemError, TidewaterError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK, OutcomeKind
from tidewater.harness import documents
from tidewater.harness.engine_world import ENGINES, run_engine_script
from tidewater.harness.run import RunResult
from tidewater.harness.scenarios import DEFAULT_SCALE, SCENARIOS, Scenario, scenario_named
from tidewater.harness.timeline import LANE_MAINTAINER
from tidewater.harness.world import WorldConfig
from tidewater.meter.meter import RequestMeter
from tidewater.stack.config import BinariesMissingError, StackConfig, find_binaries
from tidewater.stack.stack import Stack
from tidewater.store.clock import SystemClock

DEFAULT_REPRODUCTIONS = 3
VERSION_UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class EngineCheckOptions:
    engines: tuple[str, ...] = tuple(ENGINES)
    scenarios: tuple[str, ...] | None = None
    scale: int = DEFAULT_SCALE
    seed: int = 1
    reproductions: int = DEFAULT_REPRODUCTIONS
    """How many runs in a row must violate the same invariant before it is called a finding."""
    work_dir: Path | None = None


@dataclass(frozen=True, slots=True)
class EngineCell:
    """One engine against one scenario. ``runs`` counts every run of the cell."""

    engine: str
    scenario: Scenario
    status: str
    reason: str
    result: RunResult | None = None
    """The run the playback shows: the first one, or the clean rerun of a cell that passed."""
    runs: int = 0
    violated: int = 0
    seconds: float = 0.0

    @property
    def playback_name(self) -> str:
        return f"{self.engine}-{self.scenario.name}"

    def document(self) -> dict[str, Any]:
        violation = self.result.violation if self.result is not None else None
        finding = self.status == documents.STATUS_FINDING
        return documents.cell(
            self.engine,
            self.scenario.name,
            self.status,
            self.reason,
            tier=documents.TIER_ENGINE,
            invariant=violation.invariant if finding and violation is not None else None,
            seeds=self.runs,
            playback=self.playback_name if self.result is not None else None,
        )


@dataclass(slots=True)
class EngineCheckResult:
    options: EngineCheckOptions
    cells: list[EngineCell] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    wall_seconds: float = 0.0

    @property
    def findings(self) -> list[EngineCell]:
        return [cell for cell in self.cells if cell.status == documents.STATUS_FINDING]

    @property
    def exit_code(self) -> int:
        return EXIT_INVARIANT_VIOLATION if self.findings else EXIT_OK

    def matrix_document(self, generated_at: str | None = None) -> dict[str, Any]:
        engines = []
        for name in self.options.engines:
            info = {"name": name, "version": self.versions.get(name, VERSION_UNKNOWN)}
            if name in self.notes:
                info["note"] = self.notes[name]
            engines.append(info)
        seen = {cell.scenario.name for cell in self.cells}
        scenarios = [
            {"name": s.name, "title": s.title, "description": s.description} for s in SCENARIOS if s.name in seen
        ]
        cells = [cell.document() for cell in self.cells]
        return documents.matrix_document(engines, scenarios, cells, generated_at=generated_at)

    def playbacks(self) -> dict[str, dict[str, Any]]:
        return {
            cell.playback_name: documents.playback_document(cell.result, cell.scenario.name, tier=documents.TIER_ENGINE)
            for cell in self.cells
            if cell.result is not None
        }

    def publish(self, evidence_dir: Path, generated_at: str | None = None) -> Path:
        """Write ``matrix.json`` and ``playbacks/<engine>-<scenario>.json``."""
        playbacks = evidence_dir / "playbacks"
        playbacks.mkdir(parents=True, exist_ok=True)
        for name, document in self.playbacks().items():
            (playbacks / f"{name}.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
        target = evidence_dir / "matrix.json"
        target.write_text(json.dumps(self.matrix_document(generated_at), indent=1) + "\n", encoding="utf-8")
        return target


@contextmanager
def local_stack(state_root: Path) -> Iterator[Stack]:
    """The local stack on free ports under ``state_root``, stopped on exit."""
    stack = Stack(
        StackConfig(state_root=state_root, tie_to_parent=True), RequestMeter(), SystemClock(), binaries=find_binaries()
    )
    try:
        stack.up()
        yield stack
    finally:
        stack.down()


def maintenance_outcomes(result: RunResult) -> dict[str, int]:
    """How the maintenance runs of one scenario ended, by outcome."""
    counts: dict[str, int] = {}
    for step in result.steps:
        if step["lane"] == LANE_MAINTAINER and step["outcome"] != "ok":
            counts[str(step["outcome"])] = counts.get(str(step["outcome"]), 0) + 1
    return counts


def unsupported_operations(result: RunResult) -> list[str]:
    unsupported = OutcomeKind.UNSUPPORTED.value
    return sorted({str(s["op"]) for s in result.steps if s["lane"] == LANE_MAINTAINER and s["outcome"] == unsupported})


class _Matrix:
    def __init__(self, stack: Stack, options: EngineCheckOptions, work_dir: Path) -> None:
        self._stack = stack
        self._options = options
        self._work_dir = work_dir
        self._count = 0

    def _once(self, engine: str, scenario: Scenario) -> RunResult:
        self._count += 1
        return run_engine_script(
            self._stack,
            f"cell{self._count:04d}",
            [engine, engine],
            WorldConfig(seed=self._options.seed, sample_every=1),
            scenario.script(self._options.scale),
            sandbox=self._work_dir / f"cell{self._count:04d}",
        )

    def cell(self, engine: str, scenario: Scenario) -> EngineCell:
        started = time.perf_counter_ns()
        try:
            first = self._once(engine, scenario)
        except EnvironmentProblemError as err:
            return EngineCell(engine, scenario, documents.STATUS_NOT_RUN, f"the engine could not be run: {err}")
        results = [first]
        violation = first.violation
        while violation is not None and len(results) < self._options.reproductions:
            results.append(self._once(engine, scenario))
            if results[-1].violation is None or results[-1].violation.invariant != violation.invariant:
                break
        seconds = round((time.perf_counter_ns() - started) / 1e9, 1)
        status, reason = self._judge(results)
        violated = sum(1 for result in results if result.violation is not None)
        shown = results[-1] if status == documents.STATUS_PASS else first
        return EngineCell(engine, scenario, status, reason, shown, len(results), violated, seconds)

    def _judge(self, results: Sequence[RunResult]) -> tuple[str, str]:
        first = results[0]
        violation = first.violation
        if violation is None:
            outcomes = maintenance_outcomes(first)
            operations = ", ".join(unsupported_operations(first))
            if outcomes and set(outcomes) == {OutcomeKind.UNSUPPORTED.value}:
                return documents.STATUS_UNSUPPORTED, f"the engine offers none of: {operations}"
            tally = ", ".join(f"{count} {outcome}" for outcome, count in sorted(outcomes.items()))
            reason = f"no invariant violated in {len(first.steps)} steps; maintenance runs ended: {tally or 'none'}"
            if operations:
                reason += f" (not offered: {operations})"
            return documents.STATUS_PASS, reason
        same = [r for r in results if r.violation is not None and r.violation.invariant == violation.invariant]
        if len(same) >= self._options.reproductions:
            return (
                documents.STATUS_FINDING,
                f"{violation.invariant} in {len(same)} of {len(results)} runs: {violation.summary}",
            )
        observation = (
            f"observation, not a finding: {violation.invariant} was violated in {len(same)} of {len(results)} "
            f"run(s) and did not repeat {self._options.reproductions} times in a row: {violation.summary}"
        )
        if results[-1].violation is None:
            _status, passed = self._judge(results[-1:])
            return documents.STATUS_PASS, f"{passed}; {observation}"
        return documents.STATUS_NOT_RUN, observation


def run_engine_check(options: EngineCheckOptions | None = None, *, stack: Stack | None = None) -> EngineCheckResult:
    """Run the matrix. Without ``stack`` a local stack is started for the duration."""
    chosen = options if options is not None else EngineCheckOptions()
    scenarios = [scenario_named(name) for name in chosen.scenarios] if chosen.scenarios is not None else list(SCENARIOS)
    result = EngineCheckResult(chosen)
    started = time.perf_counter_ns()
    own_work = chosen.work_dir is None
    with tempfile.TemporaryDirectory(prefix="tidewater-engines-") as temporary:
        work_dir = Path(temporary) if own_work or chosen.work_dir is None else chosen.work_dir
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            if stack is not None:
                _fill(result, _Matrix(stack, chosen, work_dir), scenarios)
            else:
                with local_stack(work_dir / "stack") as started_stack:
                    _fill(result, _Matrix(started_stack, chosen, work_dir), scenarios)
        except (BinariesMissingError, TidewaterError) as err:
            done = {(cell.engine, cell.scenario.name) for cell in result.cells}
            reason = f"the local stack is not available: {type(err).__name__}: {err}"
            result.cells.extend(
                EngineCell(engine, scenario, documents.STATUS_NOT_RUN, reason)
                for engine in chosen.engines
                for scenario in scenarios
                if (engine, scenario.name) not in done
            )
    result.wall_seconds = round((time.perf_counter_ns() - started) / 1e9, 1)
    return result


def _fill(result: EngineCheckResult, matrix: _Matrix, scenarios: Sequence[Scenario]) -> None:
    for engine in result.options.engines:
        for scenario in scenarios:
            cell = matrix.cell(engine, scenario)
            result.cells.append(cell)
            if cell.result is not None:
                result.versions[engine] = cell.result.engine_version
            elif engine not in result.versions:
                result.notes[engine] = cell.reason
