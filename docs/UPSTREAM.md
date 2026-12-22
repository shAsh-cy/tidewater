# Upstream preparation

Nothing has been filed. The owner opens and defends every upstream pull request. Draft text and
patches live under `local/upstream/`, which is not tracked.

## State of the PyIceberg items, checked on 2026-12-04 and again on 2026-12-14

| Item | What it is | State |
|---|---|---|
| Issue #4507 | Commit retry rejects a partition-filtered delete or overwrite when a concurrent position delete lands in a different partition | Open. Taken: pull request #4508 from the reporter addresses it (still open on 2026-12-14) |
| Issue #3925 | Maintenance action to remove dangling delete files | Open feature request. No pull request implements the action. It depends on #4002 |
| PR #4002 | Writing delete manifests in v2 | Open. Prerequisite for #3925. Labelled stale since 2026-12-13 |
| PR #3124 | `table.maintenance.compact()`, a whole-table in-memory rewrite | Open |
| PR #3131 | Metadata-only replace of data files (`update_snapshot().replace()` at the commit tested) | Open. Conflicts with `main` on 2026-12-14 |
| PR #3361 | Orphan file deletion task | Open |
| PR #4201 | File cleanup on snapshot expiry | Open. The stale label of 2026-12-04 is gone |
| PR #3320 | Commit retry and concurrency validation | Merged on 2026-08-12 (the plan listed it as open) |

On 2026-12-14 none of the four open maintenance pull requests had a new commit since 2026-12-04.

## What was prepared

Chosen item: issue #3925, because #4507 already has an open pull request. The re-check of
2026-12-14 left the choice unchanged: #4507 is still taken and #3925 still has no pull request.

- A standalone reproduction script with its output on PyIceberg `main` and on the patched branch.
- Tests in PyIceberg's own style (4 tests, each on 3 catalogs) that fail before the change.
- A patch adding a dangling-delete removal action, stacked on the unmerged pull request #4002.
- PyIceberg's own lint (all hooks pass) and unit tests on the patch: the table and manifest
  tests pass (835 passed); in the rest of the unit suite 4 Hive kerberos tests fail because the
  kerberos extra could not be built without root. Integration tests need Docker and were not run.
- On 2026-12-14 the patch was rebased onto current PyIceberg `main` (98 commits later, one
  conflict resolved). Lint: all hooks pass. Table and manifest tests: 968 passed. Rest of the
  unit suite: 4803 passed, 6 skipped, 5 failed; the 5 are the Hive kerberos tests, for the same
  reason (one of them is new on `main`).
- A draft pull request description.

## Things the owner should weigh before filing

- It is a feature, not a bug fix, and it cannot be filed as it stands until #4002 merges.
  #4002 was marked stale on 2026-12-13 and may be closed without further activity.
- The reporter of #3925 says they have an implementation. Asking on the issue first is advisable.
- The patch removes a subset of what the Java action removes (partition and sequence-number rule
  only; main branch only; no v3; unpartitioned specs are kept).
- It overlaps with #3131 in the snapshot summary check for `replace`.
- Check the project's current rules for contributions before filing.

## Harness results for open maintenance pull requests

Run on 2026-12-05 and 2026-12-06. Each branch was installed into its own virtual environment and
driven as a subprocess by a small script that makes one maintenance call. The harness prepared
the tables with its own writers and judged them with its invariants and reader panel. Tier: model
tier (SQLite catalog file plus local files). Nothing has been posted; the draft comments and the
reproduction scripts are under `local/upstream/reviews/`.

| Pull request | Commit tested | Scenarios run | Pass | Finding | Unsupported (documented) | Not exercised |
|---|---|---|---|---|---|---|
| #3124 compact | `edf449e5` | 5 curated, 7 directed | see below | 1, pending | 2 | 2 |
| #3131 replace | `3f29045a` | 5 curated, 7 directed | 10 | 0 | 2 | 2 |
| #3361 orphan file deletion | `4adf237c` | 4 curated, 5 directed | 6 | 0 | 1 | 5 |
| #4201 file cleanup on snapshot expiry | `03ced691` | 4 curated, 7 directed | 7 | 0 | 3 | 3 |
| #3320 commit retry | merged on 2026-08-12 | not run | | | | |

Curated scenarios are those of `docs/HARNESS.md`. Directed cases are short scripts built from the
same operations for one question each: a concurrent append, position delete or equality delete
between a rewrite's read and its commit, staged files inside and outside the grace window, a ref
created during an expiry. "Not exercised" counts curated scenarios whose subject could not occur,
whether or not they were started.

- Finding: pull request #3124, status pending report. The details are withheld until
  its author has the report. The number of passes is withheld with them.
- Unsupported (documented): behaviour the pull request or PyIceberg documents as out of scope.
  For #3124 and #3131, tables that hold equality deletes. For #3361, files of a write that stays
  uncommitted for longer than the cutoff. For #4201, the changes by another writer that its
  documentation lists as not detected.
- Not exercised for every branch: `crash-mid-rewrite` and `ambiguous-commit`. A subprocess on a
  SQLite catalog offers no point to inject a crash or an applied commit answered with an error.
- For #3131 the pull request adds a commit operation, not a rewrite. The driver wraps it in a
  minimal rewrite (scan, write new files, replace the scanned files); that recipe is this
  project's. For #4201 the compaction steps of the scenarios used the overwrite recipe of
  ADR 0043, which is not part of the pull request.
- Re-run on 2026-12-14: the heads of the four pull requests were unchanged, every case was run
  again on the same commits, and no result differs from the table above.
- Limits: one format v2 table partitioned by day, tens of rows, local files, one parking point
  per run. A pass means the invariants held in that case; it is not a code review.
