"""The engine-tier matrix: every curated scenario against every engine, on the local stack.

One stack is started for the whole matrix; every run gets its own warehouse. A violated
invariant is run again in fresh warehouses, and it becomes a ``finding`` only when the same
invariant is violated every time (three runs by default). A violation that did not repeat
makes the cell ``observed`` and its playback is kept. A run without a violation passes only
when the scenario's declared subject occurred (``Scenario.needs``); otherwise the cell is
``not_exercised``. Neither of the two is published as a pass.

The ambiguous-commit scenario also runs each of its faults on its own (``COMMIT_FAULTS``).
A finding there needs a fault after which the REST specification leaves the commit state
unknown; a violation that occurs only after an answer the client may read as a failure is
published as ``observed`` (docs/adr/0039).
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from tidewater.core.errors import EnvironmentProblemError, TidewaterError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK, OutcomeKind
from tidewater.harness import documents
from tidewater.harness.engine_world import (
    ENGINES,
    FACT_CRASH_AS_CONFLICT,
    TIDEWATER,
    EngineWorld,
    run_engine_script,
)
from tidewater.harness.invariants import Violation
from tidewater.harness.run import RunResult, Script
from tidewater.harness.scenarios import (
    COMMIT_FAULTS,
    DEFAULT_SCALE,
    FACT_MEANINGS,
    MEANING_UNKNOWN,
    SCENARIOS,
    CommitFault,
    Driver,
    Scenario,
    Sizing,
    guarded,
    missing_facts,
    one_commit_fault,
    scenario_named,
)
from tidewater.harness.timeline import Lane
from tidewater.harness.world import WorldConfig
from tidewater.meter.meter import RequestMeter
from tidewater.report.disclosure import PENDING, cell_violates, disclosure, public_findings, withhold
from tidewater.report.documents import keep_withheld, write_document
from tidewater.stack.config import BinariesMissingError, StackConfig, find_binaries
from tidewater.stack.stack import Stack
from tidewater.store.clock import SystemClock

DEFAULT_REPRODUCTIONS = 3
VERSION_UNKNOWN = "unknown"
FAULTS_SEPARATELY = "ambiguous-commit"
"""The scenario whose faults are also run one at a time."""
FACT_INTERMEDIATE = "intermediate-snapshots"
ENGINE_LABELS: Mapping[str, str] = {
    "pyiceberg": (
        "Tidewater's overwrite recipe executed with PyIceberg (docs/adr/0043); PyIceberg ships no "
        "maintenance of its own, so this row does not judge PyIceberg's maintenance"
    ),
}
CRASH_NOTE = (
    "in this tier the crash is replaced by a definite conflict on every commit of the run, so a failed "
    "run is tested here, not a crashed one (docs/adr/0036)"
)
_RANK: Mapping[str, int] = {
    documents.CellStatus.PASS: 0,
    documents.CellStatus.NOT_EXERCISED: 1,
    documents.CellStatus.OBSERVED: 2,
    documents.CellStatus.FINDING: 3,
}


@dataclass(frozen=True, slots=True)
class EngineCheckOptions:
    engines: tuple[str, ...] = tuple(ENGINES)
    scenarios: tuple[str, ...] | None = None
    scale: int = DEFAULT_SCALE
    row_factor: int = 1
    target_file_size_bytes: int | None = None
    seed: int = 1
    reproductions: int = DEFAULT_REPRODUCTIONS
    """How many runs in a row must violate the same invariant before it is called a finding."""
    work_dir: Path | None = None

    @property
    def sizing(self) -> Sizing:
        return Sizing(self.scale, self.row_factor, self.target_file_size_bytes)


@dataclass(frozen=True, slots=True)
class Judgement:
    """What a series of runs of one script says."""

    status: documents.CellStatus
    reason: str
    shown: RunResult
    """The run whose playback is kept: the first violating run, or the first run."""
    invariant: str | None = None
    missing: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FaultRuns:
    """The runs of the scenario with one commit fault alone."""

    fault: CommitFault
    fired: bool
    runs: int
    violated: int
    judgement: Judgement

    def document(self) -> dict[str, Any]:
        return {
            "fault": self.fault.name,
            "meaning": self.fault.meaning,
            "fired": self.fired,
            "violated": self.violated,
            "runs": self.runs,
            "invariant": self.judgement.shown.violation.invariant if self.judgement.shown.violation else None,
        }

    def line(self) -> str:
        told = [] if self.fired else ["the fault did not fire"]
        violation = self.judgement.shown.violation
        if violation is not None:
            told.insert(0, f"{violation.invariant} in {self.violated} of {self.runs} run(s)")
        return f"{self.fault.name}: {', '.join(told) or 'no violation'}"


@dataclass(frozen=True, slots=True)
class EngineCell:
    """One engine against one scenario. ``runs`` counts every run of the cell."""

    engine: str
    scenario: Scenario
    status: documents.CellStatus
    reason: str
    result: RunResult | None = None
    """The run the playback shows: the first violating run, or the first run."""
    runs: int = 0
    violated: int = 0
    seconds: float = 0.0
    invariant: str | None = None
    missing: tuple[str, ...] = ()
    faults: tuple[FaultRuns, ...] = ()

    @property
    def playback_name(self) -> str:
        return f"{self.engine}-{self.scenario.name}"

    def document(self) -> dict[str, Any]:
        document = documents.cell(
            self.engine,
            self.scenario.name,
            self.status,
            self.reason,
            tier=documents.Tier.ENGINE,
            invariant=self.invariant,
            seeds=self.runs,
            playback=self.playback_name if self.result is not None else None,
        )
        document["subject"] = self.scenario.subject
        if self.missing:
            document["missing"] = list(self.missing)
        if self.faults:
            document["faults"] = [runs.document() for runs in self.faults]
        return document


@dataclass(slots=True)
class EngineCheckResult:
    options: EngineCheckOptions
    cells: list[EngineCell] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    wall_seconds: float = 0.0

    @property
    def findings(self) -> list[EngineCell]:
        return [cell for cell in self.cells if cell.status == documents.CellStatus.FINDING]

    @property
    def exit_code(self) -> int:
        return EXIT_INVARIANT_VIOLATION if self.findings else EXIT_OK

    def gate_exit_code(self, *, reference_only: bool) -> int:
        """The exit code of a gate. With ``reference_only`` a finding in another engine does not fail it.

        Such a finding is a published result (docs/adr/0008), not a defect of this repository.
        """
        if not reference_only:
            return self.exit_code
        own = [cell for cell in self.findings if cell.engine == TIDEWATER]
        return EXIT_INVARIANT_VIOLATION if own else EXIT_OK

    def matrix_document(self, generated_at: str | None = None) -> dict[str, Any]:
        engines = []
        for name in self.options.engines:
            info = {"name": name, "version": self.versions.get(name, VERSION_UNKNOWN)}
            note = "; ".join(filter(None, [ENGINE_LABELS.get(name), self.notes.get(name), self._observed(name)]))
            if note:
                info["note"] = note
            engines.append(info)
        seen = {cell.scenario.name for cell in self.cells}
        scenarios = [
            {"name": s.name, "title": s.title, "description": s.description} for s in SCENARIOS if s.name in seen
        ]
        cells = [cell.document() for cell in self.cells]
        return documents.matrix_document(engines, scenarios, cells, generated_at=generated_at)

    def _observed(self, engine: str) -> str:
        """One observation per engine about intermediate snapshots, with where it was first seen."""
        seen = [
            (cell, cell.result.facts.get(FACT_INTERMEDIATE, 0))
            for cell in self.cells
            if cell.engine == engine and cell.result is not None
        ]
        total = sum(count for _cell, count in seen)
        if total == 0:
            return ""
        first = next(cell for cell, count in seen if count)
        return (
            f"observation: {total} snapshot(s) in the kept runs were committed together with a later snapshot of "
            "the same catalog commit and never headed a ref. Such intermediate snapshots are not compared with "
            f"the model; every other snapshot is compared. First seen in {first.scenario.name}"
        )

    def playbacks(self) -> dict[str, dict[str, Any]]:
        return {
            cell.playback_name: documents.playback_document(cell.result, cell.scenario.name, tier=documents.Tier.ENGINE)
            for cell in self.cells
            if cell.result is not None
        }

    def pending(self, cell: EngineCell) -> bool:
        """Whether the details of the violation in ``cell`` are withheld (docs/adr/0125)."""
        if not cell_violates(cell.document()):
            return False
        version = self.versions.get(cell.engine, VERSION_UNKNOWN)
        return disclosure((cell.engine, version, cell.scenario.name), public_findings()) == PENDING

    def keep_withheld(self, disclosures: Path) -> None:
        """Write the full records of the pending violations and publish nothing."""
        for document in (*self.playbacks().values(), self.matrix_document()):
            keep_withheld(disclosures, withhold(document, public_findings())[1])

    def publish(self, evidence_dir: Path, disclosures: Path, generated_at: str | None = None) -> Path:
        """Write ``matrix.json`` and ``playbacks/<engine>-<scenario>.json``.

        The full records of pending violations go to ``disclosures``.
        """
        for name, document in self.playbacks().items():
            write_document(evidence_dir / "playbacks" / f"{name}.json", document, disclosures=disclosures)
        return write_document(evidence_dir / "matrix.json", self.matrix_document(generated_at), disclosures=disclosures)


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
        if step["lane"] == Lane.MAINTAINER and step["outcome"] != "ok":
            counts[str(step["outcome"])] = counts.get(str(step["outcome"]), 0) + 1
    return counts


def unsupported_operations(result: RunResult) -> list[str]:
    unsupported = OutcomeKind.UNSUPPORTED.value
    return sorted({str(s["op"]) for s in result.steps if s["lane"] == Lane.MAINTAINER and s["outcome"] == unsupported})


def supported_needs(scenario: Scenario, result: RunResult) -> list[str]:
    """The scenario's needs without those of operations the engine does not offer."""
    absent = unsupported_operations(result)
    return [need for need in scenario.needs if need.partition(":")[0] not in absent]


