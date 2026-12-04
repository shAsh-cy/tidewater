"""Running suites and publishing what they measured."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from bench import calibrate, cost, memory, metadata, rewrite
from bench.evidence import write_evidence
from bench.machine import machine_details
from bench.raw import RawLog
from bench.suite import Options, Suite, SuiteOutput
from tidewater.core.errors import UsageError
from tidewater.core.protocols import Clock
from tidewater.report.build import timestamp
from tidewater.report.documents import RAW_DIR

MODEL_SUITES: Mapping[str, Suite] = {
    "rewrite": rewrite.run,
    "plan": metadata.run_plan,
    "orphans": metadata.run_orphans,
    "memory": memory.run,
    "calibrate": calibrate.run,
    "cost": cost.run,
}
"""Suites that need no service: local files and a SQLite catalog."""


@dataclass(frozen=True, slots=True)
class SuiteRun:
    name: str
    seconds: float
    output: SuiteOutput
    raw_path: Path


def run_suites(
    names: Sequence[str], suites: Mapping[str, Suite], options: Options, evidence_dir: Path, clock: Clock
) -> list[SuiteRun]:
    """Run the named suites in order, write their raw output and merge their results into the evidence."""
    unknown = [name for name in names if name not in suites]
    if unknown or not names:
        raise UsageError(f"unknown suite(s) {unknown}; known: {', '.join(suites)}")
    options.work_dir.mkdir(parents=True, exist_ok=True)
    generated_at = timestamp(clock.now_ms())
    done: list[SuiteRun] = []
    for name in names:
        raw = RawLog(name, options.runs, options.quick, timestamp(clock.now_ms()))
        started = time.perf_counter_ns()
        output = suites[name](options, raw)
        seconds = (time.perf_counter_ns() - started) / 1e9
        done.append(SuiteRun(name, seconds, output, raw.write(evidence_dir / RAW_DIR, seconds)))
    machine = machine_details(options.work_dir)
    write_evidence(evidence_dir, [run.output for run in done], machine, options.runs, generated_at)
    return done
