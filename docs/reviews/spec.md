# Review: Iceberg spec correctness

**Verdict.** The core spec mechanics are right: sequence number assignment and inheritance, EXISTING and DELETED entries in rewritten manifests, the `<=` and `<` delete rules, and the manifest, manifest-list and summary fields all checked out against the spec text and against PyIceberg and DuckDB as independent readers. The problems are in the concurrency edges around those mechanics. I reproduced three high-severity defects against a real SqlCatalog: snapshot expiry can drop a concurrently created tag or the `main` branch and then delete its files; an ambiguous commit followed by an ordinary error deletes replacement files that the in-flight commit can still reference; and a rollback of `main` to the starting snapshot between two compaction groups resurrects a deleted row. There is also one medium divergence from the Java reference on what counts as an unpartitioned spec, plus a few low items.

Experiment scripts are in `<scratch>/spec/exp/` (`common.py`, `exp1_expiry_race.py` to `exp5_void_spec.py`). They reuse `tests/engine/support.Env` (SqlCatalog on SQLite, LocalStore in a temp directory). Nothing in the repository was modified; `git status` stayed clean.

## High

### H1. Expiry commits with only a table-UUID requirement, so a ref created or moved between load and swap is silently dropped and its files deleted

- **Where:** `src/tidewater/engine/expiry.py:266-272` (`_build` returns `(AssertTableUUID,)` only), `src/tidewater/iceberg/committer.py:247-279` (`commit_metadata`), `docs/adr/0023-snapshot-expiry-retention-rules.md` ("with a requirement on the table UUID").
- **What is wrong:** The selection comes from the state the engine loaded, but the catalog applies `RemoveSnapshotsUpdate` to whatever metadata is current at swap time. PyIceberg's handler (`pyiceberg/table/update/__init__.py:514-550`) also removes every ref that points at a removed snapshot; the Java `TableMetadata.Builder` does the same, so a REST catalog behaves alike. Any ref that another writer points at a to-be-expired snapshot inside that window is removed with the snapshot. CLEANUP then deletes the files, and the deletion proof agrees because the committed metadata no longer references them.
- **Verified by `exp1_expiry_race.py`** (a catalog wrapper runs a concurrent writer just before forwarding the commit):
  - Case A: a tag `audit` is created on an old snapshot. Outcome is `committed expired 3 snapshot(s), removed 0 ref(s); deleted 6 file(s)`. The tag is gone, the tagged snapshot is gone, and the data file only that snapshot had live is deleted from storage.
  - Case B: `main` is rolled back to an older snapshot. Afterwards `refs == []`, `current-snapshot-id` is None, a PyIceberg scan returns 0 rows, and the rolled-back-to snapshot's data file is deleted. The outcome still reports `committed ... removed 0 ref(s)`.
- **Related, from reading:** if another process expires one of the same snapshot ids in that window, PyIceberg raises a plain `ValueError` ("does not exist"). `PyIcebergCatalog.commit` (`src/tidewater/iceberg/catalog.py:92-95`) re-raises it unclassified.
- **Suggested fix:**
  - Send `AssertRefSnapshotId` for every ref in the loaded state, `main` included. A concurrent append then becomes a definite conflict, which the existing retry already handles by selecting again.
  - A ref with a new name cannot be covered by a requirement. Before CLEANUP, compare the committed state against the attempt (refs removed must equal `selection.removed_refs`, and `main` must still exist) and skip file deletion with a safety abort if they differ.
  - Update ADR 0023 and add tests for both cases.

### H2. After an ambiguous attempt, a non-ambiguous error from the next attempt is treated as a definite failure and the replacement files are deleted while the first commit can still land

- **Where:** `src/tidewater/iceberg/committer.py:224-245` (`_load` and `_prepare` at 227-231 are outside the ambiguity handling), `src/tidewater/engine/outcomes.py:38-44` (`may_delete_written_files`), `src/tidewater/engine/compaction.py:316-333` (`_cleanup`).
- **What is wrong:** `commit()` remembers ambiguous attempts in `unresolved` and converts budget exhaustion to `AmbiguousCommitError`. But if the next loop iteration raises anything else from `_prepare` while `unresolved` is non-empty, that error propagates as is. Examples are a store error reading the parent manifest list, `UntrustedMetadataError`, `RefusedError` or a validation error. Compaction then treats the group as definitely failed and deletes its replacement data files. The proof passes because the first attempt has not landed yet. If the catalog applies the first request afterwards (client timeout, server completes), the branch head references deleted files. The first attempt's requirements still hold because the head has not moved.
- **Verified by `exp2_ambiguous_then_error.py`:** the first commit raises `AmbiguousCommitError` and is held back, then one manifest-list GET fails with `TransientStoreError`. The outcome is `failed`, and cleanup deletes the one replacement parquet file. After the held request is delivered to the real catalog, the head's only data file does not exist in storage and a read fails with `ObjectNotFoundError`.
- **Suggested fix:** in `Committer.commit`, while `unresolved` is non-empty, wrap every exception from `_load`, `_landed` and `_prepare` in `AmbiguousCommitError` (keep the cause). Add a test with a delayed-delivery catalog like the one in the experiment.