def missing_words(missing: Sequence[str]) -> str:
    return "; ".join(f"not seen: {FACT_MEANINGS.get(need.partition('>=')[0], need)} ({need})" for need in missing)


def judge(results: Sequence[RunResult], needs: Sequence[str], reproductions: int) -> Judgement:
    """Finding, observed, not exercised, unsupported or pass, from the runs of one script."""
    first = results[0]
    violating = next((result for result in results if result.violation is not None), None)
    if violating is None or violating.violation is None:
        return _clean(first, needs)
    violation = violating.violation
    same = [r for r in results if r.violation is not None and r.violation.invariant == violation.invariant]
    if violating is first and len(same) >= reproductions:
        reason = f"{violation.invariant} in {len(same)} of {len(results)} runs: {violation.summary}"
        return Judgement(documents.CellStatus.FINDING, reason, first, violation.invariant)
    reason = (
        f"{violation.invariant} was violated in {len(same)} of {len(results)} run(s) and did not repeat "
        f"{reproductions} times in a row, so it is not a finding: {violation.summary}"
    )
    return Judgement(documents.CellStatus.OBSERVED, reason, violating, violation.invariant)


def _clean(result: RunResult, needs: Sequence[str]) -> Judgement:
    outcomes = maintenance_outcomes(result)
    operations = ", ".join(unsupported_operations(result))
    if outcomes and set(outcomes) == {OutcomeKind.UNSUPPORTED.value}:
        return Judgement(documents.CellStatus.UNSUPPORTED, f"the engine offers none of: {operations}", result)
    tally = ", ".join(f"{count} {outcome}" for outcome, count in sorted(outcomes.items()))
    reason = f"no invariant violated in {len(result.steps)} steps; maintenance runs ended: {tally or 'none'}"
    if operations:
        reason += f" (not offered: {operations})"
    if result.facts.get(FACT_CRASH_AS_CONFLICT):
        reason += f"; {CRASH_NOTE}"
    missing = tuple(missing_facts_of(result, needs))
    if missing:
        told = f"the subject of the scenario did not occur: {missing_words(missing)}; {reason}"
        return Judgement(documents.CellStatus.NOT_EXERCISED, told, result, missing=missing)
    return Judgement(documents.CellStatus.PASS, reason, result)


