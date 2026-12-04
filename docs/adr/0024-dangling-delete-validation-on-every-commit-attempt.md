# 0024: Dangling delete removal is validated on every commit attempt

Status: accepted

## Context

A delete file is dangling when it applies to no live data file. Removing it from the
metadata is safe only while that stays true. Two concurrent commits can break it between
the plan and the commit:

- another writer removes the same delete file;
- a writer adds a data file the delete applies to again. An ordinary append gets a new
  sequence number and is out of reach of an old equality delete, but a rewrite that started
  earlier commits its files with an older, explicit sequence number (ADR 0020).

The committer's `RewriteValidation` covers the first case. It has no check for the second,
and the committer retries a conflict by loading the table again inside `commit`, where the
engine has no hook.

Deciding that a position delete file without `referenced_data_file` is dangling needs the
paths inside it, so it cannot be done from manifest metadata alone.

## Decision

- The planner and the run use an exact delete index (`engine.dangling.exact_index`) whose
  resolver reads the target paths of unscoped position delete files. The metadata-only index
  never under-reports applicability, so it would only miss dangling files, never invent
  them; the exact one finds all of them. Rule: `engine.dangling.dangling_files`.
- The run has a validate phase that recomputes the dangling set at the current head and
  fails with a validation conflict when a planned file applies again
  (`engine.dangling.check_not_revived`) or is gone.
- For the commit, the engine gives the committer a `CheckedCatalog`: a `Catalog` wrapper
  that runs the same check on every state it loads. Each commit attempt, including retries
  after a conflict, is therefore validated against the metadata it will be based on.
- The commit is a `replace` snapshot that removes the delete files, with
  `RewriteValidation(check_new_deletes=False)`.
- With `apply`, only delete files that the plan names and that are dangling now are removed.

## Rejected alternatives

- Validate once before the commit. A revival between the validate phase and a retried
  commit attempt would go unseen and deleted rows would come back.
- Add the check to the committer. That is the better place, and it is listed as a request
  to the owner of the Iceberg layer; this workstream may not edit that package.
- Use only the metadata index. It leaves every dangling unscoped position delete file in
  place, which is the common case for files written by older engines.

## Consequences

- Planning dangling removal costs one GET per unscoped position delete file. Tables whose
  delete files all carry `referenced_data_file` pay nothing extra.
- Each commit attempt costs one extra view load for the check.
- If the committer grows a validation hook, `CheckedCatalog` can be removed without changing
  behavior.
