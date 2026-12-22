"""A soak over several worker processes: the split of the bounds and the merged document.

Each worker runs ``run_soak`` on its own seed range and with its share of the step budget.
The published document holds totals over the workers and the wall time of the whole soak: the
sum over its parts, one per start, of the time to the last seed any worker finished in it.
"""

from __future__ import annotations

import hashlib
import multiprocessing
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.harness import documents
from tidewater.harness.reference import REFERENCE_SPEC
from tidewater.harness.run import load_factory
from tidewater.harness.soak import (
    STOPPED_BY_STEPS,
    STOPPED_BY_TIME,
    Part,
    SoakConfig,
    SoakResult,
    read_progress,
    run_soak,
)

SEEDS_PER_WORKER = 10_000_000
PACKAGE = Path(__file__).resolve().parents[1]


@dataclass(frozen=True, slots=True)
class SoakBounds:
    """What ``tidewater soak`` was asked for: the bounds in total and the number of processes."""

    max_steps: int
    max_seconds: float
    workers: int = 1


@dataclass(frozen=True, slots=True)
class WorkersResult:
    """Every worker's result and the wall time of the whole soak."""

    results: tuple[SoakResult, ...]
    wall_seconds: float

    def document(self, generated_at: str) -> dict[str, Any]:
        return merged_document(self.results, self.wall_seconds, generated_at)


def worker_configs(bounds: SoakBounds) -> list[SoakConfig]:
    """One config per worker: an equal share of the steps, rounded up, and a seed range of its own."""
    if bounds.workers < 1 or bounds.max_steps < 1 or bounds.max_seconds <= 0:
        raise UsageError("--workers and --max-steps must be at least 1 and --max-seconds above 0")
    share = -(-bounds.max_steps // bounds.workers)
    base = SoakConfig(max_steps=share, max_seconds=bounds.max_seconds, cores=1)
    return [replace(base, first_seed=1 + index * SEEDS_PER_WORKER) for index in range(bounds.workers)]


def code_version() -> str:
    """A digest of the Python files of the package, uncommitted changes included."""
    digest = hashlib.sha256()
    for path in sorted(PACKAGE.rglob("*.py")):
        digest.update(f"{path.relative_to(PACKAGE)}\0".encode() + path.read_bytes() + b"\0")
    return digest.hexdigest()


def refuse_other_progress(out: Path, part: Part) -> None:
    """Steps are added to earlier ones only if one figure can hold for both."""
    for path in sorted(out.glob("worker-*/progress.jsonl")):
        for earlier in {record.part for record in read_progress(path)}:
            if earlier is None:
                reason = "do not say on which code they ran and how long they took"
            elif earlier.code != part.code:
                reason = "ran on another version of the code"
            elif earlier.workers != part.workers:
                reason = f"ran with {earlier.workers} worker(s), not {part.workers}"
            else:
                continue
            raise UsageError(f"seeds in {path} {reason}; name another directory with --out to start a new soak")


def elapsed_seconds(results: Sequence[SoakResult]) -> float:
    """The wall time in which the recorded seeds ran. The workers of a part ran side by side."""
    parts: dict[Part | None, float] = {}
    for record in (record for result in results for record in result.records):
        parts[record.part] = max(parts.get(record.part, 0.0), record.ended)
    return sum(parts.values())


def run_worker(config: SoakConfig, out: Path, index: int) -> SoakResult:
    engines = [load_factory(REFERENCE_SPEC), load_factory(REFERENCE_SPEC)]
    root = out / f"worker-{index}"
    return run_soak(engines, config, root / "work", root / "progress.jsonl", failures_dir=out / "failures")


def run_workers(configs: list[SoakConfig], out: Path) -> list[SoakResult]:
    """One worker runs in this process; more run in fresh processes, each on its own seed range."""
    if len(configs) == 1:
        return [run_worker(configs[0], out, 0)]
    with ProcessPoolExecutor(max_workers=len(configs), mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(run_worker, config, out, index) for index, config in enumerate(configs)]
        return [future.result() for future in futures]


def run_bounded(bounds: SoakBounds, out: Path) -> WorkersResult:
    """Run the soak the bounds describe against the reference engine, or go on with it."""
    part = Part(code_version(), bounds.workers, time.perf_counter_ns())
    configs = [replace(config, part=part) for config in worker_configs(bounds)]
    refuse_other_progress(out, part)
    results = run_workers(configs, out)
    return WorkersResult(tuple(results), elapsed_seconds(results))


def merged_document(results: tuple[SoakResult, ...], wall_seconds: float, generated_at: str) -> dict[str, Any]:
    """One soak document for all workers: totals over workers, wall time, one core per worker."""
    reasons = {result.stopped_by for result in results}
    stopped_by = STOPPED_BY_STEPS if reasons == {STOPPED_BY_STEPS} else sorted(reasons - {STOPPED_BY_STEPS})[0]
    return documents.soak_document(
        steps=sum(result.steps for result in results),
        seeds=sum(len(result.records) for result in results),
        violations=sum(result.violations for result in results),
        seconds=wall_seconds,
        cores=len(results),
        workloads=results[0].workloads,
        stopped_by=stopped_by if stopped_by else STOPPED_BY_TIME,
        generated_at=generated_at,
    )
