# 0079: A partly failed run is not a success

Status: accepted

## Context

Compaction commits one partition group at a time (section 3.3), so a run can end with some
groups committed and others lost to a conflict, a validation failure, a store error or a
safety abort. The kind of the whole call came from `core.outcome.worst`, which returned
`committed` as soon as one group committed and otherwise the first kind in list order. The
quality review (M2) showed `worst([SAFETY_ABORT, FAILED, COMMITTED])` is `committed`, exit
code 0, and `worst([CONFLICT, SAFETY_ABORT])` is `conflict`, exit code 3 where 5 is
documented for a safety abort. A scheduler that looks at the exit code saw a clean run.

## Decision

- `core.outcome.summary_kind` decides the kind of a call from its parts. Any part that is
  neither committed nor nothing-to-do decides it, the most severe first: safety abort,
  validation, refused, unsupported, conflict, failed. Without such a part the call is
  committed when any part committed and nothing-to-do otherwise.
- The reference engine uses it. A run with one committed and one failed group therefore
  exits non-zero. Partial progress is still reported: `Outcome.groups` has one entry per
  group, `snapshot_ids` and the file lists hold what was committed, and the reason starts
  with "N of M group(s) committed".
- The old behaviour is kept under the name that says what it does,
  `most_favourable_kind`. `worst` stays as a deprecated alias of it, because code outside
  this pass (`tests/harness/engines.py`) imports it.

The order puts the safety abort first because it is the one result an operator must read
before running anything again. Validation, refused and unsupported share exit code 4.
Conflict comes before failed because a conflict is a definite statement about the table,
while failed makes the weakest claim (invariant I8 treats it as "no claim").

## Rejected alternatives

- A new kind `partial`. Every consumer of `OutcomeKind` (report schema, web types, the
  harness invariants, the adapters' maps) would need the new value, for information the
  groups already carry.
- Keeping `committed` and adding a separate exit code for partial progress. The kind and
  the exit code would then disagree, and I8 reads the kind.
- Changing `worst` in place. Callers outside the owned paths would silently change meaning.

## Consequences

- `tidewater apply` and `TidewaterEngine` runs that used to exit 0 with a failed group now
  exit 3, 4, 5 or 6. Wrappers that retried only on non-zero now retry these; a retry is
  safe, since committed groups have nothing left to do.
- An outcome can have kind `failed` or `conflict` and still list snapshot ids. Invariant
  I8 accepts reported snapshots under any kind; it only objects to unreported ones.
- Tests: `tests/core/test_outcome.py`, `tests/engine/test_compaction.py`
  (`test_a_concurrent_position_delete_loses_only_its_group`,
  `test_a_store_failure_while_writing_fails_the_group_and_cleans_up`).
