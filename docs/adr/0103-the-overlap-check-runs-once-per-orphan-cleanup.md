# 0103: The overlap check runs once per orphan cleanup

Status: accepted

## Context

Orphan cleanup must not run on a table whose location contains, or is contained in, the
location of another table of the catalog: the other table's files would look like
orphans. `proof.shared_location_problem` checks this with `Catalog.table_locations()`,
which loads every table of the catalog to read its location.

An orphan cleanup made that pass twice: the scan made it in PLAN as one of its safety
checks, and the deletion proof made it again in CLEANUP, because the proof trusts nothing
computed earlier in the run. The latency audit (M4) counted the raw `load_table` calls of
one cleanup with 0, 20 and 100 other tables in the catalog: 5, 45 and 205.

The planner also loaded the head's view (every manifest of the head) for every operation,
although expiry and orphan cleanup never look at it, and expiry walked the manifests that
expired and retained snapshots share once per side (M3).

## Decision

- The scan takes `proof_follows`. The operation passes True, and its scan then leaves
  the overlap check to the proof when, and only when, it has candidates to hand to it and
  no other safety check has failed. The dry scan of `plan` and `inspect` hands nothing to
  a proof and keeps the check.
- When the proof rejects for a shared location, the operation raises the same
  `SafetyAbortError` with the same reason the scan would have raised.
- When a plan file narrows the candidates to none, no proof runs, and the operation makes
  the check itself before it reports that there is nothing to do.
- `planner.plan` loads the head's view only when compaction or dangling-delete removal is
  among the operations asked for.
- Expiry walks the expired and the retained snapshots with one `MetadataReader`
  (`snapshot_reachable(..., reader=)`, `reach_of(..., reader)`), and its prediction
  counts each manifest once to match.

Measured after the change with the same script: 4, 24 and 104 raw `load_table` calls, and
one `table_locations` call per run where there were two. An expiry of 16 of 32 snapshots
reads 32 manifests in CLEANUP where it read 48, and its plan 32 where it read 80.

## Rejected alternatives

- Let the proof reuse the locations the scan read. The proof exists to judge by the
  state at the moment of the delete. A table created inside the location between the scan
  and the delete is the case the check is for.
- Keep both passes and cache `table_locations()` in the catalog adapter. The cache would
  need an invalidation rule, and the proof would again be judging by old state.
- Drop the scan's check in every case. A cleanup with nothing to delete would then report
  "nothing to do" on a table that shares its location, and the operator would not learn
  of the overlap until there was something to delete.

## Consequences

- One pass over the catalog per orphan cleanup.
- An observable change, in one case: a cleanup that has candidates and finds an
  overlapping table used to abort in PLAN and now aborts in CLEANUP. The outcome kind
  (`safety_abort`), the reason text, the exit code and the fact that nothing is deleted
  or even looked up with HEAD are unchanged. The phase sequence of that run is one phase
  longer. No published evidence document contains this case.
- The order of the scan's safety checks is unchanged where the scan makes them all.
