# Spec notes

The rules Tidewater's storage and Iceberg layers implement, each restated next to the section of
the Apache Iceberg table spec it comes from.

Source: https://iceberg.apache.org/spec/ fetched on 2026-12-04 with curl. The page describes
format versions 1 to 4. Section names below are the headings of that page. Tidewater reads
v1, v2 and v3 and writes v2 only (ADR 0005, ADR 0012); v4 is out of scope.

Where a rule in the project plan (section 3, "Domain specification") differs from the spec, the
spec wins. The differences found are listed at the end and recorded in ADR 0011.

## 1. Objects and references (plan 3.1)

| # | Rule as implemented | Spec section |
|---|---|---|
| 1.1 | Table state is one metadata file that the catalog points at. It holds snapshots, refs, schemas, partition specs, sort orders, the metadata log, statistics and partition statistics. | Table Metadata, Table Metadata Fields |
| 1.2 | A snapshot names a manifest list; the manifest list names manifests; a manifest names data files or delete files. In v1 to v3 all entries of one manifest use one partition spec, and a manifest holds either data files or delete files. | Snapshots, Manifest Lists, Manifests |
| 1.3 | Only live entries (status ADDED or EXISTING) are part of a snapshot. A DELETED entry records that the file was removed by the snapshot that wrote the entry. | Manifests (Manifest Entry Fields), Scan Planning ("A scan uses only live entries") |
| 1.4 | Within a snapshot a content file has at most one live entry. The committer refuses a change that adds one path twice and never writes an ADDED and a DELETED entry for one path in one snapshot. | Content file uniqueness |
| 1.5 | Refs are branches and tags. A branch moves by committing a snapshot; a tag is fixed. Both keep their snapshot retained. | Snapshot References, Snapshot Retention Policy |
| 1.6 | A file may be physically deleted only when it is not live in any remaining snapshot. Tidewater computes reachability over every snapshot still in the metadata (all refs and retained snapshots without a ref), plus statistics files, partition statistics files, the current metadata file and the metadata log. | Deleting Files (and its note 1), Table Statistics, Partition Statistics, Table Metadata Fields (`metadata-log`) |
| 1.7 | In v1 to v3 every location in metadata is a fully qualified path. Tidewater treats a path without a scheme as a local absolute path and refuses relative paths. | File Locations in Metadata, Paths in Metadata |
| 1.8 | Path comparison after scheme and authority normalization, the equal-schemes map (`s3`, `s3a`, `s3n`) and the "under the table location" rule are Tidewater safety rules. The spec does not define them; they follow the Java `DeleteOrphanFiles` equal-schemes convention. | none (project rule, plan 3.1) |

## 2. Sequence numbers and delete semantics (plan 3.2)