def missing_facts_of(result: RunResult, needs: Sequence[str]) -> list[str]:
    return missing_facts(needs, result.facts)


def judge_fault(runs: FaultRuns) -> tuple[documents.CellStatus, str]:
    """The status one fault's runs give the cell.

    A repeated violation is a finding only after an answer that leaves the commit state
    unknown. After an answer the client may read as a failure it is an observation.
    """
    status = runs.judgement.status
    if not runs.fired and runs.violated == 0:
        return documents.CellStatus.NOT_EXERCISED, runs.line()
    if status == documents.CellStatus.FINDING and runs.fault.meaning != MEANING_UNKNOWN:
        return (
            documents.CellStatus.OBSERVED,
            f"{runs.line()} (the REST specification lets a client treat this answer as a failed commit, so "
            "this fault alone is an observation and does not make the cell a finding)",
        )
    if status in (documents.CellStatus.UNSUPPORTED, documents.CellStatus.NOT_EXERCISED):
        return documents.CellStatus.PASS, runs.line()
    return status, runs.line()


def _fault_body(fault: CommitFault, scale: int, driver: Driver) -> None:
    one_commit_fault(fault)(driver, scale)


class _Matrix:
    def __init__(self, stack: Stack, options: EngineCheckOptions, work_dir: Path) -> None:
        self._stack = stack
        self._options = options
        self._work_dir = work_dir
        self._count = 0

    def _once(self, engine: str, script: Script) -> RunResult:
        self._count += 1
        name = f"cell{self._count:04d}"
        config = WorldConfig(seed=self._options.seed, sample_every=1)
        world = EngineWorld(self._stack, name, [engine, engine], config, sandbox=self._work_dir / name)
        return run_engine_script(world, script)

    def _series(self, engine: str, script: Script, ran: list[RunResult]) -> list[RunResult]:
        """One run, and as many more as it takes to see whether a violation repeats.

        Each is added to ``ran`` when it has ended, so a later run that cannot be judged hides none.
        """
        results: list[RunResult] = []
        while len(results) < self._options.reproductions:
            results.append(self._once(engine, script))
            ran.append(results[-1])
            first, last = results[0].violation, results[-1].violation
            if first is None or last is None or last.invariant != first.invariant:
                break
        return results

    def _fault(self, engine: str, fault: CommitFault, ran: list[RunResult]) -> FaultRuns:
        results = self._series(
            engine, guarded(partial(_fault_body, fault, self._options.sizing.scale), self._options.sizing), ran
        )
        judgement = judge(results, (), self._options.reproductions)
        fired = any(result.facts.get(fault.fact, 0) > 0 for result in results)
        return FaultRuns(fault, fired, len(results), len(_violating(results)), judgement)

    def cell(self, engine: str, scenario: Scenario) -> EngineCell:
        started = time.perf_counter_ns()
        ran: list[RunResult] = []
        faults: tuple[FaultRuns, ...] = ()
        try:
            results = self._series(engine, scenario.script(self._options.sizing), ran)
            judgement = judge(results, supported_needs(scenario, results[0]), self._options.reproductions)
            if scenario.name == FAULTS_SEPARATELY and judgement.status != documents.CellStatus.UNSUPPORTED:
                faults = tuple(self._fault(engine, fault, ran) for fault in COMMIT_FAULTS)
        except EnvironmentProblemError as err:
            return _not_judged(engine, scenario, ran, err)
        status, reason, shown, invariant = _combined(judgement, faults)
        seconds = round((time.perf_counter_ns() - started) / 1e9, 1)
        return EngineCell(
            engine,
            scenario,
            status,
            reason,
            shown,
            len(ran),
            len(_violating(ran)),
            seconds,
            invariant,
            judgement.missing,
            faults,
        )


