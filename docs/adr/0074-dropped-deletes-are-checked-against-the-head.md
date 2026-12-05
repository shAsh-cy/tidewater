# 0074: A delete dropped because of an earlier group is checked against the head

Status: accepted

## Context

A rewrite group drops a delete file when no live data file outside the group needs it.
"Live" was the starting view minus the files that earlier groups of the same run had already
rewritten. Nothing at commit time checked that those earlier commits were still in the
branch. The spec review (H3) rolled `main` back to the starting snapshot between two groups:
the starting snapshot is then the head, the validation window is empty, and the second group
committed the removal of a global equality delete that the restored files of the first
group needed again. A deleted row came back and the run ended as `committed`.

## Decision

- `RewriteValidation` gains `assumed_gone_paths`: the data files that were live at the
  starting snapshot and that the change takes to be removed since. Compaction fills it with
  the already-rewritten files that one of the dropped delete files applied to
  (`engine.compaction.assumed_gone`).
- `iceberg.validation.check_assumed_gone` runs with the rest of the rewrite validation, on
  every attempt, against the freshly loaded head. A file is gone exactly when a snapshot
  between the starting snapshot and the head removed it and no later one added it again.
  Otherwise the attempt ends with `ValidationConflictError` naming the files, and the group
  is reported as `validation`.

## Rejected alternatives

- Compute the removable deletes again from a full view of the head on every attempt. It is
  the more general rule, and it reads every manifest of the head for every attempt of every
  group. The check above uses only the snapshot deltas that validation already reads, so it
  adds no request, and the predicted request counts stay exact.
- Read the head's data manifests to look for the assumed-gone paths. Absence cannot be
  shown without reading all of them.
- Never count earlier groups, and leave such deletes to dangling-delete removal. A run over
  all partitions would then always leave global equality deletes behind, and the "second run
  has nothing to do" property of compaction would be lost.

## Consequences

- One contract change in `core`: the new field, with a default that keeps every existing
  caller unchanged.
- After such a conflict the group's replacement files are deleted like those of any
  definite failure, and the delete file stays in the table.
- Tests: `tests/engine/test_compaction.py` (the review's rollback case),
  `tests/iceberg/test_validation.py`.
