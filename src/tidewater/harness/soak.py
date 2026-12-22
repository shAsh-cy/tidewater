"""The soak: seeded runs across all workloads with faults on, bounded by steps and by time.

Progress is appended to a JSONL file, one line per finished seed. A soak started again with
the same file skips the seeds already there and adds to their totals, so an interrupted run
can be resumed. A line says which part of the soak it is of and when in that part the seed
ended, so the time of a part that was killed is known up to its last seed. Elapsed
time is measured with ``time.perf_counter_ns``.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.harness import documents
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.retention import Retention
from tidewater.harness.run import invariants_of, run_script
from tidewater.harness.scheduler import SchedulerConfig, scheduled_script
from tidewater.harness.workloads import PROFILES
from tidewater.harness.world import EngineFactory, WorldConfig

STOPPED_BY_STEPS = "steps"
STOPPED_BY_TIME = "time"
STOPPED_BY_VIOLATION = "interrupted"


@dataclass(frozen=True, slots=True)
class Part:
    """One start of a soak: the code and the number of workers, and when it began, the same for each worker."""

    code: str
    workers: int
    started_ns: int


@dataclass(frozen=True, slots=True)
class SoakConfig:
    max_steps: int = 2_000
    max_seconds: float = 60.0
    steps_per_seed: int = 60
    first_seed: int = 1
    workloads: tuple[str, ...] = tuple(sorted(PROFILES))
    faults: bool = True
    pyiceberg_append_percent: int = 10
    stop_at_violation: bool = False
    readers: tuple[str, ...] = WorldConfig().readers
    cores: int = 1
    part: Part | None = None


@dataclass(frozen=True, slots=True)
class SeedRecord:
    seed: int
    workload: str
    steps: int
    seconds: float
    invariants: tuple[str, ...]
    part: Part | None = None
    ended: float = 0.0
    """Seconds from the start of the part to the end of this seed."""

    def to_json(self) -> dict[str, Any]:
        part = {"part": asdict(self.part), "ended": self.ended} if self.part else {}
        return {
            **part,
            "seed": self.seed,
            "workload": self.workload,
            "steps": self.steps,
            "seconds": self.seconds,
            "invariants": list(self.invariants),
        }

    @staticmethod
    def from_json(raw: dict[str, Any]) -> SeedRecord:
        return SeedRecord(
            seed=int(raw["seed"]),
            workload=str(raw["workload"]),
            steps=int(raw["steps"]),
            seconds=float(raw["seconds"]),
            invariants=tuple(raw["invariants"]),
            part=Part(**raw["part"]) if "part" in raw else None,
            ended=float(raw.get("ended", 0.0)),
        )


@dataclass(frozen=True, slots=True)
class SoakResult:
    records: tuple[SeedRecord, ...]
    stopped_by: str
    workloads: tuple[str, ...]
    cores: int

    @property
    def steps(self) -> int:
        return sum(record.steps for record in self.records)

    @property
    def seconds(self) -> float:
        return sum(record.seconds for record in self.records)

    @property
    def violations(self) -> int:
        return sum(1 for record in self.records if record.invariants)

    def document(self, generated_at: str | None = None) -> dict[str, Any]:
        return documents.soak_document(
            steps=self.steps,
            seeds=len(self.records),
            violations=self.violations,
            seconds=self.seconds,
            cores=self.cores,
            workloads=self.workloads,
            stopped_by=self.stopped_by,
            generated_at=generated_at,
        )


def read_progress(path: Path) -> list[SeedRecord]:
    """Records of seeds already finished. A torn last line (an interrupted write) is ignored."""
    if not path.is_file():
        return []
    records: list[SeedRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            records.append(SeedRecord.from_json(json.loads(line)))
        except (ValueError, KeyError, TypeError):
            continue
    return records


def _append(path: Path, record: SeedRecord) -> None:
    """Add a line, on its own even after a line that a killed run left torn."""
    with path.open("a+b") as handle:
        if handle.tell():
            handle.seek(-1, os.SEEK_END)
            if handle.read() != b"\n":
                handle.write(b"\n")
        handle.write(json.dumps(record.to_json(), sort_keys=True).encode() + b"\n")


def _stop_reason(records: Sequence[SeedRecord], config: SoakConfig) -> str | None:
    if config.stop_at_violation and any(record.invariants for record in records):
        return STOPPED_BY_VIOLATION
    if sum(record.steps for record in records) >= config.max_steps:
        return STOPPED_BY_STEPS
    if sum(record.seconds for record in records) >= config.max_seconds:
        return STOPPED_BY_TIME
    return None


def run_soak(
    engines: Sequence[EngineFactory],
    config: SoakConfig,
    work_dir: Path,
    progress_path: Path,
    *,
    failures_dir: Path | None = None,
) -> SoakResult:
    """Run seeds until a bound is reached. Failing warehouses are kept, passing ones removed."""
    if not config.workloads:
        raise UsageError("a soak needs at least one workload")
    work_dir = work_dir.resolve()  # the local store takes absolute locations only
    records = read_progress(progress_path)
    done = {record.seed for record in records}
    retention = Retention(failures_dir if failures_dir is not None else work_dir / "failures")
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    duckdb_reader = DuckDBReader()
    seed = config.first_seed
    try:
        while (stopped_by := _stop_reason(records, config)) is None:
            if seed not in done:
                record = _one_seed(engines, config, seed, _Site(work_dir, retention, duckdb_reader))
                if config.part:
                    ended = (time.perf_counter_ns() - config.part.started_ns) / 1e9
                    record = replace(record, part=config.part, ended=round(ended, 4))
                records.append(record)
                _append(progress_path, record)
            seed += 1
    finally:
        duckdb_reader.close()
    return SoakResult(tuple(records), stopped_by, config.workloads, config.cores)


@dataclass(frozen=True, slots=True)
class _Site:
    """Where the seeds of one soak run work and what they share."""

    work_dir: Path
    retention: Retention
    duckdb_reader: DuckDBReader


def _one_seed(engines: Sequence[EngineFactory], config: SoakConfig, seed: int, site: _Site) -> SeedRecord:
    workload = config.workloads[seed % len(config.workloads)]
    schedule = SchedulerConfig(
        profile=workload,
        steps=config.steps_per_seed,
        faults=config.faults,
        pyiceberg_append_percent=config.pyiceberg_append_percent,
    )
    root = site.work_dir / f"seed-{seed}"
    shutil.rmtree(root, ignore_errors=True)
    started = time.perf_counter_ns()
    world = WorldConfig(seed=seed, readers=config.readers)
    result = run_script(root, engines, world, scheduled_script(seed, schedule), duckdb_reader=site.duckdb_reader)
    seconds = round((time.perf_counter_ns() - started) / 1e9, 4)
    if result.passed:
        site.retention.passed(root)
    else:
        site.retention.failed(root, f"soak-seed-{seed}-{workload}")
    return SeedRecord(seed, workload, len(result.steps), seconds, tuple(invariants_of(result.violations)))