### H3. A delete file is dropped based on "this run already rewrote those files" without checking that the earlier group's commit is still in the branch

- **Where:** `src/tidewater/engine/compaction.py:63-94` (`removable_deletes`, `already_rewritten`), `:259` and `:299`; `src/tidewater/iceberg/metadata.py:195-216` (`lineage_since` returns an empty window when head equals the starting snapshot).
- **What is wrong:** Group N decides a delete file is removable because the only other files that need it were rewritten by earlier groups of the same run. Nothing at commit time checks that those earlier inputs are still not live at the head. If `main` is rolled back to the starting snapshot between two groups, the starting snapshot is still an ancestor (it is the head), the validation window is empty, and `_plan_removals` only checks that removed paths are live. Group N commits and removes a delete file that the restored files of group N-1 need again.
- **Verified by `exp3_rollback_between_groups.py`:** two day partitions, one global equality delete on keys 1 and 11. Group 1 commits, `main` is rolled back to the starting snapshot with PyIceberg, and the run finishes with `committed 2 of 2 group(s) committed`. Afterwards no delete file is live and key 1 is back, in both Tidewater's reader and DuckDB.
- **Trigger is narrow** (a rollback to exactly the starting snapshot during a multi-group run), but the result is a resurrected row and a success outcome.
- **Suggested fix:** carry the "assumed gone" paths in `RewriteValidation` and have the committer reject the attempt when any of them is live in the head it builds on. Alternatively, recompute `removable_deletes` against the head view on every attempt, as ADR 0024 does for dangling deletes.

## Medium

### M1. "Unpartitioned spec" is decided by an empty partition tuple, so an all-void spec is not treated as global

- **Where:** `src/tidewater/iceberg/delete_index.py:43-45` (`is_global_delete`), used by `DeleteIndex`, `engine/compaction.py:77-81` and dangling removal.
- **What is wrong:** On a v1 table, removing partition fields replaces them with `void` transforms, and the spec keeps its fields after an upgrade to v2. Java's `PartitionSpec.isUnpartitioned()` is true when every transform is void, and `DeleteFileIndex` (line 625 on current main) puts equality deletes of such a spec into the global set. Tidewater sees a one-value tuple `(None,)` and scopes the delete to that spec and partition only.
- **Verified by `exp5_void_spec.py`:**
  - PyIceberg produces `1000: ts_day: void(2)` for a v1 table after `remove_field`, and the spec is still there after the upgrade to v2.
  - For an equality delete under that spec, `is_global_delete` is False, it does not apply to an older data file of spec 0, and `DeleteIndex.dangling()` reports it.
  - The Java behaviour was read from `PartitionSpec.java` and `DeleteFileIndex.java`, fetched with curl. No Java reader was run.
- **Consequence:** on such a table, dangling removal would drop a delete that Spark and Flink still apply, and compaction would not apply it to rewritten rows. The spec text only says "unpartitioned", so this is a divergence from the reference implementation rather than from the letter of the spec.
- **Suggested fix:** decide globality from the spec (no fields, or all transforms void), not from the tuple length. That needs the spec, or a flag on `FileRef`, passed into the index.

## Low

### L1. Path-scoped position deletes are partition-checked; Java applies them by path alone

- **Where:** `src/tidewater/iceberg/delete_index.py:120-126`, ADR 0011.
- Tidewater follows the spec text. Java `DeleteFileIndex.findPathDeletes` looks up file-scoped position deletes by path with no partition comparison. The two only differ on malformed tables where a delete file's partition tuple does not match its data file, but there Tidewater would call the delete dangling while Spark still applies it.
- From reading only. Worth a sentence in ADR 0011, or a refusal when `referenced_data_file` names a live file in another partition.

### L2. A failed manifest-list PUT can reappear after cleanup, and one test fails in a full run because of it

- **Where:** `src/tidewater/store/fileio.py:170-173` (`_StoreOutputStream.close`).
- When `put` raises, `super().close()` is never reached, so the stream stays open and not abandoned. A later `close()` from the `BytesIO` finalizer puts the object again, after `Committer._delete_unreferenced` already ran. The result is an orphan manifest list. It is harmless to readers, but it contradicts the cleanup claim.
- **Evidence:** `tests/iceberg/test_committer.py::test_store_failure_while_building_cleans_up_and_raises` failed in both of my runs of `pytest tests/iceberg tests/engine` (an extra `snap-...avro` at line 737) and passes when run alone. The mechanism is from reading; I did not isolate the finalizer timing.
- **Suggested fix:** set `_abandoned = True`, or call `super().close()` in a `finally`, when the put fails.

