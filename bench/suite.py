"""What every benchmark suite takes and returns, and helpers to time and shape results."""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict, Unpack

from bench.raw import RawLog
from bench.stats import Stat, met_target, ratio, summarize


@dataclass(frozen=True, slots=True)
class Options:
    """How a suite is run. ``quick`` means small tables, for tests; ``work_dir`` holds the tables."""

    runs: int
    quick: bool
    work_dir: Path


@dataclass(slots=True)
class SuiteOutput:
    """What one suite contributes to the evidence documents.

    ``results`` are ``BenchResult`` objects, ``operations`` are ``CostOperation`` objects,
    ``coefficients`` are entries of ``Cost.coefficients`` and ``engines`` is the engine
    comparison (None when the suite does not produce it).
    """

    results: list[dict[str, Any]] = field(default_factory=list)
    operations: list[dict[str, Any]] = field(default_factory=list)
    coefficients: dict[str, float | str] = field(default_factory=dict)
    engines: list[dict[str, Any]] | None = None


@contextmanager
def scratch(options: Options, name: str) -> Iterator[Path]:
    """A fresh directory under the work directory, removed afterwards."""
    path = options.work_dir / name
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


Suite = Callable[[Options, RawLog], SuiteOutput]


def timed[T](call: Callable[[], T]) -> tuple[float, T]:
    """Run ``call`` and return (elapsed seconds, its result)."""
    started = time.perf_counter_ns()
    result = call()
    return (time.perf_counter_ns() - started) / 1e9, result


def median_by_key(samples: Sequence[Mapping[str, float]]) -> dict[str, float]:
    """Median of each key over the runs. Every sample must carry the same keys."""
    if not samples:
        return {}
    return {key: summarize([sample[key] for sample in samples]).median for key in samples[0]}


class Judgement(TypedDict, total=False):
    """What a measured statistic is judged against, and what it breaks down into."""

    floor: Sequence[float] | None
    """The measurements of the floor. Without one a target applies to the measured median."""
    target_ratio: float | None
    stages: Mapping[str, float] | None


def bench_result(
    result_id: str, label: str, unit: str, values: Sequence[float], **judgement: Unpack[Judgement]
) -> dict[str, Any]:
    """A ``BenchResult``: the measured statistic, and against a floor its ratio and verdict."""
    floor, target_ratio, stages = judgement.get("floor"), judgement.get("target_ratio"), judgement.get("stages")
    stat = summarize(values)
    floor_stat: Stat | None = summarize(floor) if floor is not None else None
    against = ratio(stat, floor_stat) if floor_stat is not None else None
    judged = against if floor_stat is not None else stat.median
    result: dict[str, Any] = {
        "id": result_id,
        "label": label,
        "suite": result_id.partition(".")[0],
        "unit": unit,
        "stat": stat.to_dict(),
        "floor": floor_stat.to_dict() if floor_stat is not None else None,
        "ratio_to_floor": against,
        "target_ratio": target_ratio,
        "met": met_target(judged, target_ratio),
    }
    if stages:
        result["stages"] = dict(stages)
    return result
