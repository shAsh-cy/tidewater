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
| Disk | ext4 on /dev/sdd (mounted at /), 808 GiB free |
| OS | Linux 6.6.87.2-microsoft-standard-WSL2 |
| Runs per benchmark | 5 |
| Generated at | 2026-12-15T06:18:14Z |
<!-- /generated:benchmark-machine -->

The load average was recorded when each suite started, and again with every raw record in
`evidence/raw/*.jsonl.gz`. Other work on the machine moves every timing on this page; read
the minimum and maximum next to the median.

<!-- generated:benchmark-runs -->
| Suite | Runs | Load average at start (1, 5, 15 min) | Duration (s) | Raw records | Truncated | Started at |
|---|---|---|---|---|---|---|
| calibrate | 5 | 8.06, 10.7, 14.9 | 28.6 | 16 | no | 2026-12-15T06:20:47Z |
| cost | 5 | 8.79, 10.7, 14.8 | 5.46 | 4 | no | 2026-12-15T06:21:20Z |
| engines | 5 | 9.14, 10.7, 14.7 | 389 | 25 | no | 2026-12-15T06:21:25Z |
| memory | 5 | 8.79, 11.4, 15.3 | 47.2 | 5 | no | 2026-12-15T06:19:57Z |
| orphans | 5 | 9.31, 11.7, 15.5 | 25.5 | 6 | no | 2026-12-15T06:19:28Z |
| plan | 5 | 10, 12.0, 15.7 | 25.3 | 6 | no | 2026-12-15T06:18:59Z |
| rewrite | 5 | 10.4, 12.3, 16.0 | 41.7 | 10 | no | 2026-12-15T06:18:14Z |
| all suites |  |  | 562 |  |  |  |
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
| `rewrite.no_deletes` | 0.00841 | 0.027 | 1.04 | 0.0821 | 0.00226 | 0.0152 | 0.0538 | 2.93e-05 |
| `rewrite.with_deletes` | 0.00664 | 0.0281 | 1.20 | 0.0689 | 0.00171 | 0.0193 | 0.0569 | 2.33e-05 |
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
| `rewrite.no_deletes` | Rewrite time per group, no deletes (decode, delete application and encode run in one streaming loop and are one stage) | s | 1.15 (1.03 to 1.65) | 0.609 (0.533 to 0.749) | 1.90x | at most 1.30 | no |
| `rewrite.requests_no_deletes` | Class A plus Class B requests per compaction, no deletes; the floor is the computed minimum | requests | 55 (55 to 55) | 53 (53 to 53) | 1.04x | at most 1.50 | yes |
| `rewrite.with_deletes` | Rewrite time per group, every tenth row deleted; the floor copies the same files without deletes (decode, delete application and encode run in one streaming loop and are one stage) | s | 1.29 (1.15 to 1.46) | 0.577 (0.481 to 0.689) | 2.24x | none | no target |
| `rewrite.requests_with_deletes` | Class A plus Class B requests per compaction, every tenth row deleted; the floor copies the same files without deletes; the floor is the computed minimum | requests | 59 (59 to 59) | 54 (54 to 54) | 1.09x | at most 1.50 | yes |
| `plan.time` | Plan time for compaction over 2000 data files in 88 manifests; the floor reads and decodes every manifest and does nothing else | s | 0.153 (0.132 to 0.179) | 0.113 (0.0911 to 0.201) | 1.35x | at most 1.50 | yes |
| `orphans.scan` | Orphan scan over 2373 listed objects (100 orphans found); the floor lists the prefix and reads the reachable set | s | 0.349 (0.341 to 0.353) | 0.372 (0.276 to 0.392) | 0.936x | at most 1.30 | yes |
| `memory.rewrite_over_baseline` | Rewrite peak RSS minus baseline peak RSS, in units of the target file size (32 MiB) | x target file size | 3.50 (3.21 to 3.79) | n/a | n/a | at most 3 | no |
| `memory.baseline_rss` | Peak RSS of a process that imports and opens the table | MiB | 159 (158 to 159) | n/a | n/a | none | no target |
| `memory.rewrite_rss` | Peak RSS of a process that rewrites into 32 MiB files | MiB | 271 (262 to 280) | n/a | n/a | none | no target |
<!-- /generated:benchmarks -->

A ratio is the measured median over the floor's median. "no target" means the value is
published without a pass mark.

## Missed targets

<!-- generated:benchmark-missed-targets -->
- `rewrite.no_deletes` (Rewrite time per group, no deletes (decode, delete application and encode run in one streaming loop and are one stage)): measured 1.90x the floor; the target is at most 1.30. Missed.
- `memory.rewrite_over_baseline` (Rewrite peak RSS minus baseline peak RSS, in units of the target file size (32 MiB)): measured 3.50 x target file size; the target is at most 3. Missed.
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
| none | ran | 0 (0 to 0) | 196 to 196 | 196 to 196 | 2 | 0 | 0 | 0.000000 | 0 | 160 (133 to 218) | 160 (133 to 218) |  |
| pyiceberg | ran | 3.56 (3.39 to 8.67) | 196 to 4 | 196 to 196 | 2 | 24 | 1,194 | 0.000538 | 5,407,011 | 172 (134 to 200) | 48.5 (42.5 to 71.0) |  |
| tidewater | ran | 3.81 (3.18 to 4.56) | 196 to 4 | 196 to 0 | 6 | 20 | 409 | 0.000237 | 4,903,748 | 165 (122 to 263) | 57.4 (53.0 to 71.3) |  |
| zamboni | ran | 14.3 (11.0 to 15.8) | 196 to 4 | 196 to 196 | 3 | 21 | 2,382 | 0.000952 | 5,404,657 | 149 (119 to 193) | 41.8 (38.6 to 50.1) |  |
| iceberg-go | ran | 6.78 (6.01 to 8.59) | 196 to 4 | 196 to 0 | 3 | 8 | 2,559 | 0.000957 | 3,813,321 | 172 (114 to 197) | 47.2 (37.5 to 49.6) |  |
| spark | not_run | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | Spark is not installed on this machine |
<!-- /generated:engine-comparison -->

The tables are small so that one run takes seconds. On tables this small most of an
engine's wall time is process start and catalog round trips, and query latency is dominated
by per-file requests to a local gateway; neither says how the engines scale.

## Raw output

`evidence/raw/<suite>.jsonl.gz` holds one header line and one line per measurement, with the
one-minute load average when it was taken. Each file is capped; when the cap is reached the
newest records are dropped and the header says `truncated`. `python -m bench` prints the
size of `evidence/` against its budget after every run.
