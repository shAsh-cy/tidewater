# Benchmarks

Every number on this page is written by `python -m bench` from the files under `evidence/`.
The regions between `generated` markers are replaced on every run; nothing in them is typed
by hand. To reproduce: `uv run python -m bench all --runs 5` (or one suite by name:
`rewrite`, `plan`, `orphans`, `memory`, `calibrate`, `cost`, `engines`). `--quick` runs each
suite once on small tables and exists for the tests; its numbers are not for publishing.
`python -m bench report` rebuilds the summary, the bundle and this page from the evidence
that exists without running anything.

The decisions behind the method are recorded in `docs/adr/0050-benchmark-method.md`.

## Machine

<!-- generated:benchmark-machine -->
Not generated: `evidence/benchmarks.json` does not exist.
<!-- /generated:benchmark-machine -->

The load average was recorded when each suite started, and again with every raw record in
`evidence/raw/*.jsonl.gz`. Other work on the machine moves every timing on this page; read
the minimum and maximum next to the median.

<!-- generated:benchmark-runs -->
Not generated: `evidence/raw/` holds no raw benchmark output.
<!-- /generated:benchmark-runs -->

## Method

Each benchmark runs the stated number of times and reports the median, the minimum and the
maximum. Targets are relative to floors that are measured in the same run on the same
inputs, floor first, then the engine. A ratio is the engine's median over the floor's
median. A missed target is published as missed.

The model tier is used for everything except the engine comparison: a PyIceberg SqlCatalog
on SQLite, table files on local disk, and a counting store in front of them. The clock is
manual and identifiers are seeded, so the tables are the same on every run; only elapsed
time varies. The catalog's own `metadata.json` requests are not counted, which matches the
cost model and the engine tier, where they arrive on a separate proxy listener.

### Rewrite time per group (`rewrite.*`)

A table with one partition of equally sized parquet files (zstd) is built for every run,
once without deletes and once with every tenth row removed by a position delete file.

- Floor: DuckDB `COPY (SELECT * FROM read_parquet([...])) TO ... (FORMAT parquet,
  COMPRESSION zstd)` over the same input files, with DuckDB's default thread count and no
  deletes. The variant with deletes uses the same floor, so its ratio includes the cost of
  applying the deletes.
- Measured: the wall time of the READ and WRITE phases of the engine's one rewrite group.
  Planning, validation, manifest writing and the commit are not part of the ratio, because
  the floor does none of them. They are reported as stages below.
- The engine streams record batches on one thread; the floor uses every core DuckDB
  chooses to use. The ratio therefore also measures that difference.

Stages, in seconds, median over the runs:

<!-- generated:benchmark-stages -->
Not generated: `evidence/benchmarks.json` does not exist.
<!-- /generated:benchmark-stages -->

How the stages are separated: `plan`, `validate` and `cleanup` are the wall time of those
phases of the run. `read` is the summed latency of the GET requests that fetch input and
delete files. `upload` is the summed latency of the PUT requests that store output files.
`decode_delete_encode` is the rest of the READ and WRITE phases: parquet decoding, delete
application and parquet encoding run batch by batch in one loop and cannot be separated
without changing the engine, so they are published as one merged stage.
`manifest_write` is the meter's manifest stage minus the validation phase, and `commit` is
the COMMIT phase minus `manifest_write` (the catalog call and reloading the table).

### Requests per compaction (`rewrite.requests_*`)

Measured: Class A plus Class B requests the meter recorded for the compaction. Floor: the
computed minimum for the same group from `tidewater.meter.cost.minimum_requests` (one GET
per input and delete file, one for the manifest list and one for a manifest; one PUT per
output file, one manifest and one manifest list). What the engine sends beyond the minimum
are repeated reads of the manifest list and manifests (plan, validation and commit each
read metadata they do not share) and HEAD requests before writing.

### Plan time (`plan.time`)

One table with many small files, position deletes and many manifests is built once.

- Floor: fetch the manifest list and every manifest of the current snapshot and decode
  their entries, through the same store, and do nothing with them.
- Measured: `planner.plan` for compaction over the same table.
- The table state is loaded from the catalog once, before timing, and handed to both sides,
  so no catalog time is in either number. Both are warmed once before the timed runs.

### Orphan scan (`orphans.scan`)

The same kind of table, with unreferenced objects added under its data directory.

- Floor: list the table location and compute the reachable set.
- Measured: the engine's orphan scan (listing, reachable set, candidate selection and the
  safety checks), as a dry run. The catalog is pinned as for the plan benchmark.

### Rewrite peak memory (`memory.*`)

Each run builds a fresh table and starts two fresh Python processes
(`bench/memory_child.py`). The baseline process imports the engine, opens the catalog and
loads the table's current snapshot with all of its manifests. The rewrite process does the
same and then compacts the whole partition as one group into files of the target size.
What is measured is `VmHWM` from `/proc/self/status` at the end of each process: the peak
resident set size, which includes memory the allocator has not returned. The published
figure is the rewrite peak minus the baseline peak, in units of the target file size.

## Results

<!-- generated:benchmarks -->
Not generated: `evidence/benchmarks.json` does not exist.
<!-- /generated:benchmarks -->

A ratio is the measured median over the floor's median. "no target" means the value is
published without a pass mark.

## Missed targets

<!-- generated:benchmark-missed-targets -->
Not generated: `evidence/benchmarks.json` does not exist.
<!-- /generated:benchmark-missed-targets -->

## Engine comparison

This suite runs in the engine tier: local PostgreSQL, Lakekeeper and versitygw, with every
S3 request passing through the counting proxy on a listener per client. For every engine a
table with the same generated rows is written: PyIceberg appends many small files across
day partitions, then DuckDB deletes every tenth row, which leaves one position delete file
per data file. The small-file write setting is removed from the table before maintenance.
Each engine then compacts its own table with its default settings.

- `none` is the table with no maintenance.
- `pyiceberg` is the user recipe `table.overwrite(table.scan().to_arrow())`, because
  PyIceberg has no compaction API (ADR 0043).
- `spark` is not installed on this machine and is reported as not run.
- Requests are the engine's own, as counted on the `engine` listener of the proxy. Dollars
  price those requests with the R2 table and no free tier.
- Query latency is DuckDB through the `reader` listener over a fixed set: a full-scan
  aggregate, a filter on one day partition, and a point lookup by key. Each query runs once
  unrecorded and then three times; the figure for a run is the sum of the three medians.
- File counts come from the table's current snapshot. Delete files that remain after a
  rewrite are still referenced by the table metadata, whether or not they still apply.
- An engine that did not commit is shown with its own message.

<!-- generated:engine-comparison -->
Not generated: `evidence/benchmarks.json` does not exist.
<!-- /generated:engine-comparison -->

The tables are small so that one run takes seconds. On tables this small most of an
engine's wall time is process start and catalog round trips, and query latency is dominated
by per-file requests to a local gateway; neither says how the engines scale.

## Raw output

`evidence/raw/<suite>.jsonl.gz` holds one header line and one line per measurement, with the
one-minute load average when it was taken. Each file is capped; when the cap is reached the
newest records are dropped and the header says `truncated`. `python -m bench` prints the
size of `evidence/` against its budget after every run.
