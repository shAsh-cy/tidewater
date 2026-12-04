"""Statistics for the benchmark suites: median, minimum and maximum, ratios and a least-squares fit."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from tidewater.core.errors import UsageError


@dataclass(frozen=True, slots=True)
class Stat:
    """Median, minimum and maximum of one measure over the runs."""

    median: float
    min: float
    max: float

    def to_dict(self) -> dict[str, float]:
        return {"median": self.median, "min": self.min, "max": self.max}


def summarize(values: Sequence[float]) -> Stat:
    if not values:
        raise UsageError("a statistic needs at least one value")
    return Stat(float(statistics.median(values)), float(min(values)), float(max(values)))


def ratio(measured: Stat, floor: Stat) -> float | None:
    """Median over median, or None when the floor's median is zero."""
    if floor.median <= 0:
        return None
    return measured.median / floor.median


def met_target(value: float | None, target: float | None) -> bool | None:
    """Whether ``value`` is at most ``target``; None when either is unknown."""
    if value is None or target is None:
        return None
    return value <= target


def median_abs(values: Sequence[float | None]) -> float | None:
    """Median of the absolute values that are defined, or None when none is."""
    defined = [abs(value) for value in values if value is not None]
    return float(statistics.median(defined)) if defined else None


@dataclass(frozen=True, slots=True)
class Fit:
    """``y = intercept + a * x1 + b * x2`` fitted by least squares, with its R squared."""

    intercept: float
    a: float
    b: float
    r2: float
    points: int


def _solve3(matrix: list[list[float]], vector: list[float]) -> tuple[float, float, float]:
    """Solve a 3 by 3 linear system by Gaussian elimination with partial pivoting."""
    rows = [[*matrix[i], vector[i]] for i in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda r: abs(rows[r][column]))
        if abs(rows[pivot][column]) < 1e-12:
            raise UsageError("the fit is singular: the layouts do not vary files and bytes independently")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for other in range(3):
            if other != column:
                factor = rows[other][column] / rows[column][column]
                rows[other] = [value - factor * base for value, base in zip(rows[other], rows[column], strict=True)]
    return rows[0][3] / rows[0][0], rows[1][3] / rows[1][1], rows[2][3] / rows[2][2]


def fit_two_terms(x1: Sequence[float], x2: Sequence[float], y: Sequence[float]) -> Fit:
    """Ordinary least squares of ``y`` on ``x1`` and ``x2`` with an intercept.

    R squared is ``1 - SS_residual / SS_total``; 1.0 when ``y`` is constant and fitted exactly.
    Raises UsageError for fewer than four points or a singular design.
    """
    count = len(y)
    if not (len(x1) == len(x2) == count) or count < 4:
        raise UsageError("the fit needs at least four points with both terms")
    columns = ([1.0] * count, [float(v) for v in x1], [float(v) for v in x2])
    normal = [[sum(p * q for p, q in zip(left, right, strict=True)) for right in columns] for left in columns]
    moments = [sum(p * float(q) for p, q in zip(column, y, strict=True)) for column in columns]
    intercept, a, b = _solve3(normal, moments)
    mean = sum(float(v) for v in y) / count
    predicted = [intercept + a * p + b * q for p, q in zip(columns[1], columns[2], strict=True)]
    residual = sum((float(actual) - guess) ** 2 for actual, guess in zip(y, predicted, strict=True))
    total = sum((float(actual) - mean) ** 2 for actual in y)
    r2 = 1.0 - residual / total if total > 0 else (1.0 if residual < 1e-18 else 0.0)
    return Fit(intercept, a, b, r2, count)
