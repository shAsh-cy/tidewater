# 0073: Expiry requires every ref unchanged and checks the commit before deleting files

Status: accepted

## Context

Expiry selected snapshots from the metadata it loaded and committed the removal with one
requirement, the table UUID (ADR 0023). The catalog applies the removal to whatever metadata
is current at the swap, and removing a snapshot also removes every ref that points at it.
The spec review (H1) ran two writers in that window. A tag created on an old snapshot was
dropped with the snapshot and the file only that snapshot had live was deleted. A rollback of
`main` to an older snapshot left the table with no `main` branch, and the file of the
rolled-back-to snapshot was deleted. Both ended as `committed`.

When another process expired one of the same snapshots first, PyIceberg raised a plain
`ValueError`, which `PyIcebergCatalog.commit` passed on unclassified.

## Decision

- The expiry commit carries `AssertRefSnapshotId` for every ref of the loaded metadata,
  `main` included (`engine.expiry.ref_requirements`). A ref that moved is a definite
  conflict; the existing retry loads again and selects again.
- A ref created under a new name cannot be named in a requirement. After the commit and
  before any file is read for cleanup, `engine.expiry.commit_surprise` compares the
  committed metadata with the attempt: `main` must still exist, the refs must be exactly the
  loaded refs minus the refs the attempt removed, and the last entry of the metadata log
  must be the metadata file the selection was made from. When any of these fails, no file is
  deleted and the outcome is `safety-abort` with "expired N snapshot(s), removed M ref(s);
  file cleanup aborted, no file was deleted: <why>".
- `PyIcebergCatalog.commit` classifies `ValueError`: the stale sequence number error and
  "Snapshot with snapshot id N does not exist" are definite conflicts (the update is applied
  before the swap, so nothing changed); every other `ValueError` is an ambiguous outcome,
  because it can also come from reading the catalog's answer. `load` reports a `ValueError`
  as `UntrustedMetadataError`.

## Rejected alternatives

- Keep only the UUID requirement and rely on the comparison after the commit. The rollback
  case would still lose `main` in the metadata; a requirement prevents it.
- Compare refs only. A tag created and dropped inside the window leaves the refs before and
  after equal. The metadata log is the one field that shows another commit was in between.
- Treat every `ValueError` from the commit as a conflict. A response the client cannot parse
  arrives after the swap; calling that a conflict would let cleanup code treat a landed
  commit as rejected.

## Consequences

- A tag created on a snapshot between the load and the swap, under a name that did not
  exist, is still removed from the metadata together with its snapshot. No requirement of
  the catalog protocol can prevent that. Its files stay, so the snapshot can be restored
  from the previous metadata file; the outcome says that cleanup was aborted. This residual
  is listed in the review resolution.
- Any commit by another writer between the load and the swap that does not move a ref (a
  property change, for example) also aborts the file cleanup of that run. The files become
  orphans and orphan cleanup removes them after the grace window.
- A catalog that does not record the replaced metadata file in the metadata log makes every
  expiry end with the cleanup aborted. PyIceberg's SQL catalog records it. The REST path was
  read, not run.
- A concurrent append during expiry is now a conflict and a retry instead of a commit that
  happened to be compatible. Expiry under constant writes can exhaust its retry budget.
- Tests: `tests/engine/test_expiry.py` (section "races between the load and the swap"),
  `tests/iceberg/test_catalog.py`.
