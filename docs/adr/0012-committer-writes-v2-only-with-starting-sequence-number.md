# 0012: The committer writes format v2 only and rewrites with the starting sequence number

Status: accepted

## Context

ADR 0005 already limits v3 to operations that do not write manifests. Two more facts shape the
committer:

- Format v1 has no sequence numbers and no delete files. A v1 commit needs v1 manifests (a
  different entry schema) and has none of the conflicts section 3.3 of the plan validates.
- A rewrite reads its group at a starting snapshot and commits later. An equality delete
  committed in between applies to data files with a strictly lower data sequence number. If the
  replacement file inherited the commit's new sequence number, that delete would stop applying
  and deleted rows would come back. The test
  `test_without_the_starting_sequence_number_the_concurrent_delete_would_be_lost` shows this on
  a real table, read back with DuckDB.

Iceberg's Java rewrite action has the same rule behind the option
`use-starting-sequence-number`.

## Decision

- `Committer.commit` refuses every table whose format version is not 2 with `RefusedError`,
  before anything is written. Reading (views, reachability, delete index, scans) supports v1,
  v2 and v3. `Committer.commit_metadata`, which writes no manifests, works on every version.
- When `SnapshotChange.explicit_sequence` is true, an added file whose `data_sequence_number`
  is set is written with that explicit data sequence number in its manifest entry; the file
  sequence number is still inherited from the commit. The rule is one function,
  `snapshot_build.entry_sequence_number`. An explicit number newer than the commit's own
  sequence number is a `UsageError`.
- Concurrent position deletes and deletion vectors on a group file are not fixed up this way:
  they refer to positions in the old file, so they are a validation conflict.

## Rejected alternatives

- Write v1 manifests as well: a second writer for a format that new tables no longer use, and
  no validation value. A v1 table can be upgraded to v2 with one metadata commit.
- Always inherit the new sequence number and treat any concurrent equality delete as a
  conflict: correct, but streaming upsert tables commit equality deletes constantly and
  compaction would never succeed on them.
- Re-apply concurrent equality deletes to the rewritten rows before the commit: more reads,
  and a new delete can still arrive between that step and the commit.

## Consequences

Compaction commits despite concurrent appends and equality deletes. The replacement file's data
sequence number is lower than its file sequence number, which is legal in v2 and is what other
engines write. v1 tables are read-only for file changes; this is listed as a limitation.
