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
| Item | Value |
|---|---|
| CPU | AMD Ryzen 7 7840HS w/ Radeon 780M Graphics |
| Cores visible | 6 |
| Memory (GB) | 11.7 |
| Disk | ext4 on /dev/sdd (mounted at /), 679 GiB free |
| OS | Linux 6.6.87.2-microsoft-standard-WSL2 |
| Runs per benchmark | 5 |
| Generated at | 2026-12-23T02:40:38Z |
<!-- /generated:benchmark-machine -->

The load average was recorded when each suite started, and again with every raw record in
`evidence/raw/*.jsonl.gz`. Other work on the machine moves every timing on this page; read
the minimum and maximum next to the median.

<!-- generated:benchmark-runs -->
| Suite | Runs | Load average at start (1, 5, 15 min) | Duration (s) | Raw records | Truncated | Started at |
|---|---|---|---|---|---|---|
| calibrate | 5 | 5.70, 14.6, 17.9 | 23.4 | 16 | no | 2026-12-23T02:42:34Z |
| cost | 5 | 4.80, 13.8, 17.6 | 6.59 | 4 | no | 2026-12-23T02:42:57Z |
| engines | 5 | 5.16, 13.6, 17.5 | 342 | 30 | no | 2026-12-23T02:43:05Z |
| memory | 5 | 8.16, 16.2, 18.6 | 38.9 | 5 | no | 2026-12-23T02:41:53Z |
| orphans | 5 | 10.8, 17.3, 18.9 | 19.2 | 6 | no | 2026-12-23T02:41:34Z |
| plan | 5 | 12.5, 18.1, 19.2 | 20.8 | 6 | no | 2026-12-23T02:41:12Z |
| rewrite | 5 | 19.6, 19.8, 19.8 | 34.2 | 10 | no | 2026-12-23T02:40:38Z |
| all suites |  |  | 485 |  |  |  |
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
| Id | plan (s) | read (s) | decode_delete_encode (s) | upload (s) | validate (s) | manifest_write (s) | commit (s) | cleanup (s) |
|---|---|---|---|---|---|---|---|---|
| `rewrite.no_deletes` | 0.00728 | 0.0305 | 0.885 | 0.0636 | 0.00177 | 0.0149 | 0.0408 | 1.86e-05 |
| `rewrite.with_deletes` | 0.00806 | 0.0302 | 0.976 | 0.0573 | 0.00229 | 0.0166 | 0.0419 | 2.15e-05 |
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
| Id | Measure | Unit | Median (min to max) | Floor, median (min to max) | Ratio | Target | Met |
|---|---|---|---|---|---|---|---|
| `rewrite.no_deletes` | Rewrite time per group, no deletes (decode, delete application and encode run in one streaming loop and are one stage) | s | 0.977 (0.877 to 1.12) | 0.423 (0.394 to 0.621) | 2.31x | at most 1.30 | no |
| `rewrite.requests_no_deletes` | Class A plus Class B requests per compaction, no deletes; the floor is the computed minimum | requests | 55 (55 to 55) | 53 (53 to 53) | 1.04x | at most 1.50 | yes |
| `rewrite.with_deletes` | Rewrite time per group, every tenth row deleted; the floor copies the same files without deletes (decode, delete application and encode run in one streaming loop and are one stage) | s | 1.07 (0.969 to 1.10) | 0.441 (0.404 to 0.511) | 2.42x | none | no target |
| `rewrite.requests_with_deletes` | Class A plus Class B requests per compaction, every tenth row deleted; the floor copies the same files without deletes; the floor is the computed minimum | requests | 59 (59 to 59) | 54 (54 to 54) | 1.09x | at most 1.50 | yes |
| `plan.time` | Plan time for compaction over 2000 data files in 88 manifests; the floor reads and decodes every manifest and does nothing else | s | 0.124 (0.112 to 0.137) | 0.0836 (0.0756 to 0.162) | 1.48x | at most 1.50 | yes |
| `orphans.scan` | Orphan scan over 2373 listed objects (100 orphans found); the floor lists the prefix and reads the reachable set | s | 0.327 (0.307 to 0.351) | 0.303 (0.267 to 0.386) | 1.08x | at most 1.30 | yes |
| `memory.rewrite_over_baseline` | Rewrite peak RSS minus baseline peak RSS, in units of the target file size (32 MiB) | x target file size | 4.18 (4.00 to 4.28) | n/a | n/a | at most 3 | no |
| `memory.baseline_rss` | Peak RSS of a process that imports and opens the table | MiB | 159 (158 to 159) | n/a | n/a | none | no target |
| `memory.rewrite_rss` | Peak RSS of a process that rewrites into 32 MiB files | MiB | 292 (287 to 295) | n/a | n/a | none | no target |
<!-- /generated:benchmarks -->

