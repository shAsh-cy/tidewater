# 0072: The table location is untrusted: overlap check in the proof

Status: accepted

## Context

Every delete is confined to the table location, and the table location is a field of the
table metadata, which the threat model treats as untrusted. The check "abort when the
location nests with another table's" ran only in orphan cleanup. The security review (H2)
created a table at the location of another table, named the other table's live data file in
one snapshot and dropped it in the next. Snapshot expiry then found the file inside "the
table location", authorized and unreachable from this table's metadata, and deleted it. The
other table's metadata still referenced it.

## Decision

The overlap check is part of the deletion proof. `engine.proof.prove` asks the catalog for
the location of every table (`Catalog.table_locations`) and, when the table's location
equals, contains or lies inside another table's, rejects every path of the request with the
reason "the table location overlaps the location of: <tables>". Nothing is looked up and
nothing is deleted. The rule is `engine.proof.shared_location_problem`; orphan cleanup calls
the same function for its early abort.

Because the check sits in the proof, every delete path has it: expiry cleanup, orphan
cleanup and the cleanup of a failed compaction group.

Snapshot expiry keeps its metadata commit. Removing snapshots from this table's metadata
changes no file of the other table. The outcome is `safety-abort` with the reason "expired N
snapshot(s), removed M ref(s); file cleanup aborted: ...", so the operator sees both facts.

## Rejected alternatives

- Check only in `Deleter.delete`. The proof is the documented single gate; a second gate
  beside it would be one more place to forget.
- Refuse the expiry before its metadata commit. The commit is harmless to the other table,
  and refusing would leave an overlapping table without any way to shed snapshots.
- Trust the location when the catalog assigned it. The catalog accepts a location given at
  creation, which is how the review built the case.

## Consequences

- Each proof costs one `table_locations` call, which loads every table of the catalog once.
  On a catalog with many tables this is the dominant catalog cost of a cleanup. It is not
  cached: a table can be created between two proofs.
- The check sees only tables of the same catalog. A table of another catalog, or files that
  no catalog knows, at an overlapping location are not seen. The threat model says so.
- Two tables that share a location on purpose can no longer be cleaned by Tidewater.
- Tests: `tests/engine/test_expiry.py` (the review's case end to end),
  `tests/engine/test_proof.py` and the existing orphan test.

## Update: reads are confined and bounded too

The security review found the same assumption on the read side (M1, M2, M3).

Reads were not confined. A snapshot that names another table's manifest list was followed:
the reachable set held the other table's paths, the reader returned its rows, and
compaction read its data files before the committer refused the commit. `MetadataReader`
now checks every manifest list and manifest location with the path guard before the fetch,
and every data and delete file location before it hands out a `FileRef`
(`iceberg.metadata`). Such metadata ends an operation as a safety abort and nothing of the
other table is requested. The current metadata file itself is read by the catalog client,
not by this reader; its location comes from the catalog, not from the table.

A consequence: a table with data files outside its location (files registered in place, or
a `write.data.path` elsewhere) cannot be maintained by Tidewater. Writes and deletes there
were already refused.

Limits did not bound memory. The entry count of a manifest was compared with its limit
after every entry had been parsed, and deflate makes entries nearly free on disk: 400,000
copies of one entry in 340 KB took about 1 GB (measured by the review). Now:

- `iceberg.avro_limits.check_container` reads the Avro block headers before anything is
  decoded. The entry count of each block is stated there, so a file over the count limit is
  refused without parsing an entry. A `deflate` or uncompressed block is also measured, in
  pieces, and refused when it decodes to more than `max_decoded_block_bytes` (256 MiB).
- `compat.parse_manifest` and `parse_manifest_list` count while iterating as a second line.
- The default `max_entries_per_manifest` drops from 2,000,000 to 500,000. At the measured
  2.8 KB per parsed entry that is about 1.4 GB for one manifest at the limit, which is still
  large; the limit is a parameter of `MetadataLimits`.
- A Parquet delete file is read only when the size in its manifest entry and the
  uncompressed size in its own footer are within 1 GiB, and a deletion vector only when its
  stated size is within 64 MiB (`iceberg.delete_index.read_delete_parquet`,
  `iceberg.scan.DeleteFileCache`). A delete file Arrow cannot read is
  `UntrustedMetadataError`.

Not bounded: blocks of an Avro file compressed with snappy, zstandard or bzip2 are not
measured before decoding (only their entry count is checked), and data files are streamed
in batches without a size check.

Tests: `tests/iceberg/test_avro_limits.py`, `tests/iceberg/test_scan.py` (section "limits
on delete files"), `tests/engine/test_read_confinement.py`.
