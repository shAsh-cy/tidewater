# 0036: How the harness drives real engines on the local stack

Status: accepted

## Context

The model tier steps an in-process engine phase by phase on a virtual clock and injects
faults through wrapped handles. The engine tier runs engines the way users run them: as
command lines against a REST catalog and an S3 store (ADRs 0003, 0040 to 0045). A black box
cannot be stepped, has no handles to wrap, and reads the wall clock. The same scenarios and
the same invariants must still apply, or the two tiers would not be comparable.

## Decision

`harness/engine_world.py` is a subclass of the model-tier world. It replaces how the
warehouse is opened and how a run is launched; operations, the model, the reader panel and
the invariant checks are shared.

- Every engine is treated as a black box, Tidewater included, so all four are judged the
  same way. Tidewater runs in-process through a REST `PyIcebergCatalog` and an `S3Store` on
  the `engine` listeners; the others run through their adapters.
- Interleaving uses the S3 proxy's hold gate. A run is started in a thread and parked at its
  first write: the first data file PUT for compaction, the first delete for the other
  operations. `step` operations leave it parked while writers commit; `finish` releases it.
  A run that never reaches the gate simply ends.
- Faults come from the catalog proxy. `conflict` is a 409 on the next commit,
  `ambiguous-commit` a commit that is applied and answered 503, `ambiguous-commit-outage` a
  commit that is applied and whose connection is dropped. The crash faults cannot be
  produced (a black box cannot be stopped between two of its own steps); they are replaced
  by "every commit of the next run is answered 409", which leaves the same state behind:
  files written, nothing committed. The step's reason says which fault was really armed.
  Store faults and clock skew are skipped with a reason.
- Time: engines use the wall clock. `advance` moves only the harness clock; the grace window
  and the expiry age handed to an engine are shortened by the total advanced so far, and
  the harness judges ages (I4, I9) on its own clock. For Tidewater a shortened grace window
  below its minimum is passed together with `unsafe_short_grace`.
- `older_than_ms` is an age for Tidewater and a cutoff time for the three adapters; the
  world translates per engine.
- Writers: DuckDB writes appends and position deletes (one snapshot per statement), PyIceberg
  appends for the second writer, and the harness writer (through the same REST catalog)
  writes equality deletes, which neither adapter can produce.
- Readers: the adapters' PyIceberg and DuckDB readers plus the harness reference reader, all
  on every checked state (no sampling in this tier).
- Deletes are read from the S3 proxy's records and attributed to the run driven in that
  step; creation times come from listings taken after every step. Snapshots are attributed
  to a run from the moment it was launched, because a run may commit before it parks.
- A `committed` outcome of an adapter that cannot name its snapshots is not asked to list
  them (I8); Tidewater's outcomes still are.
- A violated invariant is run again in fresh warehouses. It is a `finding` only when the
  same invariant is violated three times in a row. Anything seen less often is written into
  the cell's reason as an observation: the cell is `pass` when the rerun was clean (the
  playback is then the clean run) and `not_run` when the reruns disagree with each other,
  because the matrix has no status for "seen, not reproducible".
- The stack readers try a failed read once more before reporting it. On a loaded machine a
  read through the proxy timed out now and then; a file that is really missing fails twice.

## Rejected alternatives

- Stepping Tidewater natively in this tier: it would get interleavings the others cannot
  get, and the matrix would compare different tests.
- Killing the engine process at the hold gate to imitate a crash: the adapters own their
  subprocesses and offer no handle, and a kill at an S3 request is not one of the three
  crash points anyway.
- Moving the engines' clocks (faketime or similar): not every engine honours it, and S3
  object times would still be real.
- Rewriting the scenarios for this tier: the point is that they are the same scenarios.

## Consequences

- An engine that does nothing at the scenario's scale (for example "no files need
  compaction") passes without having been exercised; the cell's reason lists how its
  maintenance runs ended so that this is visible.
- Thresholds rounded by an adapter (whole days for Zamboni) make cleanup coarser than the
  scenario asks; a shortened grace of zero is exact for all engines.
- Two engines of one cell share the `engine` listener, so their requests are told apart only
  by which run was being driven. Two runs are never released at the same time.
- The PyIceberg recipe commits two snapshots per rewrite; the first one is an empty table
  and stays in the history. The harness reports it under I2, since a retained snapshot then
  differs from the table's contents.

## Update after the test-quality review

docs/reviews/tests.md (H3 to H6, M6) changed the following; ADRs 0037 and 0039 have the
reasons.

- Crash replacement, corrected: "every commit of the next run is answered 409" is a
  definite conflict, not a crash. The engine is told that its commit failed and may clean
  up what it wrote; a crashed engine cannot. The engine tier therefore tests a failed run
  in `crash-mid-rewrite`, and the cell's reason says so. Crashes are tested in the model
  tier only.
- `ambiguous-commit` answers 500 by default, and the scenario's faults are also run one at
  a time (ADR 0039).
- The expiry age goes to every engine that takes an age as an age
  (`older_than_age_ms`, ADR 0077), shortened by the time advanced so far; an age of zero
  arrives as zero. The PyIceberg adapter takes only an absolute time and gets
  `older_than_timestamp_ms`. There is no translation back and forth any more.
- Zamboni still takes whole days, rounded up by its adapter. An age or a grace window that
  is not zero after shortening is at least one day for Zamboni, so on files that are
  seconds old it does nothing; the subject check then reports `not_exercised`.
- Statuses: a violation that did not repeat is `observed` and keeps the playback of the
  violating run; a clean run whose subject did not occur is `not_exercised`. The earlier
  rule (pass when the rerun was clean, `not_run` when reruns disagreed) is gone.
- Whether an armed fault fired is read from the proxy before the fault is cancelled.
- The first snapshot of the PyIceberg recipe's two is an intermediate snapshot (ADR 0037):
  it is reported once in the engine's note and no longer ends the scenario.
- The harness plants stray files through its own S3 client; the `neighbour` and `hostile`
  operations are skipped in this tier.