| # | Rule as implemented | Spec section |
|---|---|---|
| 2.1 | Every commit gets the table's next sequence number (`last-sequence-number + 1`), so it is greater than the parent's and than every other snapshot's, on any branch. On a retry the number is assigned again. | Sequence Numbers; Snapshots (`sequence-number`) |
| 2.2 | A new manifest entry is written with null data and file sequence numbers and inherits the manifest's sequence number, which the manifest list records at commit. A file whose data logically belongs to an older sequence number gets an explicit data sequence number; its file sequence number is still inherited. | Sequence Number Inheritance |
| 2.3 | When an entry is written to a new manifest as EXISTING or DELETED its data and file sequence numbers are written explicitly with their original values. | Sequence Number Inheritance |
| 2.4 | v1 manifests carry no sequence numbers; every file reads as sequence number 0. A v2 entry that has no sequence number and cannot inherit one (an EXISTING or DELETED entry with null) is invalid and is refused as untrusted metadata, not read as 0. | Sequence Number Inheritance (last paragraph) |
| 2.5 | A position delete file applies to a data file when all hold: `referenced_data_file`, if set, equals the data file path; the data file's data sequence number is less than or equal to the delete file's; spec id and partition values are equal; and no deletion vector applies to the data file. | Scan Planning |
| 2.6 | A deletion vector applies to a data file when the data file path equals its `referenced_data_file`, the data sequence number is less than or equal to the vector's, and spec id and partition values are equal. | Scan Planning |
| 2.7 | An equality delete file applies to a data file when the data file's data sequence number is strictly less than the delete file's, and either spec id and partition values are equal or the delete file's spec is unpartitioned (a global delete). A spec is unpartitioned when it has no field or only fields with the `void` transform; the partition tuple of such a file is not empty, so the spec decides, not the tuple. | Scan Planning |
| 2.8 | Position deletes apply to data files of the same commit (equal sequence numbers); equality deletes do not. | Scan Planning (special cases) |
| 2.9 | Positions are 0-based ordinals of rows in the data file. A position delete file has `file_path` (field id 2147483546, string, required) and `pos` (field id 2147483545, long, required), sorted by `file_path` then `pos`. | Position Delete Files |
| 2.10 | An equality delete row deletes every data row whose values equal it on all `equality_ids` columns. A null in a delete column matches a null in the data (`IS NULL`). A delete column missing from an older data file reads as null. | Equality Delete Files |
| 2.11 | A deletion vector is a `deletion-vector-v1` Puffin blob found by `file_path`, `content_offset` and `content_size_in_bytes`: 64-bit positions split into a 32-bit key and a 32-bit Roaring bitmap per key. A set bit at position P deletes row P. | Deletion Vectors |
| 2.12 | v3: at most one deletion vector per data file per snapshot; a writer adding one merges existing position deletes and vectors. Tidewater does not write v3 (ADR 0005), so it never has to merge; the reader applies the rule in 2.5 that a vector hides position delete files. | Delete Formats, Deletion Vectors |
| 2.13 | Delete manifests track delete files with the same schema as data manifests. Metrics of a delete file describe the deleted values. | Delete Formats, Delete File Stats |

## 3. Compaction (plan 3.3)

| # | Rule as implemented | Spec section |
|---|---|---|
| 3.1 | A rewrite is a `replace` snapshot: files are added and removed without changing table data. | Snapshots (operation values) |
| 3.2 | A replace must verify that the files it removes are still in the table. The committer checks that every removed path is live in the head it builds on, and checks the snapshots added since the starting snapshot for removals of group files. | Commit Conflict Resolution and Retry |
| 3.3 | Replacement files carry the starting snapshot's sequence number as an explicit data sequence number, so an equality delete committed after the start (larger sequence number) still applies to them by rule 2.7. The spec allows this ("add a new file with data that logically belongs to an older sequence number"); the Java precedent is `RewriteFiles` with `use-starting-sequence-number`. | Sequence Number Inheritance |
| 3.4 | A position delete or deletion vector added after the starting snapshot that targets a group file is a conflict: the rewrite did not see it, and it names the old path, so it would stop applying. The spec leaves the choice of validation to the writer ("Writers can select what to validate"); this one is required for rule 3.1 to hold. | Optimistic Concurrency; Commit Conflict Resolution and Retry |
| 3.5 | Concurrent appends and concurrent equality deletes are not conflicts for a replace. | Commit Conflict Resolution and Retry; Scan Planning (rule 2.7) |
| 3.6 | A delete file that applies to no live data file under 2.5 to 2.7 is dangling and can be dropped from metadata without changing any read. | Scan Planning |
| 3.7 | v3 rewrites must copy `_row_id` and `_last_updated_sequence_number` for moved rows. Tidewater refuses v3 file changes instead (ADR 0005). | Row Lineage (Row lineage assignment) |

## 4. Commit protocol (plan 3.4)

