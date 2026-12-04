# 0020: Replacement files carry the starting snapshot's sequence number

Status: accepted

## Context

Compaction reads a group of data files at a starting snapshot, writes replacement files and
commits later. Other writers commit in between. Section 3.3 of the plan lists what must stay
correct: an equality delete committed during the rewrite must still remove its rows from the
replacement files.

The Iceberg rule is that an equality delete applies to data files with a strictly lower data
sequence number. A replacement file that inherited the sequence number of the rewrite's own
commit would be newer than a delete committed during the rewrite, the delete would stop
applying, and rows the user deleted would come back.

Iceberg's Java rewrite action solves this with the option `use-starting-sequence-number`
(default true in `RewriteDataFiles`): the replacement files are committed with the sequence
number of the snapshot the rewrite started from. ADR 0012 gives the committer the mechanism
(`SnapshotChange.explicit_sequence`). This ADR records how the engine uses it.

## Decision

- Every replacement file a compaction group writes carries
  `data_sequence_number = starting_view.sequence_number`, and the group commits with
  `explicit_sequence=True`. The rule is one function,
  `engine.compaction.replacement_sequence_number`.
- The starting snapshot is fixed once per run, in the plan phase, and every group of the run
  reads and validates against it. With `apply`, it is the plan's `starting_snapshot_id`.
- Deletes are applied while reading: position deletes and equality deletes that applied to
  an input file at the starting snapshot are resolved into the replacement rows. A delete
  file is dropped from the table in the same commit only when it applies to no live data file
  outside the group (`engine.compaction.removable_deletes`); files this run already rewrote
  do not count as live.
- Position deletes cannot be carried by sequence number, because they name a file path. A
  position delete added for an input file after the starting snapshot is a conflict; the
  committer's `RewriteValidation` reports it and the group ends with a `validation` outcome.
- A concurrent append or a concurrent equality delete is not a conflict.

## Rejected alternatives

- Inherit the commit's sequence number and fail validation on every concurrent equality
  delete. Correct, but a table with a steady stream of upserts would never compact. The Java
  action rejected this for the same reason.
- Re-read the concurrent equality deletes and apply them before commit. It makes the write
  phase depend on the commit phase and can loop without bound under steady writes.
- Use the lowest sequence number of the input files. Also correct, but older than needed:
  equality deletes between that number and the starting snapshot were already applied while
  reading and would be applied again by every reader for no gain.

## Consequences

- A reader applies deletes committed during the rewrite to the replacement files. The test
  `test_a_concurrent_equality_delete_still_applies_after_the_rewrite` checks this with
  PyIceberg and DuckDB.
- Equality deletes that existed at the starting snapshot with a sequence number equal to the
  starting snapshot's do not apply to the replacement files (strictly lower rule), which is
  right because they were applied while reading.
- The rule needs format v2. Compaction and dangling-delete removal refuse v1 and v3 tables
  with a `refused` outcome before anything is written (ADR 0005, ADR 0012).
