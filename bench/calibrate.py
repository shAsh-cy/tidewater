"""Suite ``calibrate``: fit the query-time model on this machine.

The model is ``query ms = fixed + files * per_file_open_ms + MiB * per_mb_scan_ms``. A grid
of layouts holds the same kind of rows in different numbers of parquet files and different
total sizes on local disk. Each layout is scanned by DuckDB on one thread with an aggregate
that reads every column; the time of a layout is the median of its scans. The two
coefficients and the fixed term come from ordinary least squares over the grid.

One thread, because the model describes work, not wall time on a particular core count: a
parallel reader spreads files over threads, which on this grid made one large file slower
than four smaller ones and hid both terms (docs/adr/0051).

Local disk has no per-request latency, so ``per_file_open_ms`` here understates what an
object store adds for every file (docs/COST_MODEL.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from bench.model import day_of, generate_rows
from bench.raw import RawLog
from bench.stats import Fit, fit_two_terms, summarize
from bench.suite import Options, SuiteOutput, scratch, timed
from tidewater.adapters.duck import sql_literal
from tidewater.core.units import MIB
from tidewater.iceberg.datafile import DEFAULT_COMPRESSION

FULL_FILES = (1, 4, 16, 64, 256)
FULL_ROWS = (100_000, 400_000, 1_200_000)
QUICK_FILES = (1, 4, 8)
QUICK_ROWS = (2_000, 8_000)
SCAN_SQL = "SELECT count(*), sum(k), sum(amount), max(v), max(ts) FROM read_parquet([{files}])"


@dataclass(frozen=True, slots=True)
class LayoutPoint:
    """One layout of the grid and its measured scan time."""

    files: int
    rows: int
    total_bytes: int
    scan_ms: float


def write_layout(connection: Any, directory: Path, files: int, rows: int) -> list[Path]:
    """Write ``rows`` generated rows as ``files`` parquet files of equal row counts."""
    directory.mkdir(parents=True)
    table: pa.Table = generate_rows(connection, day_of(0), 0, rows)
    per_file = max(1, rows // files)
    paths = []
    for number in range(files):
        length = per_file if number < files - 1 else rows - per_file * (files - 1)
        path = directory / f"part-{number:05d}.parquet"
        pq.write_table(table.slice(number * per_file, length), path, compression=DEFAULT_COMPRESSION)
        paths.append(path)
    return paths


def scan_ms(connection: Any, paths: list[Path]) -> float:
    listed = ", ".join(sql_literal(str(path)) for path in paths)
    seconds, _ = timed(lambda: connection.execute(SCAN_SQL.format(files=listed)).fetchall())
    return seconds * 1000


def scans_per_layout(runs: int) -> int:
    """An odd number of scans, more than the runs: a scan is cheap and the median steadier."""
    return 2 * runs + 1


def measure_grid(options: Options, raw: RawLog, root: Path) -> list[LayoutPoint]:
    file_counts, row_counts = (QUICK_FILES, QUICK_ROWS) if options.quick else (FULL_FILES, FULL_ROWS)
    connection = duckdb.connect()
    connection.execute("SET threads = 1")
    points: list[LayoutPoint] = []
    scans = scans_per_layout(options.runs)
    try:
        for rows in row_counts:
            for files in file_counts:
                paths = write_layout(connection, root / f"layout-{rows}-{files}", files, rows)
                scan_ms(connection, paths)
                times = [scan_ms(connection, paths) for _ in range(scans)]
                point = LayoutPoint(files, rows, sum(path.stat().st_size for path in paths), summarize(times).median)
                raw.add("calibrate.layout", 0, files=files, rows=rows, total_bytes=point.total_bytes, scan_ms=times)
                points.append(point)
    finally:
        connection.close()
    return points


def fit_points(points: list[LayoutPoint]) -> Fit:
    return fit_two_terms(
        [float(point.files) for point in points],
        [point.total_bytes / MIB for point in points],
        [point.scan_ms for point in points],
    )


def coefficients(points: list[LayoutPoint], fit: Fit, runs: int) -> dict[str, float | str]:
    total_bytes = sum(point.total_bytes for point in points)
    total_rows = sum(point.rows for point in points)
    note = (
        f"least squares over {fit.points} layouts on local disk, DuckDB full-scan aggregate on one thread, "
        f"median of {scans_per_layout(runs)} scans per layout; fixed term {fit.intercept:.3f} ms per query "
        "is not part of the two coefficients; local disk understates object-store per-request latency"
    )
    return {
        "per_file_open_ms": fit.a,
        "per_mb_scan_ms": fit.b,
        "fit_r2": fit.r2,
        "avg_row_bytes": total_bytes / total_rows,
        "note": note,
    }


def run(options: Options, raw: RawLog) -> SuiteOutput:
    with scratch(options, "calibrate") as root:
        points = measure_grid(options, raw, root)
    fit = fit_points(points)
    raw.add("calibrate.fit", 0, intercept_ms=fit.intercept, per_file_open_ms=fit.a, per_mb_scan_ms=fit.b, r2=fit.r2)
    return SuiteOutput(coefficients=coefficients(points, fit, options.runs))
