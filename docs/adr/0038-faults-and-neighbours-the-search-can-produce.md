# 0038: Faults, ref changes, neighbours and misleading paths the search can produce

Status: accepted, the test for the excused ref loss made exact by 0130

## Context

Three earlier reviews found six defects in the engine that the harness had not found. The
test-quality review (docs/reviews/tests.md, M2, M7 and its fault table) listed what each
needed: a commit whose answer is lost and that is applied later or never, a second fault
on the retry, another client changing refs between an expiry's load and its commit, a
rollback of `main` during a compaction, a second table at an overlapping location, and
metadata that names a live file under another spelling.

## Decision

Commit faults (model tier, `harness/faults.py`):

- `ambiguous-lost`: the commit is not applied and the client gets no answer.
- `ambiguous-late`: the commit is held and the client gets no answer; the catalog applies
  it before a later load of the table (`late_loads`, default: the load after next). A
  commit still held when the run ends is applied then. If something else was committed in
  between, the held commit is refused by the catalog like any stale commit.
- `commit-error`: the commit is not applied and answered with a store error.
- An armed fault may carry `then`: an ordered list of faults for the following commit
  attempts of the same run, so "unknown, then a store error" and "unknown, then a
  conflict" are one operation.
- A `conflict` fault may carry an `action` for the other client in place of an append:
  `tag`, `branch`, `move-ref`, `drop-ref` or `rollback`. The action runs after the
  maintainer loaded the table and before its commit reaches the catalog.

Operations (`harness/ops.py`, `harness/worldops.py`):

- `tag` and `branch` take a maximum ref age. `move-ref`, `drop-ref` and `rollback` change
  refs as another client would. The harness remembers every ref it set; a ref that is gone
  or points elsewhere is an I2 violation unless it outlived its maximum age.
- One case is an observation, not a violation: a ref created under a new name between an
  expiry's load and its commit cannot be named in any commit requirement. When the run
  reports `safety-abort` or `failed` and every file of the ref's snapshot is still in
  storage, the loss is recorded as the fact `refs:lost-in-the-window` (ADR 0073 documents
  this residual in the engine).
- An expiry with an age must not remove a snapshot of `main`'s history that is younger than
  the age (I2). This is the check that a cutoff was understood as asked.
- `plant` writes a stray file; `drop-files` leaves dangling delete files (ADR 0037).
- `neighbour` creates a second table whose location is nested in the table's, contains it,
  or is the same (a second catalog entry for the same metadata file). I3 is checked for
  every neighbour after each maintenance step. `neighbour("none")` drops them from the
  catalog again, so the rest of a search is not run under the engine's overlap refusal.
- `hostile` leaves an unreferenced snapshot whose manifest names a live data file with a
  trailing slash, through a `..` segment, with another spelling of the scheme, or a file
  outside the table location. The snapshot is written with PyIceberg's snapshot producer,
  because the project's own committer refuses such paths. A delete of an existing file
  outside the table location is an I4 violation; a live file deleted through an alias shows
  as I3.

Search motifs (`harness/directed.py`): `unknown_commit`, `late_then_error`, `ref_race`,
`rollback_race`, `rollback_between_groups`, `stepped_expiry`, `overlap`,
`misleading_paths` and `fragment`, next to the earlier ones. Commit faults are armed before
expiry and dangling removal as well as before compaction.

## What the additions find

Measured on the engine before the fixes (the commit of 2026-12-05) with these additions, reference
engine, seed 1, a base of three appends and one delete:

| Defect | Operations after the base | Reported |
|---|---|---|
| Ambiguous commit, then another error | `arm(ambiguous-late, late_loads=3, then=[commit-error])`, compact | I2 and I1 at the finish step |
| Expiry drops a ref created during it | advance 5 days, `arm(conflict, action=tag)`, expire | I2 at the finish step |
| Expiry while main is rolled back | advance 5 days, `arm(conflict, action=rollback(2))`, expire | I1 at the finish step |
| Overlapping locations | `neighbour("clone")`, compact, advance 5 days, expire | I3 for the neighbour at the finish step |
| Trailing-slash alias | `hostile("trailing-slash")`, advance 5 days, expire | I1 and I3 at the finish step |

Two conditions were not reproduced on that commit:

- Rollback between compaction groups was not found by a sweep of 174 variants that had no
  equality delete and one group per partition. The motif `rollback_between_groups` was
  written afterwards; it finds the mutant that removes the fix (B19), and it was not run
  against the old commit.
- The expiry age read as a timestamp was a difference between adapters (ADR 0077), not a
  defect of the reference engine. The model tier has one engine and one meaning of the key.

Each fix has a mutant that removes it (B17 to B22, `harness/mutants.py`).

## Rejected alternatives

- A scripted catalog in place of the real one: the faults wrap the real catalog so that a
  retry sees real state.
- Making the alias fixture bypass the store: the local store refuses a location the
  filesystem would rewrite (ADR 0071). The harness shows the check with the compound mutant
  `B21+S01`, where the store follows such paths again.
- Branch appends with a model per branch: not done; see docs/HARNESS.md, "What the harness
  does not cover".

## Consequences

- The neighbour and misleading-path operations exist in the model tier only. In the engine
  tier they are skipped with a reason.
- Motif weights decide how often a condition is reached; the measured detection counts are
  published with the mutants.