### L3. Expiry leaves partition-statistics entries for expired snapshots

- **Where:** `src/tidewater/engine/expiry.py:180-186` (`removal_updates`).
- PyIceberg's `RemoveSnapshotsUpdate` removes `statistics` entries for the removed snapshots but not `partition-statistics`; Java removes both. The entries stay in the metadata, so their files stay reachable and are never deleted. This is safe but leaks.
- From reading. Add `RemovePartitionStatisticsUpdate` for the expired ids.

### L4. An ancestor of a tag that is on no branch expires regardless of age

- **Where:** `src/tidewater/engine/expiry.py:159-166`.
- `referenced` includes the ancestry of tags, so such a snapshot is expired immediately, while a snapshot on no ref at all is kept until it is old. Java treats tag ancestors as unreferenced and keeps them by age. The spec's step 5 allows either.
- From reading. The internal rule is inconsistent with ADR 0023's "a snapshot no ref reaches is expired by age alone".

### L5. A live v2 entry with a null data sequence number reads as 0

- **Where:** `src/tidewater/iceberg/compat.py:162` and `:325-335`.
- An EXISTING entry with a null sequence number in a manifest whose sequence number is not 0 is invalid. It becomes `data_sequence_number=0`, which makes every equality delete apply to it during a rewrite.
- From reading. Raising `UntrustedMetadataError` would fail closed.

## Checked and found correct

- **Sequence numbers** (`exp4_manifests.py`, raw entries read back with PyIceberg):
  - A replacement file is ADDED with the explicit starting data sequence number (5) and an inherited file sequence number (6).
  - EXISTING entries in rewritten data and delete manifests keep their original data and file sequence numbers and snapshot ids.
  - DELETED entries carry the new snapshot id and the original sequence numbers.
  - Manifest-list `sequence_number`, `min_sequence_number`, `added_snapshot_id` and the file and row counts are right, including manifests that hold only DELETED entries.
  - PyIceberg 0.12.0 handles a minimum sequence number of 0 correctly (`manifest.py:1149-1150`).
- **Snapshot fields and summary** (same experiment): the `replace` snapshot has the correct parent, `last-sequence-number + 1`, and Appendix F counts and totals that equal the actual live counts (3 data files, 1 delete file, 11 records). Field names match Appendix F. Tidewater's reader, DuckDB and PyIceberg agree on the rows.
- **Delete applicability** (`delete_index.py`, `scan.py`) against the Scan Planning section of the spec as fetched today:
  - `<=` for position deletes and vectors, strict `<` for equality deletes.
  - Spec id and partition equality, and a vector hiding position delete files.
  - Null-safe equality matching, with a missing column read as null.
  - Equality ids on nested fields fail closed with `UntrustedMetadataError`.
- **A delete file dropped in the same commit while another file needs it:** `removable_deletes` keeps a delete that any other live file of the starting view needs. `exp4` shows an equality delete kept as EXISTING while a position delete in the same manifest is removed. With the exception of H3, I found no path where a concurrent append, equality delete or external rewrite makes a removed delete applicable again; by the sequence rules a new file cannot fall under an old delete unless its inputs did.
- **Validation window** (`validation.py`, `metadata.added_since`, `lineage_since`):
  - It is re-run on every attempt against the freshly loaded head.
  - It reads every manifest each intermediate snapshot added, with snapshot-id inheritance for null entry ids.
  - It raises a conflict when the starting snapshot is not an ancestor, when a parent in the chain was expired (PyIceberg nulls the parent id), or when the branch has no snapshot.
  - A concurrent removal of a group file is caught twice (DELETED entries, and `_plan_removals` requiring liveness in the parent).
  - `bounds_may_include` stays sound with truncated bounds.
- **ADR 0020:** replacement files at the starting sequence number are correct for equality deletes committed before, at and after the start, including deletes with the same sequence number as the starting snapshot.
- **Commit protocol:** requirements are table UUID plus the branch at its parent snapshot. A stale sequence number is mapped to a definite conflict. Manifests of a definitely rejected attempt are never shared with another attempt. An ambiguous attempt's files are never deleted by the committer itself, and `find_attempt` resolves a landed attempt.
- **Expiry selection** (`expiry.select`) against the spec's Snapshot Retention Policy and Java `RemoveSnapshots`: per-branch minimum and age, per-ref overrides, tags keep exactly their snapshot, `main` is never removed, ref age is measured on the ref's snapshot. Cleanup deletes only what the expired snapshots had live minus everything reachable from the committed metadata, so shared manifests and files stay.
- **Reachability** (`reachability.py`): walks every snapshot in the metadata rather than only `main`; covers manifest lists, manifests, live data and delete files, statistics and partition statistics, the current metadata file and the metadata log; an unreadable manifest raises instead of being skipped.
- **Dangling removal:** uses the exact index and re-checks revival on every loaded state (ADR 0024), including data files added with an explicit older sequence number.

