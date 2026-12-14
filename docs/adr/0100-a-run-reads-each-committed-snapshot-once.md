# 0100: A run reads each committed snapshot once

Status: accepted

## Context

The latency audit (H1, H2) counted the metadata requests of a compaction of G partition
groups on a table of G manifests, with `bench/model.py` and a counting store:

| Groups | Manifest list GETs | Manifest GETs | Computed minimum (lists, manifests) |
|---|---|---|---|
| 1 | 2 | 2 | 1, 1 |
| 4 | 17 | 32 | 4, 10 |
| 16 | 257 | 512 | 16, 46 |
| 32 | 1025 | 2048 | 32, 94 |

Two causes. Every commit attempt built a fresh `MetadataReader` for its validation and
another for the snapshot it wrote, so the validation of group k read again the snapshots of
groups 1 to k-1 that the run itself had committed. And the builder looked for the entries
it had to remove by opening every manifest of the head in list order, although the plan
had read each entry from a known manifest a moment earlier.

A committed snapshot is immutable: its manifest list, its manifests and therefore its
delta (what it added and removed) never change. Nothing that is derived from them needs to
be read twice by one run.

## Decision

- `iceberg.metadata.SnapshotMemo` holds what a run has read about committed snapshots: the
  delta of each snapshot of the lineage validated last (keyed by manifest list location),
  the manifest list read last, the parsed manifests that the newest snapshot added, and a
  map from each manifest the run rewrote to its replacement. A `Committer` owns one memo
  for its lifetime, and an operation creates one committer per run.
- `added_since` and `check_rewrite` take the reader of the attempt. Validation and the
  snapshot builder of one attempt share that reader.
- `load_located_view` returns, with the view, the manifest each live file's entry was read
  from. `Committer.commit(located=...)` passes that on, and the builder opens only the
  manifests named. A location is advice: a path that is not found where the hint says, or
  whose hint names a manifest the head no longer lists, is searched for in list order as
  before. The memo's map of rewritten manifests keeps a plan's hints valid across the
  run's own commits.
- The plan reads the manifest list through a reader that carries the committer's memo, so
  the first commit builds on the list the plan read.
- The VALIDATE phase keeps its own catalog load.

After the change the table above reads 1 and 2, 4 and 14, 16 and 62, 32 and 126: the
manifest lists are at the minimum, and the manifests are one request per group above it
(see the rejected alternatives). `tests/engine/test_request_budget.py` pins the exact
counts for one group, three groups in three manifests and two groups in one manifest.

## Rejected alternatives

- Keep every manifest the plan parsed for the whole run. It removes the one remaining
  re-read per group, and holds the parsed entries of the whole table in memory for as long
  as the run lasts. The plan benchmark's table is 88 manifests; a production table can
  have thousands. One GET per group was judged the better price.
- Seed the memo with the delta of the run's own commit instead of reading the new
  snapshot back. The delta would then be what the committer meant to write, not what the
  table holds, and the next group's validation would check the run against its own
  intentions. The snapshot is read back once (one list, two manifests) and then kept.
- Drop the VALIDATE phase's catalog load and validate on the state COMMIT loads. That is
  one round trip fewer per group. The harness interleaves other writers at phase
  boundaries, and a validation that no longer looks at the head of its own phase changes
  which interleavings end in which outcome. No evidence document may change in this pass,
  so the load stays.
- Trust a location without the fallback. A hint computed at plan time can be stale after a
  concurrent writer rewrote the manifest, and a removal that is silently not applied
  leaves a file both rewritten and live. The fallback is the previous behaviour.

## Consequences

- Metadata requests of a compaction grow linearly in the number of groups, not
  quadratically. The request budget tests fail on any added request.
- A `Committer` is no longer stateless between commits. It must not be shared by two runs
  on different tables; `EngineContext.committer()` builds a new one on every call, and
  that is the only construction site in the engine.
- The memo is bounded by the lineage between a run's starting snapshot and the head, plus
  one manifest list and the manifests of one snapshot.
- If the harness is later allowed to change its evidence, the VALIDATE load can be
  revisited: it is the remaining catalog round trip above the minimum, one per group.
