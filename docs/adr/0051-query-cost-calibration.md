# 0051: Query-cost calibration on one thread, with a fixed term kept out of the coefficients

Status: accepted

## Context

`cost.json` publishes `per_file_open_ms`, `per_mb_scan_ms` and `fit_r2`. They are to come
from a least-squares fit over layouts that differ in file count and bytes scanned. The
project has no numpy, and the schema has two coefficients and no slot for an intercept.

A first calibration scanned each layout with DuckDB's default threads. Its raw output
(`python -m bench calibrate`, three scans per layout, on a loaded machine) showed one large
file scanning slower than the same rows in four files, because a parallel reader spreads
files over threads. File count then lowers wall time before it raises it, and a model that
is linear in file count cannot describe that; the fit was poor and the per-file term was
close to zero.

## Decision

- Layouts: a grid of file counts by row counts, the same generated rows in every layout,
  zstd parquet on local disk. The grid sizes are constants in `bench/calibrate.py`.
- Query: a DuckDB aggregate that reads every column, with `SET threads = 1`.
- Time of a layout: the median of `2 * runs + 1` scans.
- Fit: ordinary least squares of `ms = fixed + files * a + MiB * b`, solved from the
  normal equations by Gaussian elimination with partial pivoting (`bench/stats.py`). `a`
  and `b` are published as the two coefficients, R squared as `fit_r2`, and the fixed term
  in the `note` text with the number of layouts.
- The note and `docs/COST_MODEL.md` state that local disk understates the per-request
  latency of an object store.
- `requests_per_file_read` and `requests_per_file_write` are not fitted. They are counted
  in the engine tier from proxy records and keep the model defaults until that suite runs.

## Rejected alternatives

- Fit through the origin: the fixed cost of a query would be pushed into the per-file
  term.
- Default threads: see the context; the result depends on the core count more than on the
  layout.
- Calibrating through the local S3 gateway: loopback latency is not object-store latency
  either, and it would tie the model tier suite to the service stack.
- Adding a dependency for the solver: three unknowns do not justify one, and
  `pyproject.toml` is not owned by this workstream.

## Consequences

- The coefficients describe single-thread work on this machine. Wall time for a parallel
  reader is lower, and per-file cost against a real object store is higher.
- A low `fit_r2` is published as it is. On a busy machine single scans vary; more runs
  give more scans per layout.
- Calibrating against a real store needs credentials and a network and is left for a
  later record.
