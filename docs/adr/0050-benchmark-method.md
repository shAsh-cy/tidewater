# 0050: Benchmark method: floors, stages, counts and where the load average goes

Status: accepted

## Context

The benchmarks publish ratios against floors, a stage breakdown, request counts, a memory
figure and an engine comparison. Several of these needed a definition that the plan does
not fix, and the report schema (`src/tidewater/report/schema.json`) is closed: every object
has `additionalProperties: false`.

Facts found while building the suites, all from running `python -m bench` on this machine:

- The engine's rewrite decodes, applies deletes and encodes batch by batch in one loop.
  The request meter sees the GET and PUT requests around that loop, not its inside.
- Loading a table from the SQLite catalog takes a time of the same order as planning a
  small table, and it is not work the planner does.
- `ru_maxrss` of a child process started by fork and exec begins at the parent's
  high-water mark. A first version of the memory suite reported the same figure for the
  baseline and the rewrite process for that reason.
- The first DuckDB query of a session over the REST catalog is several times slower than
  the following ones.
- The machine is shared; the one-minute load average was above the core count during
  development runs.

## Decision

1. Rewrite time is the wall time of the READ and WRITE phases of one rewrite group. The
   floor is a DuckDB `COPY` of the same input files to one zstd parquet file with DuckDB's
   default threads. The variant with deletes keeps the floor without deletes and has no
   target; its ratio is published.
2. Stages published: `plan`, `read`, `decode_delete_encode`, `upload`, `validate`,
   `manifest_write`, `commit`, `cleanup`. Decode, delete application and encode are one
   merged stage, computed as the READ and WRITE phase time minus the summed latency of the
   data GET and PUT requests. The docs say that they are merged.
3. Plan and orphan-scan timings use a catalog pinned to a table state loaded before the
   clock starts, for the floor and for the engine alike. One untimed warm-up of each side
   comes first; within a run the floor is measured before the engine.
4. In the model tier the catalog writes through a store the meter does not see, so request
   counts are the engine's own. This is the same boundary as the engine tier, where the
   catalog service has its own proxy listener.
5. Peak memory is `VmHWM` read by the measured process itself at exit, in two fresh
   processes per run: one that loads the table (baseline) and one that also rewrites it.
   The published value is the difference divided by the target file size.
6. A result without a floor (memory) applies its target to the measured median; the schema
   field `target_ratio` carries the target in the result's own unit.
7. Engine comparison: `committed` and `nothing-to-do` are `ran`; `unsupported` and
   `refused` are `not_run`; every other outcome, an exception, or a table DuckDB cannot
   read afterwards is `failed`, with the engine's message. An engine that is not installed
   is `not_run` with the message of the discovery error. If any run of an engine did not
   run, the row shows that status and says in how many runs.
8. Query latency per run is the sum over the three queries of the median of three timed
   executions after one untimed one. The per-query values are kept in the raw output.
9. The load average at the start of a suite, and with every record, goes into the header
   and lines of `evidence/raw/<suite>.jsonl.gz`. The docs render it from there.
10. The predicted-against-measured suite runs once whatever `--runs` says: request counts
    do not vary between runs of the same seeded table.

## Rejected alternatives

- Timing the whole compaction against the `COPY` floor: the floor commits nothing, so the
  ratio would mix the rewrite with catalog and manifest work.
- Limiting DuckDB to one thread for the floor: it would flatter the engine. The floor is
  what a user gets from DuckDB as installed.
- Instrumenting the rewrite loop to split decode, delete and encode: it means editing the
  engine, which this workstream does not own, and timers inside a per-batch loop change
  what is measured.
- `ru_maxrss` from the parent: inherited high-water mark, as measured above.
- Adding `load_average` to `machine` in `benchmarks.json`: the schema rejects it.

## Consequences

- The rewrite ratio also measures one engine thread against DuckDB's thread pool. If the
  target is missed for that reason the result says missed; it is not adjusted.
- A schema slot for the load average and for per-query latencies would let the site show
  them without reading the raw files. That is a request to the schema owner.
- If the engine gains separate timers for delete application, the merged stage should be
  split and this record revisited.
