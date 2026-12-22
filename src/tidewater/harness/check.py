"""``tidewater check``: the curated scenarios plus seeded scheduler runs against one engine.

The CLI wires ``run_check``; everything here is plain functions and data. A failing run is
minimized, written to ``out/repro/<id>/`` and its warehouse kept; passing warehouses are
deleted as soon as they pass.
"""

from __future__ import annotations

import dataclasses
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK
from tidewater.harness import documents
from tidewater.harness.minimize import DEFAULT_MAX_TESTS, minimize
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.repro import ReproSpec, emit_repro
from tidewater.harness.retention import Retention
from tidewater.harness.run import RunResult, invariants_of, load_factory, run_script
from tidewater.harness.scenarios import (
    DEFAULT_SCALE,
    SCENARIOS,
    Scenario,
    Sizing,
    scenario_named,
)
from tidewater.harness.scheduler import SchedulerConfig, scheduled_script
from tidewater.harness.workloads import PROFILES
from tidewater.harness.world import EngineFactory, World, WorldConfig

SEEDED_SCENARIO = "seeded-schedules"
SEEDED_TITLE = "Seeded schedules"
ENGINE_TIER_REASON = "the engine tier runs through harness.engine_check.run_engine_check, on the local stack"


@dataclass(frozen=True, slots=True)
class CheckOptions:
    """Where a check works and how hard it tries. ``engine_specs`` name the factories as
    ``module:function`` so that reproduction scripts can load them again."""

    engine_specs: tuple[str, ...]
    out_dir: Path = Path("out")
    work_dir: Path | None = None
    scale: int = DEFAULT_SCALE
    row_factor: int = 1
    target_file_size_bytes: int | None = None
    steps_per_seed: int = 60
    first_seed: int = 1
    profiles: tuple[str, ...] = tuple(sorted(PROFILES))
    minimize_tests: int = DEFAULT_MAX_TESTS
    readers: tuple[str, ...] = WorldConfig().readers
    faults: bool = False
    """Whether the seeded schedules arm faults."""
    on_step: Callable[[Mapping[str, Any]], None] | None = None
    """Hears of each step of the runs, not of the replays that make a failure smaller."""


@dataclass(frozen=True, slots=True)
class CheckedRun:
    """One scenario or one seeded run, with where its evidence went when it failed."""

    name: str
    scenario: Scenario | None
    seed: int
    result: RunResult
    repro_dir: Path | None = None
    kept_warehouse: Path | None = None

    @property
    def playback_name(self) -> str:
        return f"{self.result.engine}-{self.name}"

    @property
    def missing(self) -> list[str]:
        """The parts of the scenario's declared subject that did not occur in the run."""
        if self.scenario is None or not self.result.passed:
            return []
        return self.scenario.missing(self.result.facts)


EXIT_NOT_EXERCISED = 1
"""No invariant was violated, but a scenario's subject did not occur: the run proves nothing."""


