# 0037: A pass needs the scenario's subject, and a violation that did not repeat is not a pass

Status: accepted

## Context

The test-quality review (docs/reviews/tests.md, H1, H4, H6, M1, M6) showed that "no
invariant violated" was published as `pass` in cases where nothing had been tested: a
compaction that found no work, a fault that never fired, an expiry that removed nothing,
an orphan cleanup with no orphan to judge. It also showed that the expected rows of `main`
were taken from the table under test, so a lost commit agreed with itself, and that a
violation seen once and not again was published as `pass`.

## Decision

Expected state (H1):

- The model keeps the rows of `main` as the writer operations left them and the last
  writer snapshot (the anchor). After every step the head of `main` must be the anchor or
  a descendant of it through snapshots committed by maintenance, and its rows must equal
  the model. A head that does not contain the anchor is reported under I1 ("a committed
  change was dropped from the table") at the step that moved it.
- States of older snapshots are still recorded per snapshot for I2. A `rollback` operation
  of the harness moves the anchor and the model together; it is the only way history moves
  back without a violation.

Subjects (H4, H5):

- Every scenario declares its subject in words and as a list of facts
  (`Scenario.needs`, for example `compact:committed`, `expire:removed-snapshot`,
  `orphans:kept-planted`, `fault:ambiguous-commit`, `maintainers:overlapped>=2`). The world
  counts facts from what it observed: snapshots created and removed by a run, deletes in
  the journal, faults that fired, stray files it planted itself.
- A run without a violation is `pass` only when every needed fact occurred. Otherwise the
  cell is `not_exercised` and names the missing facts. Facts of operations an engine does
  not offer are dropped for that engine and the reason says "not offered".
- In the model tier `tidewater check` exits 1 when a scenario did not exercise its subject
  on the reference engine: that is a defect of the scenario.
- The harness plants the stray files itself (`plant`), one before the cleanup inside the
  grace window and old enough for the cleanup after it, so every engine faces the same
  orphans. A writer operation `drop-files` removes the data files of a partition and keeps
  their delete files, so dangling removal has work.

Repetition (M6):

- In the engine tier a violation is a `finding` when the first run and the next two violate
  the same invariant. A violation that did not repeat makes the cell `observed`; the
  playback of the violating run is kept. `observed` and `not_exercised` are never published
  as `pass`, and `tidewater check` prints how many cells have each status.

Intermediate snapshots (H6):

- A snapshot that first appears together with a later snapshot of the same catalog commit,
  is the parent of that later snapshot, and was never the target of a ref in any metadata
  version since the previous check, is intermediate. Its rows are not compared with the
  model. The engine's note in the matrix says once how many were seen. Every other
  snapshot, and every snapshot that existed before the run, is compared as before.
- The matrix labels the `pyiceberg` row as Tidewater's overwrite recipe executed with
  PyIceberg (ADR 0043).

Honest outcome (M1):

- I8 also compares what a run removed. Snapshots or refs removed, or files deleted that the
  run did not write, under `nothing-to-do`, `conflict`, `validation`, `refused` or
  `unsupported` are a violation. `safety-abort` and `failed` make no such claim.
- The allowance "one unreported snapshot per group that ended unknown" applies only when an
  ambiguous fault fired in that run.
- A `committed` outcome of a black-box adapter with no planned action and no observed
  effect does not count towards the subject (`<op>:committed` is counted from snapshots
  seen, not from the outcome).

## Rejected alternatives

- Keeping `pass` with a longer reason: the published matrix is read by its colours.
- Deriving the subject from the outcome kind: a black-box adapter reports `committed` for
  runs that changed nothing.
- Exempting every snapshot the PyIceberg recipe writes: a recipe that left a wrong snapshot
  on a ref would then pass. Only a snapshot that never headed a ref is set aside.
- Failing the engine-tier command on `not_exercised`: an engine that has no work at a scale
  is a property of the scale, and the matrix says so.

## Consequences

- The schema of the matrix gains the statuses `observed` and `not_exercised` and the cell
  fields `subject`, `missing` and `faults`.
- A scenario can turn `not_exercised` for an engine when a later version of that engine
  stops finding work at the published scale; the cell then says which part is missing.
- The model's anchor makes every maintenance commit prove its ancestry at every step; an
  engine that replaces `main` by a snapshot with the same rows but another lineage is
  reported, which is intended.
