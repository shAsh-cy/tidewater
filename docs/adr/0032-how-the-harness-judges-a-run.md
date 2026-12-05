# 0032: How the harness judges a run

Status: accepted

## Context

Several invariants need a rule for cases the plan does not spell out. Each rule below was
chosen so that the correct in-test engine passes every scenario and each deliberately wrong
variant fails with the expected invariant.

## Decision

Time and grace (I4, I9):

- Engines see a clock that may be skewed by at most `max_skew_ms` (5 minutes by default)
  against the store's clock. I4 therefore allows an orphan cleanup to delete a file whose
  age by the store's clock is at least `grace_ms - max_skew_ms`.
- A file counts as in flight while it belongs to a staged write or to a maintenance run
  that has not finished. Deleting it is an I4 violation whatever its age.
- The harness refuses to advance the clock when in-flight work would become older than
  half the grace window. A writer that holds files longer than the grace window is outside
  what orphan cleanup can protect; the step is recorded as skipped.
- I9 is evaluated after an orphan cleanup that finished with `committed` or
  `nothing-to-do` and was allowed to delete. Anything unreachable, not in flight, and
  created before `started - grace_ms - max_skew_ms` must be gone. Files reachable when the
  run started or now are exempt. Keys ending in `/` are the empty directory markers some
  S3 clients create and are not counted as leaked files.

Outcomes (I8):

- `committed` with planned actions and no observable effect is a violation; so is a
  reported snapshot the run did not commit, and a committed snapshot the outcome does not
  report.
- A `failed` outcome makes no claim about the table. After an ambiguous commit followed by
  an outage the engine cannot know, so a snapshot that landed is not held against it.
  The same holds per group: an outcome that is `committed` overall and lists one group as
  `failed` (the reference engine does this when one of several rewrite groups ends with an
  unknown commit state) may have one committed snapshot it does not report per such group.
- A black-box engine whose adapter cannot name the snapshots a run committed (the engine
  tier's Zamboni, PyIceberg and iceberg-go adapters) is not asked to list them when it
  reports `committed`. Any other outcome of such an engine that left a snapshot behind is
  still a violation.
- An exception raised by the engine is recorded as outcome `failed` and the run is
  abandoned; a `SimulatedCrash` is recorded as `crashed` and the engine is rebuilt.

Faults:

- A commit conflict is not simulated by raising an error. The fault makes a second writer
  commit first, and the real catalog rejects the stale commit. The retry path is then
  exercised against real state.
- An ambiguous commit is applied by the real catalog before the error is raised.

Table loss:

- If the current metadata file cannot be loaded, the step reports I3 and the run stops.

Order of reporting: when several invariants fire at one step, the report leads with I5,
then I3, then I1, then whatever fired first. Resurrection and a missing file are the most
specific statements of a failure; a wrong read is usually their symptom. The others stay
in the list.

## Rejected alternatives

- Exact grace with no skew allowance: every skewed run would report I4 against a correct
  engine.
- Treat a snapshot committed under a `failed` outcome as I8: it punishes the only honest
  answer an engine has after an ambiguous commit and an outage.
- Raise `CommitConflictError` directly from the fault wrapper: cheaper, but the engine's
  refresh after the conflict would then see an unchanged table, which never happens in
  production.

## Consequences

An engine that reports `failed` for everything is never caught by I8; it is caught by I9
and by the matrix cell reason, which shows the outcome. The clock rule means a schedule
cannot test a writer slower than half the grace window.