## Not reviewed

- REST catalog behaviour. Everything was run on SqlCatalog; the claims about REST in H1 and H2 come from reading PyIceberg and Java code.
- Reading v3 tables end to end: deletion vector decoding and Puffin offsets were read, not exercised.
- `datafile.py` metrics and bounds encoding, `paths.py` and orphan cleanup beyond reading; Hadoop-style tables (`version-hint.text` is not in the reachable set).
- The harness, bench, adapters, CLI and web directories.
- Non-Parquet data or delete files, and manifests whose old spec references a dropped source column.
- The full test suite: I ran only `tests/iceberg` and `tests/engine`. The one failure reported is L2; the pass count was not captured.

## Resolution

The text above is the review as received. The only characters changed are the scratch
directory of the review session, written here as `<scratch>`, because the repository's
text check rejects the original path.

Status values: fixed, partly fixed, not fixed, for the owner (the fix lies in a part of
the repository this fix pass does not own). "Covering test"
names a test that fails without the fix unless the row says otherwise.

| Finding | Status | Date | Covering test | What remains |
|---|---|---|---|---|
| H1 expiry commits with only a table-UUID requirement | partly fixed | 2026-12-05 | `tests/engine/test_expiry.py::test_a_rollback_of_main_between_load_and_swap_is_a_conflict_and_main_survives`, `::test_a_moved_tag_between_load_and_swap_is_a_conflict_and_keeps_its_snapshot`, `::test_a_tag_created_between_load_and_swap_stops_the_file_cleanup`, `::test_a_snapshot_expired_by_another_process_is_a_conflict_not_a_raw_error` | A ref created under a new name between load and swap is covered by no requirement the catalog API offers. The catalog drops it with its snapshot; Tidewater detects that from the metadata log and deletes no file, so it can be restored. The metadata-log behaviour of a REST catalog was read, not run. ADR 0073. |
| H2 non-ambiguous error after an ambiguous attempt | fixed | 2026-12-05 | Same tests as security H1. | Nothing. ADR 0070. |
| H3 delete dropped because "this run already rewrote those files" | fixed | 2026-12-05 | `tests/engine/test_compaction.py::test_a_rollback_between_groups_keeps_the_delete_the_restored_files_need`, `tests/iceberg/test_validation.py::test_an_assumed_gone_file_must_have_been_removed_and_not_added_again` | Nothing. ADR 0074. `RewriteValidation` gained `assumed_gone_paths`. |
| M1 unpartitioned spec decided by an empty partition tuple | fixed | 2026-12-05 | `tests/iceberg/test_delete_index.py::test_an_equality_delete_under_an_all_void_spec_is_global`, `tests/engine/test_compaction.py::test_a_delete_under_an_all_void_spec_applies_to_every_partition` | Nothing. `FileRef` gained `unpartitioned_spec`. ADR 0011, Update. |
| L1 path-scoped position deletes are partition-checked | not fixed (documented) | 2026-12-05 |  | ADR 0011 now has the sentence the review asked for. Behaviour follows the spec text and differs from Java only on malformed tables. |
| L2 a failed manifest-list PUT can reappear after cleanup | fixed | 2026-12-05 | `tests/store/test_fileio.py::test_a_failed_put_is_not_repeated_by_a_later_close` | Nothing. |
| L3 expiry leaves partition-statistics entries | fixed | 2026-12-05 | `tests/engine/test_expiry.py::test_partition_statistics_of_an_expired_snapshot_are_removed_and_deleted` | If another process removes the same entry between load and swap, the catalog's error is reported as an ambiguous commit and no file is deleted. |
| L4 an ancestor of a tag that is on no branch expires regardless of age | not fixed |  |  | The spec allows either reading. Changing which snapshots expire is a retention decision (ADR 0023) and would change what existing plans select; it needs its own decision, not a line in a fix pass. |
| L5 a live v2 entry with a null data sequence number reads as 0 | fixed | 2026-12-05 | `tests/iceberg/test_compat.py::test_an_entry_that_cannot_inherit_a_sequence_number_is_refused` | Nothing. Such an entry is `UntrustedMetadataError`. |
