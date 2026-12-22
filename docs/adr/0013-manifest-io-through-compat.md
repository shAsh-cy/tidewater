# 0013: Manifests are read and written through `compat`, not PyIceberg's defaults

Status: accepted

## Context

ADR 0001 keeps the committer on PyIceberg's models. Using PyIceberg 0.12.0's manifest functions
as they are does not work for Tidewater. Each point below was observed by running the code:

- `ManifestFile.fetch_manifest_entry` reads with `DEFAULT_READ_VERSION = 2`. The v2 read schema
  has no `referenced_data_file`, `content_offset` or `content_size_in_bytes`, so those values
  are dropped, also for v3 manifests.
- `ManifestWriterV2` writes data manifests only and its file schema has no field 143
  (`referenced_data_file`), which the spec allows in v2 and which rewrite validation uses.
- `AvroOutputFile` takes its sync marker from `os.urandom`, so two runs never produce the same
  bytes.
- `Snapshot.manifests` keeps a process-wide cache keyed by manifest list path.
- `write_manifest` raises for format version 3, and v3 table metadata cannot be serialized.

## Decision

`tidewater.iceberg.compat` is the only module that touches these APIs.

- Reading: `parse_manifest_list` and `parse_manifest` read the Avro bytes with `AvroFile` and
  the v3 entry schema, which is a superset that also reads v1 and v2 files. Sequence number and
  snapshot id inheritance is applied in `compat`, in one place. No PyIceberg cache is used;
  `metadata.MetadataReader` caches per call and does one bounded GET per file.
- Writing: a `ManifestWriterV2` subclass writes data or delete manifests, adds optional field
  143 to the v2 file schema, and uses the first 16 bytes of the SHA-256 of the file location as
  the sync marker. The manifest list writer does the same. File names come from the injected
  `IdSource`.
- Records in memory use the v3 layout for every format version.
- Each wrapped API has a probe in `compat.run_probes`.

## Rejected alternatives

- Use `fetch_manifest_entry` and infer `referenced_data_file` from the `file_path` bounds:
  truncated bounds make the inference wrong for long paths, and deletion vectors would still be
  unreadable.
- Write manifests with fastavro: a second, unrelated encoder whose output would need its own
  cross-checks against PyIceberg and DuckDB.
- Accept random sync markers and compare decoded manifests in the determinism test: the plan
  asks for byte-identical files, and byte comparison finds more.

## Consequences

Manifests and manifest lists are byte-identical for the same seed, clock and inputs.
PyIceberg and DuckDB 2.0.1 read the manifests, including field 143. The sync marker is no
longer random; Avro uses it only to find block boundaries, and a location names one file. What
is not deterministic is outside this module: PyIceberg names `metadata.json` files with
`uuid4` and stamps `last-updated-ms` and the table UUID from the system clock. v3 test tables
exist only as in-memory metadata plus real manifests and puffin files.
