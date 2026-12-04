# 0005: Format v3: read, expire and clean up; refuse to rewrite

Status: accepted

## Context

PyIceberg 0.12.0 reads v3 metadata, manifests and deletion vectors (it read back DuckDB's v3
table correctly in spike S2). `pyiceberg.manifest.write_manifest` raises for format version 3,
so Tidewater cannot produce a spec-correct v3 commit that adds or removes manifest entries
without writing v3 manifests itself (row lineage fields `first_row_id`, deletion vector
`content_offset` and `content_size_in_bytes`, `referenced_data_file`).

## Decision

On v3 tables Tidewater supports the operations that only read manifests and rewrite table
metadata: inspect, plan, snapshot expiry with file cleanup, and orphan cleanup (puffin files
are part of reachability). Compaction and dangling-delete removal on v3 are refused with
`RefusedError` and outcome kind `refused`. The refusal is a tested behavior.

Consequences for the plan's P1 items:

- Invariant I6 (row lineage) has no rewritten rows to check; it is reported as not applicable.
- Mutant B13 (row lineage not preserved) is not applicable and is published as such.
- The model-tier test writer does not write deletion vectors. DuckDB writes them in the engine
  tier, where expiry and orphan cleanup on v3 are exercised.

## Rejected alternatives

- Writing v3 manifests with fastavro: possible, but a full second manifest writer, plus row
  lineage materialization, is larger than the rest of the committer. Deferred.
- Committing v2-shaped manifests into a v3 table: readers may accept it, but it is not
  spec-correct and would drop row lineage. Rejected outright.

## Consequences

v3 compaction is the largest functional gap. It is listed in the README limitations and in
`docs/STATUS.md`.
