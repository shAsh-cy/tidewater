# 0001: Build the committer on PyIceberg's manifest writers and catalog commit

Status: accepted

## Context

Spike S1 asked whether Tidewater can write data and delete manifests and a manifest list, and
commit a snapshot with a ref requirement, through a `SqlCatalog` and a REST catalog, using the
pinned PyIceberg 0.12.0.

Measured on 2026-12-04:

- `pyiceberg.manifest.write_manifest`, `write_manifest_list`, `ManifestEntry`, `DataFile` and
  `ManifestFile` are importable module-level names and write valid v2 manifests with explicit
  or inherited sequence numbers.
- `ManifestWriterV2.content()` always returns DATA and its `_meta` property always writes
  `content=data`. A subclass overriding both writes a delete manifest that PyIceberg and DuckDB
  both read back and apply.
- `Catalog.commit_table(table, requirements, updates)` with `AssertRefSnapshotId`,
  `AddSnapshotUpdate` and `SetSnapshotRefUpdate` commits through `SqlCatalog` (SQLite) and
  through Lakekeeper 0.15.1 (REST, 79 ms on localhost). A second commit against the old head is
  rejected with `CommitFailedException` by both.
- Snapshot summary properties (`tidewater.attempt-id`) survive both catalogs.
- `write_manifest` raises for format version 3; PyIceberg 0.12.0 has no v3 manifest writer.

## Decision

The committer writes manifests with PyIceberg's writers and commits with `Catalog.commit_table`.
It does not use PyIceberg's `Transaction` or `_SnapshotProducer` classes, because they assign
sequence numbers, validate and retry on their own terms and Tidewater must control all three.

Private or semi-private surface, all confined to `tidewater/iceberg/compat.py` with probes:

1. Subclassing `ManifestWriterV2` and overriding `content()` and `_meta` for delete manifests.
2. `ManifestWriter._writer` is not touched; `to_manifest_file()` is used instead.
3. `Snapshot`, `Summary` constructed directly with a caller-chosen snapshot id.
4. `TableMetadata.next_sequence_number()`.
5. `Table` objects built by the catalog are passed back to `commit_table`; no private fields.

## Rejected alternatives

- PyIceberg `Transaction.update_snapshot().overwrite()`: cannot set a starting sequence number
  on added files and cannot write delete manifests.
- Writing Avro manifests with fastavro directly: full control, but duplicates the manifest
  schema for every format version and loses PyIceberg's partition summaries. Kept as the
  fallback if a probe fails in a later PyIceberg.

## Consequences

- A PyIceberg upgrade can break the subclass. The probe in `compat.py` writes and reads back a
  delete manifest at startup of `tidewater doctor`; failure disables delete-manifest writing
  (dangling-delete removal and the test writer) with a clear message.
- v3 manifests cannot be written; see ADR 0005.