A ratio is the measured median over the floor's median. "no target" means the value is
published without a pass mark.

## Missed targets

<!-- generated:benchmark-missed-targets -->
- `rewrite.no_deletes` (Rewrite time per group, no deletes (decode, delete application and encode run in one streaming loop and are one stage)): measured 2.31x the floor; the target is at most 1.30. Missed.
- `memory.rewrite_over_baseline` (Rewrite peak RSS minus baseline peak RSS, in units of the target file size (32 MiB)): measured 4.18 x target file size; the target is at most 3. Missed.
<!-- /generated:benchmark-missed-targets -->

What the measurements say about a miss, where they say anything:

- Rewrite time: the stage table shows where the time is. Requests (`read`, `upload`) are a
  small part; the merged decode, delete and encode stage on one thread is the rest, against
  a floor that uses DuckDB's thread pool.
- Plan time: the floor only decodes manifests. The planner also groups files, matches
  delete files to data files and prices every action.
- Peak memory: the target file size in this benchmark is far below the engine default.
  Whether the memory above the baseline is fixed or grows with the target file size was
  not measured. The absolute figures are in the results table.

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
- `spark` is `rewrite_data_files` followed by `rewrite_position_delete_files`, both with their
  defaults (ADR 0133). Its JVM is started before the measured time. Where Spark is not
  installed the row is `not_run` and names what is missing.
- Requests are the engine's own, as counted on the `engine` listener of the proxy. Dollars
  price those requests with the R2 table and no free tier.
- Query latency is DuckDB through the `reader` listener over a fixed set: a full-scan
  aggregate, a filter on one day partition, and a point lookup by key. Each query runs once
  unrecorded and then three times; the figure for a run is the sum of the three medians.
- File counts come from the table's current snapshot. Delete files that remain after a
  rewrite are still referenced by the table metadata, whether or not they still apply.
- An engine that did not commit is shown with its own message.

<!-- generated:engine-comparison -->
| Engine | Status | Wall s | Data files | Delete files | Manifests after | Class A | Class B | Dollars at R2 prices | Bytes written | Query ms before | Query ms after | Engine's message |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| none | ran | 0 (0 to 0) | 196 to 196 | 196 to 196 | 2 | 0 | 0 | 0.000000 | 0 | 108 (68.8 to 150) | 108 (68.8 to 150) |  |
| pyiceberg | ran | 2.43 (2.25 to 2.76) | 196 to 4 | 196 to 196 | 2 | 24 | 1,194 | 0.000538 | 5,406,920 | 86.1 (73.9 to 92.5) | 31.7 (29.1 to 38.9) |  |
| tidewater | ran | 2.65 (2.29 to 2.74) | 196 to 4 | 196 to 0 | 6 | 20 | 409 | 0.000237 | 4,902,433 | 72.2 (64.6 to 89.8) | 30.5 (28.8 to 50.7) |  |
| zamboni | ran | 8.05 (7.67 to 8.40) | 196 to 4 | 196 to 196 | 3 | 21 | 2,382 | 0.000952 | 5,404,766 | 78.1 (73.8 to 123) | 31.4 (29.6 to 34.8) |  |
| iceberg-go | ran | 4.02 (3.80 to 4.38) | 196 to 4 | 196 to 0 | 3 | 8 | 2,559 | 0.000957 | 3,813,329 | 71.7 (69.9 to 79.0) | 30.1 (28.4 to 31.8) |  |
| spark | ran | 13.0 (11.3 to 14.0) | 196 to 4 | 196 to 0 | 2 | 9 | 608 | 0.000259 | 4,153,815 | 77.5 (68.9 to 93.5) | 41.3 (33.5 to 58.3) |  |
<!-- /generated:engine-comparison -->

The tables are small so that one run takes seconds. On tables this small most of an
engine's wall time is process start and catalog round trips, and query latency is dominated
by per-file requests to a local gateway; neither says how the engines scale.

## Raw output

`evidence/raw/<suite>.jsonl.gz` holds one header line and one line per measurement, with the
one-minute load average when it was taken. Each file is capped; when the cap is reached the
newest records are dropped and the header says `truncated`. `python -m bench` prints the
size of `evidence/` against its budget after every run.
