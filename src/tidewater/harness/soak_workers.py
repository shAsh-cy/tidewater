"""A soak over several worker processes: the split of the bounds and the merged document.

Each worker runs ``run_soak`` on its own seed range and with its share of the step budget.
The published document holds totals over the workers and the wall time of the whole soak: the
sum over its parts, one per start, of the time to the last seed any worker finished in it.

A worker goes on in a fresh process after a number of seeds and stops at a memory limit. Both
are a second line of defence: a worker is not expected to grow (docs/adr/0140).
"""

from __future__ import annotations

import fcntl
import hashlib
import shutil
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.harness import documents
from tidewater.harness.processes import worker_processes
from tidewater.harness.reference import REFERENCE_SPEC
from tidewater.harness.run import load_factory
from tidewater.harness.soak import (
    STOPPED_BY_STEPS,
    STOPPED_BY_TIME,
    STOPPED_FOR_A_NEW_PROCESS,
    Part,
    SeedRecord,
    SoakConfig,
    SoakResult,
    read_progress,
    run_soak,
)

SEEDS_PER_WORKER = 10_000_000
SEEDS_PER_PROCESS = 100
MAX_MEMORY_MIB = 1024
"""Several times what a worker holds (docs/adr/0140)."""
PACKAGE = Path(__file__).resolve().parents[1]


@dataclass(frozen=True, slots=True)
class SoakBounds:
    """What ``tidewater soak`` was asked for: the bounds in total and the number of processes."""

    max_steps: int
    max_seconds: float
    workers: int = 1
    max_memory_mib: int = MAX_MEMORY_MIB
    """For each worker."""


@dataclass(frozen=True, slots=True)
class WorkersResult:
    """Every worker's result and the wall time of the whole soak."""

    results: tuple[SoakResult, ...]
    wall_seconds: float

    @property
    def failures(self) -> list[SeedRecord]:
        return [record for result in self.results for record in result.records if record.invariants]

    def document(self, generated_at: str) -> dict[str, Any]:
        return merged_document(self.results, self.wall_seconds, generated_at)


def worker_configs(bounds: SoakBounds) -> list[SoakConfig]:
    """One config per worker: an equal share of the steps, rounded up, and a seed range of its own."""
    if min(bounds.workers, bounds.max_steps, bounds.max_memory_mib) < 1 or bounds.max_seconds <= 0:
        raise UsageError("--workers, --max-steps and --max-memory must be at least 1 and --max-seconds above 0")
    share = -(-bounds.max_steps // bounds.workers)
    base = SoakConfig(
        max_steps=share,
        max_seconds=bounds.max_seconds,
        max_memory_mib=bounds.max_memory_mib,
        seeds_per_process=SEEDS_PER_PROCESS if bounds.workers > 1 else None,
    )
    return [replace(base, first_seed=1 + index * SEEDS_PER_WORKER) for index in range(bounds.workers)]


def code_version() -> str:
    """A digest of the Python files of the package, uncommitted changes included."""
    digest = hashlib.sha256()
    for path in sorted(PACKAGE.rglob("*.py")):
        digest.update(f"{path.relative_to(PACKAGE)}\0".encode() + path.read_bytes() + b"\0")
    return digest.hexdigest()


@contextmanager
def sole_user(directory: Path, *, waiting: bool = False) -> Iterator[None]:
    """No other soak has ``directory`` during the block. The system takes the lock back when the
    process ends, however it ends. ``waiting`` is for a lock whose holder is about to end."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if waiting else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UsageError(f"another soak is running in {directory}; wait for it or name another --out") from error
        yield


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


@dataclass(frozen=True, slots=True)
class SoakDirectories:
    """``out`` has the progress to go on from; ``failures`` the warehouses of failing seeds."""

    out: Path
    failures: Path

    def worker(self, index: int) -> Path:
        return self.out / f"worker-{index}"

    def work(self, index: int) -> Path:
        return self.worker(index) / "work"


def run_worker(config: SoakConfig, directories: SoakDirectories, index: int) -> SoakResult:
    engines = [load_factory(REFERENCE_SPEC), load_factory(REFERENCE_SPEC)]
    root = directories.worker(index)
    # A worker of a soak that was killed ends with it, but not in the same instant.
    with sole_user(root, waiting=True):
        progress = root / "progress.jsonl"
        return run_soak(engines, config, directories.work(index), progress, failures_dir=directories.failures)


def run_workers(configs: list[SoakConfig], directories: SoakDirectories) -> list[SoakResult]:
    """One worker runs in this process; more run in fresh processes, each on its own seed range.
    However it ends, no warehouse of an unfinished seed is left."""
    try:
        if len(configs) == 1:
            return [run_worker(configs[0], directories, 0)]
        return _run_processes(configs, directories)
    finally:
        for index in range(len(configs)):
            shutil.rmtree(directories.work(index), ignore_errors=True)


def _run_processes(configs: list[SoakConfig], directories: SoakDirectories) -> list[SoakResult]:
    results: dict[int, SoakResult] = {}
    with worker_processes() as start:

        def launch(index: int) -> Future[SoakResult]:
            pool = start(1)
            future = pool.submit(run_worker, configs[index], directories, index)
            pool.shutdown(wait=False)  # the process ends with its only task and gives its memory back
            return future

        running = {launch(index): index for index in range(len(configs))}
        while running:
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                index, result = running.pop(future), future.result()
                if result.stopped_by == STOPPED_FOR_A_NEW_PROCESS:
                    running[launch(index)] = index
                else:
                    results[index] = result
    return [results[index] for index in range(len(configs))]


def run_bounded(bounds: SoakBounds, directories: SoakDirectories) -> WorkersResult:
    """Run the soak the bounds describe against the reference engine, or go on with it."""
    part = Part(code_version(), bounds.workers, time.perf_counter_ns())
    configs = [replace(config, part=part) for config in worker_configs(bounds)]
    refuse_other_progress(directories.out, part)
    results = run_workers(configs, directories)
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
