# 0022: Cleanup rules after failures, and one path for every delete

Status: accepted

## Context

A maintenance run writes files before it commits, and it can fail at any step: a store
error while writing, a lost validation, a definite commit conflict past the retry budget, a
commit whose result is unknown, or a killed process. The plan's safety rule is that a file
is deleted only after a proof with four conditions: the path is in the plan or candidate
list; it is unreachable in metadata read now; an orphan is older than the grace window; and
the path is inside the table location. The engine must never delete a file a reader can
still need, and `allow_delete` is off by default.

## Decision

One path for deletes. Every object the engine deletes goes through `engine.deleter.Deleter`,
which runs `engine.proof.prove` and writes the audit lines before the store delete. No other
engine module calls `store.delete`.

The proof:

- Reachability is computed from metadata loaded for the proof, not from the state the run
  started with. A reach set computed earlier in the run is reused only when the table's
  metadata location is still the same one.
- Each path is checked with a HEAD request. A path that does not exist is reported as
  missing, not as deleted and not as rejected.
- If the proof rejects any path of a request, nothing of that request is deleted and the
  operation ends with a `safety_abort` outcome that lists the rejected paths and reasons.

Rules by failure:

- Definite failure of a compaction group before or at commit (store error, validation
  conflict, commit conflict past the retry budget): the group's own replacement files are
  deleted in a cleanup phase. They were written by this run and never committed, so this
  does not need `allow_delete`; it still goes through the proof and the audit log. The grace
  window does not apply to them (it exists to protect files of other writers in flight).
  Rule: `engine.deleter.delete_permitted`.
- Ambiguous commit (`AmbiguousCommitError`): nothing is deleted. The files may be live. The
  group ends `failed` with the reason "commit outcome unknown". Rule:
  `engine.outcomes.may_delete_written_files`.
- Killed process: nothing can run. The files stay as orphans; orphan cleanup reclaims them
  after the grace window. A test simulates the crash and shows this.
- A failed cleanup (the delete itself fails) does not change the group's outcome kind; the
  reason says the replacement files remain, and the run goes on with the next group.
- A group that fails loses only its own work. Groups already committed stay committed.
- Expiry deletes files only after its metadata commit succeeded, and only files that the
  proof shows unreachable from the new metadata. With `allow_delete` off the snapshots are
  expired and the outcome names how many files would be deleted.
- Orphan cleanup with `allow_delete` off ends `refused` and lists the paths it would delete.

Outcome kinds come from one table, `engine.outcomes.failure_kind`; no failure maps to
`committed` or `nothing_to_do`.

## Rejected alternatives

- Leave failed groups' files for orphan cleanup in every case. Safe, but each lost
  validation would leak a target-size file for at least the grace window.
- Delete after an ambiguous commit when a reload does not show the snapshot. The committer
  already resolves what it can; when it still reports ambiguity the catalog cannot be
  trusted to have refused the commit.
- Require `allow_delete` for a run's own uncommitted files. It would make the default mode
  leak on every conflict, and the files were never visible to any reader.
- Delete the paths that pass and skip the rejected ones. A rejection means the candidate
  list and the metadata disagree; continuing on a list that is known to be wrong is the
  failure mode the proof exists for.

## Consequences

- The cleanup of a failed group costs one metadata load, the manifest reads of a
  reachability pass and one HEAD per file.
- Injected faults in single predicates (grace comparison, reachability diff, permission
  rule) are caught by the unit test of that predicate; several of them are also masked at
  run level by the proof, which is the intent of having it.
- Files that fall out of the metadata log during an expiry commit are not deleted by expiry;
  orphan cleanup removes them later.

## Update (review fix pass)

"Definite failure of a compaction group" excludes every failure that follows an ambiguous
attempt in the same commit call. The committer reports those as `AmbiguousCommitError`
(ADR 0070), so the rule in `engine.outcomes.may_delete_written_files` did not change.