def _violating(ran: Sequence[RunResult]) -> list[Violation]:
    return [result.violation for result in ran if result.violation is not None]


def _not_judged(
    engine: str, scenario: Scenario, ran: Sequence[RunResult], problem: EnvironmentProblemError
) -> EngineCell:
    """The cell when one of its runs could not be judged. A violation seen before that is told, and
    the cell carries its invariant: that is what the writer withholds it by (docs/adr/0125)."""
    reason = f"the engine could not be run: {problem}"
    seen = _violating(ran)
    if seen:
        reason += (
            f"; before that {seen[0].invariant} was violated, and {len(seen)} of {len(ran)} judged run(s) "
            f"had a violation: {seen[0].summary}"
        )
    invariant = seen[0].invariant if seen else None
    return EngineCell(
        engine,
        scenario,
        documents.CellStatus.NOT_RUN,
        reason,
        runs=len(ran),
        violated=len(seen),
        invariant=invariant,
    )


def _combined(
    judgement: Judgement, faults: Sequence[FaultRuns]
) -> tuple[documents.CellStatus, str, RunResult, str | None]:
    """The cell's status: the most serious of the whole scenario and each fault alone."""
    status, reason, shown, invariant = judgement.status, judgement.reason, judgement.shown, judgement.invariant
    lines = []
    for runs in faults:
        fault_status, line = judge_fault(runs)
        lines.append(line)
        if _RANK.get(fault_status, 0) > _RANK.get(status, 0):
            status, shown = fault_status, runs.judgement.shown
            invariant = runs.judgement.invariant
    if lines:
        reason = f"{reason}; each fault alone: {'; '.join(lines)}"
    return status, reason, shown, invariant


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
                EngineCell(engine, scenario, documents.CellStatus.NOT_RUN, reason)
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
            elif engine not in result.versions and cell.invariant is None:
                result.notes[engine] = cell.reason
