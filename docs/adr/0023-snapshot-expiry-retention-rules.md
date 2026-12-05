# 0023: Snapshot expiry retention rules

Status: accepted

## Context

Expiry has two sources of policy: the engine config (`older_than_ms`, `retain_last`) and the
table's own properties and refs (`history.expire.max-snapshot-age-ms`,
`history.expire.min-snapshots-to-keep`, `history.expire.max-ref-age-ms`, and the per-ref
overrides in the Iceberg spec). The two can disagree, and the plan does not say which wins.

## Decision

`engine/expiry.py`, function `policy_for` and `select`:

- `older_than_ms` is an age relative to the injected clock, not a timestamp. A snapshot is
  old when `timestamp_ms < now_ms - age`.
- Age: an explicit `older_than_ms` wins over the table property; without either the age is
  5 days, the Iceberg default.
- Number to keep: the larger of `retain_last` and the table property, never under 1.
- Each branch is walked from its head through the ancestors still in the metadata. A
  snapshot is kept while fewer than the minimum are kept or it is not yet old. Per-ref
  `min-snapshots-to-keep` and `max-snapshot-age-ms` override the table-wide values for that
  branch.
- A tag keeps exactly its snapshot.
- A ref other than `main` whose snapshot is older than its maximum ref age (per ref, then
  the table property) is removed. `main` is never removed. A ref that points at a snapshot
  no longer in the metadata is removed.
- A snapshot no ref reaches is expired by age alone.
- The current snapshot of `main` is never expired.
- With `apply`, the selection is computed again from the current metadata and then
  restricted to the snapshot ids and refs the plan names. The plan can narrow what expires,
  never widen it.

The commit removes refs and snapshots in one metadata update through
`Committer.commit_metadata`, with a requirement on the table UUID, and is retried on a
definite conflict by computing the update again from the fresh metadata. Concurrent appends
survive.

Files are deleted after the commit: the set reachable from the expired snapshots minus the
set reachable from the metadata after the commit, through the deletion proof (ADR 0022).

## Rejected alternatives

- Let the table property always win. An operator who passes an explicit age expects it to
  apply; the property stays the default for runs that pass none.
- Let an explicit `retain_last` lower the table's minimum. Keeping fewer snapshots than the
  table asks for removes time-travel targets the owner configured on purpose. The larger
  value is the safe reading.
- Treat `older_than_ms` as an absolute timestamp, as the Spark procedure does. A plan file
  records the config, and an absolute time in a config that is reused day after day is a
  trap.

## Consequences

- Expiry works on v1, v2 and v3 tables, because it writes no manifests.
- Old metadata.json files that leave the metadata log are not deleted by expiry. They become
  orphans and orphan cleanup removes them after the grace window.
- A table property that is not an integer is a usage error, not a silent default.

## Update

The requirement on the table UUID alone was not enough: a ref created or moved between the
load and the swap was dropped with its snapshot and its files were deleted. The commit now
also requires every ref of the loaded metadata to be unchanged, and file cleanup runs only
when the committed metadata matches the attempt. See ADR 0073.