@dataclass(slots=True)
class CheckResult:
    engine: str
    engine_version: str
    tier: documents.Tier
    scenarios: list[CheckedRun] = field(default_factory=list)
    seeded: list[CheckedRun] = field(default_factory=list)
    not_run: dict[str, str] = field(default_factory=dict)
    target_file_size_bytes: int = documents.DEFAULT_TARGET_FILE_SIZE_BYTES
    """The target the scenarios' compactions asked for; published with the time-lapse."""

    @property
    def failures(self) -> list[CheckedRun]:
        return [run for run in (*self.scenarios, *self.seeded) if not run.result.passed]

    @property
    def not_exercised(self) -> list[CheckedRun]:
        return [run for run in self.scenarios if run.missing]

    @property
    def exit_code(self) -> int:
        if self.failures:
            return EXIT_INVARIANT_VIOLATION
        return EXIT_NOT_EXERCISED if self.not_exercised else EXIT_OK

    def cells(self) -> list[dict[str, Any]]:
        """Matrix cells: one per scenario, plus one for all seeded runs together."""
        cells = [self._cell(run, seeds=1) for run in self.scenarios]
        cells.extend(
            documents.cell(self.engine, name, documents.CellStatus.NOT_RUN, reason, tier=self.tier)
            for name, reason in self.not_run.items()
        )
        if self.seeded:
            failed = next((run for run in self.seeded if not run.result.passed), None)
            cells.append(self._cell(failed if failed is not None else self.seeded[0], seeds=len(self.seeded)))
        return cells

    def _cell(self, run: CheckedRun, *, seeds: int) -> dict[str, Any]:
        scenario = run.scenario.name if run.scenario is not None else SEEDED_SCENARIO
        violation = run.result.violation
        if violation is None:
            reason = f"no invariant violated in {len(run.result.steps)} steps"
            status = documents.CellStatus.NOT_EXERCISED if run.missing else documents.CellStatus.PASS
            if run.missing:
                reason = f"the subject of the scenario did not occur ({', '.join(run.missing)}); {reason}"
            cell = documents.cell(self.engine, scenario, status, reason, tier=self.tier, seeds=seeds)
            if run.scenario is not None:
                cell["subject"] = run.scenario.subject
            if run.missing:
                cell["missing"] = run.missing
            return cell
        fired = ", ".join(invariants_of(run.result.violations))
        return documents.cell(
            self.engine,
            scenario,
            documents.CellStatus.FINDING,
            f"{fired}: {violation.summary}",
            tier=self.tier,
            invariant=violation.invariant,
            seeds=seeds,
            playback=run.playback_name,
        )

    def matrix_document(self, generated_at: str | None = None) -> dict[str, Any]:
        scenarios = [
            {"name": s.name, "title": s.title, "description": s.description}
            for s in SCENARIOS
            if any(run.scenario is s for run in self.scenarios) or s.name in self.not_run
        ]
        if self.seeded:
            scenarios.append({"name": SEEDED_SCENARIO, "title": SEEDED_TITLE})
        engines = [{"name": self.engine, "version": self.engine_version}]
        return documents.matrix_document(engines, scenarios, self.cells(), generated_at=generated_at)

    def playbacks(self) -> dict[str, dict[str, Any]]:
        """Playback documents by file name: every scenario, and every failing seeded run."""
        runs = [*self.scenarios, *(run for run in self.seeded if not run.result.passed)]
        return {
            run.playback_name: documents.playback_document(
                run.result, run.scenario.name if run.scenario is not None else run.name, tier=self.tier
            )
            for run in runs
        }

    def scenario_documents(self) -> dict[str, dict[str, Any]]:
        return {
            run.playback_name: documents.scenario_document(
                run.result,
                name=run.scenario.name,
                title=run.scenario.title,
                description=run.scenario.description,
                focus_partition=run.scenario.focus_partition,
                target_file_size_bytes=self.target_file_size_bytes,
                tier=self.tier,
            )
            for run in self.scenarios
            if run.scenario is not None
        }


def _idle(world: World) -> None:
    """A script that does nothing: used to learn the engine's name and version."""
    del world


