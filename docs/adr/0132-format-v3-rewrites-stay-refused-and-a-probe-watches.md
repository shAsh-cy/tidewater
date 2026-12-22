# 0132: Rewrites of format v3 stay refused, and a probe watches for the missing API

Status: accepted

## Context

ADR 0005 refuses compaction and dangling-delete removal on format v3. A correct v3 rewrite keeps
`_row_id` and `_last_updated_sequence_number` of every row it moves, which needs v3 manifests, a
v3 manifest list, v3 table metadata, and data files that hold both columns. The question was
whether the pinned PyIceberg 0.12.0 can write one. It cannot. From its installed code and from
calling it (paths are below `pyiceberg/`):

| Needed | What 0.12.0 does | Where |
|---|---|---|
| A v3 manifest | `write_manifest` raises `ValueError: Cannot write manifest for table version: 3`; `append` and `overwrite` on a v3 table end here | `manifest.py:1302` |
| A v3 manifest list, with `first_row_id` per manifest | `write_manifest_list` raises `ValueError` | `manifest.py:1444` |
| Table metadata | `TableMetadataV3.model_dump_json` raises `NotImplementedError`, so no catalog that writes metadata itself can create a v3 table | `table/metadata.py:588` |
| An upgrade from v2 | `upgrade_table_version(3)` raises `ValueError` | `table/__init__.py:333` |
| The row ids of the rows to move | A scan that selects `_row_id` or `_last_updated_sequence_number` raises `Could not find column`; no code reads or writes the two reserved columns | `schema.py:322` |

What exists is `first_row_id` in the manifest schemas and `next-row-id` in the metadata model:
enough to read a v3 table, not to write one. `pyiceberg-core` 0.10.1 offers partition transforms,
a manifest reader and a DataFusion table, and no writer.

## Decision

- The refusal stays as ADR 0005 has it, with its tests. Invariant I6 and mutant B13 stay not
  applicable.
- `compat.run_probes` has a probe `format-v3-writers-absent`. It calls the first three APIs of the
  table and passes while each refuses. Once one accepts format v3 the probe fails, so
  `test_every_probe_passes_on_the_pinned_pyiceberg` and `tidewater doctor` fail with the name of
  the API, and this decision has to be taken again before the new version is pinned.

## Rejected alternatives

- Writing the v3 manifests, the list and the row lineage columns ourselves: rejected in ADR 0005
  for its size, and nothing has changed since.
- A probe that only reports the state: nobody reads a line that is always green.

## Consequences

The probe sees that an API exists, not that it is correct. An implementation needs, besides the
writer, a projection of the two row lineage columns that fills them from `first_row_id` and the
position where they are null, an I6 check in the harness, and mutant B13.
