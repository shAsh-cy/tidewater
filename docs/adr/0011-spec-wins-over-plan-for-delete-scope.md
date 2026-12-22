# 0011: Where the plan and the Iceberg spec differ, the spec wins

Status: accepted

## Context

`docs/SPEC_NOTES.md` was written from the Iceberg table spec before the delete index and the
committer. Three statements in the plan do not match the spec text
(section "Scan Planning", and Appendix F for summaries):

1. The plan says a position delete file applies when the path matches. The spec lists the
   conditions together: the sequence number rule, the partition (spec id and values) is equal,
   and, when `referenced_data_file` is set, the path matches.
2. The spec adds that a position delete file does not apply to a data file that has a deletion
   vector. The plan does not mention this.
3. The plan lists a subset of the snapshot summary fields in Appendix F.

DuckDB 2.0.1 and PyIceberg 0.12.0 were used as cross-checks: on a day-partitioned v2 table both
return the same rows as Tidewater's reader for position deletes, and DuckDB does for equality
deletes (PyIceberg does not read equality deletes).

## Decision

Tidewater implements the spec in all three cases.

- `delete_index.DeleteIndex` requires partition equality for every delete file that is not a
  global equality delete, also when `referenced_data_file` names the data file.
- When a deletion vector applies to a data file, position delete files are not applied to it
  and count as dangling for that file.
- The committer writes the plan's summary fields and the per-kind fields of Appendix F
  (`added-position-delete-files`, `added-equality-delete-files`, `added-equality-deletes`,
  `added-position-deletes` and the `removed-` forms).

The sequence number comparisons each live in one function (`position_sequence_applies` uses
`<=`, `equality_sequence_applies` uses `<`) with direct unit tests.

## Rejected alternatives

- Follow the plan's wording for position deletes: a delete file in another partition would be
  applied, and Tidewater would drop rows other readers keep. That is data loss in a rewrite.
- Ignore the deletion vector rule because Tidewater does not write v3: the reader and the
  dangling-delete report run on v3 tables, so the rule is needed to read them correctly.

## Consequences

Tidewater applies fewer delete files than the plan's wording and exactly the set the spec gives
readers. The dangling-delete report on v3 tables can list position delete files that an older
reader would still consider live. No plan rule had to be dropped.

## Update (review fix pass)

Two points from the spec review.

"Unpartitioned" is decided from the partition spec, not from the length of the partition
tuple. A spec whose fields are all void transforms (what removing the partition fields of a
v1 table leaves behind, also after an upgrade to v2) is unpartitioned, and an equality
delete written under it is global, as in the Java reference (`PartitionSpec.isUnpartitioned`).
`FileRef.unpartitioned_spec` carries the answer; `iceberg.compat.spec_is_unpartitioned` is
the rule. Before this, such a delete was scoped to its own spec, was reported as dangling
and was not applied to rows of other specs.

A position delete file that names a `referenced_data_file` is applied only when its spec id
and partition also equal those of the data file, which is the text of the spec. The Java
reference looks such deletes up by path alone. The two differ only on a malformed table
where a delete file's partition does not match its data file; there Tidewater treats the
delete as dangling while Spark still applies it. This is a known difference, not changed.