class _Runner:
    """Runs one warehouse at a time and deals with what it leaves behind."""

    def __init__(self, engines: Sequence[EngineFactory], options: CheckOptions, work_dir: Path) -> None:
        self._engines = engines
        self._options = options
        self._work_dir = work_dir
        self._retention = Retention(options.out_dir / "failures")
        self._duckdb = DuckDBReader()
        self._count = 0

    def close(self) -> None:
        self._duckdb.close()

    def run(self, name: str, scenario: Scenario | None, seed: int, script: Any, *, frames: bool) -> CheckedRun:
        self._count += 1
        config = WorldConfig(seed=seed, record_frames=frames, readers=self._options.readers)
        root = self._work_dir / f"run-{self._count:05d}"

        def told(world: World) -> None:
            world.on_step = self._options.on_step
            script(world)

        result = run_script(root, self._engines, config, told, duckdb_reader=self._duckdb)
        if result.passed:
            self._retention.passed(root)
            return CheckedRun(name, scenario, seed, result)
        return self._failed(name, scenario, seed, result, config)

    def _failed(
        self, name: str, scenario: Scenario | None, seed: int, result: RunResult, config: WorldConfig
    ) -> CheckedRun:
        violation = result.violation
        if violation is None:
            raise UsageError("a failing run has a violation")
        kept = self._retention.failed(result.root, f"{result.engine}-{name}")
        replay_config = dataclasses.replace(config, record_frames=False)
        smallest = minimize(
            self._work_dir / f"minimize-{self._count:05d}",
            self._engines,
            replay_config,
            result.ops,
            violation.invariant,
            duckdb_reader=self._duckdb,
            max_tests=self._options.minimize_tests,
        )
        spec = ReproSpec(self._options.engine_specs, replay_config, violation.invariant, smallest.ops)
        repro_dir = emit_repro(self._options.out_dir / "repro", spec, smallest.result)
        self._retention.passed(self._work_dir / f"minimize-{self._count:05d}")
        return CheckedRun(name, scenario, seed, result, repro_dir=repro_dir, kept_warehouse=kept)


def run_check(
    engine_factory: EngineFactory | None,
    scenarios: Sequence[str] | None,
    seeds: int,
    tier: documents.Tier = documents.Tier.MODEL,
    *,
    options: CheckOptions,
) -> CheckResult:
    """Run the named scenarios (all seven when None) and ``seeds`` seeded schedules.

    ``engine_factory`` may be None; the engines are then loaded from
    ``options.engine_specs``. The first engine is the one under test; a second one, when
    given, is the other maintainer of the two-maintainers scenario.
    """
    engines = [load_factory(spec) for spec in options.engine_specs]
    if engine_factory is not None:
        engines = [engine_factory, *engines[1:]]
    if not engines:
        raise UsageError("a check needs an engine factory or an engine spec")
    chosen = [scenario_named(name) for name in scenarios] if scenarios is not None else list(SCENARIOS)
    work_dir = options.work_dir if options.work_dir is not None else Path(tempfile.mkdtemp(prefix="tidewater-check-"))
    runner = _Runner(engines, options, work_dir)
    try:
        return _run(runner, chosen, seeds, tier, options=options)
    finally:
        runner.close()
        if options.work_dir is None:
            Retention(options.out_dir / "failures").passed(work_dir)


def _run(
    runner: _Runner, chosen: Sequence[Scenario], seeds: int, tier: documents.Tier, *, options: CheckOptions
) -> CheckResult:
    if tier == documents.Tier.ENGINE:
        probe = runner.run("probe", None, 0, _idle, frames=False)
        result = CheckResult(probe.result.engine, probe.result.engine_version, tier)
        result.not_run = {scenario.name: ENGINE_TIER_REASON for scenario in chosen}
        return result
    sizing = Sizing(options.scale, options.row_factor, options.target_file_size_bytes)
    runs = [
        runner.run(scenario.name, scenario, options.first_seed, scenario.script(sizing), frames=True)
        for scenario in chosen
    ]
    seeded: list[CheckedRun] = []
    for offset in range(seeds):
        seed = options.first_seed + offset
        profile = options.profiles[offset % len(options.profiles)]
        config = SchedulerConfig(profile=profile, steps=options.steps_per_seed, faults=options.faults)
        seeded.append(runner.run(f"seed-{seed}-{profile}", None, seed, scheduled_script(seed, config), frames=False))
    first = (runs or seeded or [runner.run("probe", None, 0, _idle, frames=False)])[0]
    result = CheckResult(first.result.engine, first.result.engine_version, tier, runs, seeded)
    if options.target_file_size_bytes is not None:
        result.target_file_size_bytes = options.target_file_size_bytes
    return result
