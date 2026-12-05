# 0070: Once an attempt is ambiguous, the commit call can only succeed or stay ambiguous

Status: accepted

## Context

Two independent reviews (security H1, spec H2 in `docs/reviews/`) reproduced the same loss
of data. `Committer.commit` kept ambiguous attempts in an unresolved set and turned an
exhausted retry budget into `AmbiguousCommitError`. Any other error raised by the next
attempt left the call with its own type: a store error while writing the next manifests, a
refusal, a path safety error, a validation conflict. Compaction reads a non-ambiguous error
as a definite failure and deletes the group's replacement data files, and the deletion proof
agrees because the first request has not been applied yet. When the catalog then applies the
first request (the client timed out, the server finished), the branch head references files
that no longer exist. The first request's requirements still hold because the head did not
move. One network interruption is enough to cause both the timeout and the failed write.

ADR 0014 says callers must treat `AmbiguousCommitError` as "do not delete anything this job
wrote". The defect was that the committer did not raise it in every case where it applies.

## Decision

Inside one call of `Committer.commit` or `Committer.commit_metadata`, once an attempt ended
with an unknown outcome and has not been found in the table, every exception that leaves the
call is an `AmbiguousCommitError`. The real error is kept as `__cause__` and its type and
text are part of the message. `BaseException`s that are not `Exception`s (a simulated crash,
a keyboard interrupt) pass through untouched: nothing runs after them anyway.

The rule lives in the committer, in one `try` around the retry loop, and not in the callers.
`engine.outcomes.may_delete_written_files` stays as it is: not ambiguous means definite.

Manifests of a later attempt that was definitely rejected, or that failed before it was
sent, are still deleted. They belong to that attempt only and were never part of a request.

## Rejected alternatives

- A flag on the raised error ("an ambiguous attempt is outstanding") that
  `may_delete_written_files` consults. Every present and future caller would have to know
  the flag; the error type is the contract callers already follow.
- Wrap only errors from `_load`, `_landed` and `_prepare`. It leaves the next new code path
  in the loop uncovered. One handler around the whole loop cannot be bypassed.
- Stop retrying after the first ambiguous attempt. Safe, but it gives up the cases where a
  reload proves the attempt landed or a retry commits cleanly.

## Consequences

- After an ambiguous attempt a validation conflict or a refusal is reported with outcome
  kind `failed` and the reason "commit outcome unknown", not as `validation` or `refused`.
  The reason text names the real error. The exit code is 6.
- More replacement files are left as orphans: every group whose commit call saw an ambiguous
  attempt and did not succeed. Orphan cleanup removes them after the grace window.
- Tests: `tests/iceberg/test_committer.py` (store error, safety refusal, format refusal and
  a builder error after an ambiguous attempt; errors without one keep their type) and
  `tests/engine/test_compaction.py` (the request held back by the catalog is delivered after
  the run, and every file the new head references exists and reads).