| # | Rule as implemented | Spec section |
|---|---|---|
| 4.1 | A commit is an atomic swap of the metadata pointer, valid only if the base version is still current. Tidewater sends the requirement that the branch still points at the snapshot the commit was built on, plus the table UUID. | Optimistic Concurrency; Metastore Tables |
| 4.2 | After a failed swap the writer goes back, re-applies the change to the new current version and retries, provided its conditions still hold. Tidewater reloads, runs validation again, rebuilds manifests and retries with backoff. | Commit Conflict Resolution and Retry; Metastore Tables |
| 4.3 | A new manifest list is written for every attempt, because the sequence number and the set of manifests change. | Manifest Lists; Sequence Numbers |
| 4.4 | Snapshot ids are positive and must not collide with an existing snapshot. The committer draws ids from the injected `IdSource` and redraws on a collision. | Assignment of Snapshot IDs and current-snapshot-id |
| 4.5 | Ambiguous outcomes (timeout, reset, 5xx) are not described by the table spec. The rule "never delete the attempt's files, look for the attempt id" is a Tidewater rule (plan 3.4), matching the Java `CommitStateUnknownException` handling. | none (project rule) |
| 4.6 | Summary fields: `operation` is required; the count and total fields are the optional metrics of Appendix F. Tidewater writes them from the manifest entries it wrote, and adds its own `tidewater.*` properties. | Snapshots; Appendix F, Optional Snapshot Summary Fields |
| 4.7 | The spec requires strictly increasing snapshot timestamps on a branch only from v4. Tidewater applies "parent timestamp plus one at least" to v2 as well, because catalogs reject a snapshot older than its parent. | Snapshots (paragraph after the field table) |

## 5. Expiry, dangling deletes, orphans (plan 3.5 to 3.7)

| # | Rule as implemented | Spec section |
|---|---|---|
| 5.1 | Expiry keeps every ref's snapshot and each branch's ancestors until they are both older than `max-snapshot-age-ms` and beyond `min-snapshots-to-keep`. This layer supplies reachability before and after; the policy lives in the engine. | Snapshot Retention Policy |
| 5.2 | A file is deleted after expiry only if no remaining snapshot has it live. | Deleting Files |
| 5.3 | Statistics and partition statistics files are reachable while table metadata lists them. Expiry removes the statistics and the partition statistics entries of the snapshots it removes, so their files become unreachable with them. | Table Statistics, Partition Statistics |
| 5.4 | Orphan rules (grace window, listing before metadata, nesting check) are Tidewater rules; the spec only says metadata locations are fully qualified. | File Locations in Metadata; otherwise none |
| 5.5 | The expiry commit requires the table UUID and every ref of the loaded metadata to be unchanged (`assert-ref-snapshot-id` per ref). The REST requirements have none for "no ref was added"; Tidewater checks after the commit that the metadata it replaced is the one it selected from, and deletes no file otherwise (ADR 0073). | Snapshot Retention Policy; REST catalog table requirements |

## Differences between the plan and the spec

1. Position delete scope. Plan 3.2 says a position delete file applies "when the paths match"
   and the plan says "same path via `referenced_data_file` when set, otherwise same
   partition and spec". The spec requires all conditions together: the path matches when
   `referenced_data_file` is set, and the partition (spec id and values) is equal, and the
   sequence number rule holds. Tidewater implements the spec: a delete file in another
   partition never applies, even when its `referenced_data_file` names the data file.
2. Deletion vectors hide position delete files. The spec adds a fourth condition for position
   delete files: no deletion vector applies to the data file. The plan does not mention it.
   Tidewater implements it, so on v3 tables a position delete file that only targets files with
   vectors is reported as dangling.
3. Summary fields. The plan lists a subset of Appendix F. Tidewater writes that subset and the
   per-kind fields of Appendix F (`added-position-delete-files`, `added-equality-delete-files`,
   `added-equality-deletes` and the `removed-` forms). This adds to the plan; nothing is dropped.

No rule in the plan had to be dropped. Both differences in scope make Tidewater apply fewer
deletes than the plan's wording, and exactly the set the spec tells readers to apply.
