# 0014: Commit outcomes: what is deleted, what is retried, which error is raised

Status: accepted

## Context

A catalog commit has three outcomes: it landed, it was rejected, or the caller cannot tell
(timeout, connection reset, server error, a store error while PyIceberg wrote metadata). The
manifests of a rejected attempt are garbage. The manifests of an attempt with unknown outcome
may be part of the table. Deleting them when the commit did land corrupts the table. The plan
leaves several details open; they are fixed here.

## Decision

- Every attempt gets a fresh attempt id from the `IdSource`, written to the snapshot summary as
  `tidewater.attempt-id`.
- Definite conflict (`CommitConflictError`): the attempt's manifests and manifest list are
  deleted, then the committer backs off, reloads, validates again and builds again on the new
  head. Validation runs in `_prepare`, which every attempt calls; there is no path around it.
- Unknown outcome (`AmbiguousCommitError`): nothing is deleted, ever. The attempt is kept in an
  unresolved set. After every reload the committer searches all snapshots for any unresolved
  attempt id. A hit is success with `resolved_ambiguity` set. No hit means the attempt has not
  landed yet, and the change is prepared again. Because the next attempt asserts the branch
  head it loaded, a late landing of the earlier attempt turns it into a definite conflict, and
  the reload after that finds the earlier attempt.
- When the retry budget ends while unresolved attempts exist, the error is
  `AmbiguousCommitError`, not `RetriesExhaustedError`: the caller must not clean up. A failed
  reload after an unknown outcome is also `AmbiguousCommitError`.
- PyIceberg's `ValueError` for a snapshot whose sequence number is stale (another branch
  advanced the table) is mapped to `CommitConflictError`. Other `ValueError`s pass through.
- A path outside the table location raises `PathSafetyError`, checked for every added and
  removed path and for the metadata directory before any write. `RefusedError` is kept for
  unsupported format versions and deletion vector writes.
- A removed path that is not live at the head raises `ValidationConflictError`: on a retry it
  means a concurrent commit removed it.
- The snapshot timestamp is the larger of the clock and the parent's timestamp plus one.
- Backoff is `min_wait + draw * (ceiling - min_wait)`, with the ceiling doubling per attempt
  up to `max_wait`; the draw comes from the `IdSource`, the wait from `Clock.sleep_ms`.
- Summary counts are tallied from the entries handed to the manifest writers
  (`snapshot_build.WrittenTally`), not from the planned change.

## Rejected alternatives

- Delete on unknown outcome after one reload shows nothing: the commit can still land after
  the reload. This is the failure the plan warns about.
- Stop at the first unknown outcome: safe, but one timeout would fail every job even when a
  reload proves the commit landed.
- Raise `RefusedError` for path violations: it would mix a safety violation with a planned,
  documented refusal in reports.

## Consequences

Unknown outcomes that did not land leave unreferenced manifests behind; orphan cleanup removes
them after its grace window. Callers must treat `AmbiguousCommitError` as "do not delete
anything this job wrote".

## Update (review fix pass)

The rule "when the retry budget ends while unresolved attempts exist, the error is
`AmbiguousCommitError`" was too narrow. Any error after an ambiguous attempt now leaves the
call as `AmbiguousCommitError` with the real error as its cause. See ADR 0070.
