// The mistakes and the checks in plain words. A mistake without an entry is shown as the report
// states it, so a new one needs no change here to appear.
import type { InvariantId, Mutant } from "../generated/report";

const MISTAKES: Readonly<Record<string, string>> = {
  "skip-position-delete-validation":
    "Compaction does not look whether rows were deleted from the files it merges while it was running.",
  "new-sequence-number-for-replacements":
    "A merged file is marked as newer than the rows in it, so deletes that should hide them no longer do.",
  "orphans-ignore-grace":
    "The cleanup of stray files does not wait, and also deletes new files that a writer has yet to commit.",
  "reachable-from-main-only":
    "Cleanup looks only at the main branch and forgets the files that a tag or another branch uses.",
  "expiry-deletes-shared-files":
    "Removing an old version of the table also deletes files that a kept version still uses.",
  "reachable-set-before-listing":
    "Cleanup notes which files are in use before it lists the storage, so a file committed in between looks unused.",
  "equality-delete-applies-to-same-sequence":
    "A delete by value also hides rows that were written together with the delete.",
  "positions-off-by-one": "A delete that names a row by its number hides the row beside it.",
  "last-batch-dropped": "Compaction forgets to write the last rows of a merged file.",
  "wrong-partition-value": "Compaction files rows under the wrong partition.",
  "retry-without-validation":
    "After a conflict the commit is tried again without a new look at what has changed.",
  "delete-after-ambiguous-commit":
    "The reply to a commit gets lost. The engine takes the commit as failed and deletes its files, but it had worked.",
  "row-lineage-not-preserved": "Rows lose the identity that version 3 of the format gives them.",
  "summary-totals-ignore-removed-files":
    "The totals recorded with a commit count what was planned, not what was done.",
  "conflict-reported-as-success": "A commit that was refused is reported as a success.",
  "dangling-pass-removes-applicable-delete":
    "The cleanup of leftover delete files also removes one that still hides a row.",
  "ambiguity-forgotten-after-another-error":
    "The reply to a commit gets lost, and a later error makes the engine forget that the commit may have worked. It deletes the files.",
  "expiry-requires-only-the-table-uuid":
    "Old versions are removed without a check that the table is still as it was when the removal was planned.",
  "assumed-gone-files-not-validated":
    "A delete file is dropped because its data files were rewritten, without a check that they are really gone.",
  "proof-ignores-overlapping-tables":
    "The last check before a file is deleted does not see that another table keeps files in the same place.",
  "guard-accepts-trailing-slash": "The guard of file paths accepts a table location that ends with a slash.",
  "expiry-deletes-shared-files-without-proof":
    "Removing an old version also deletes files in use, and the last check before a delete is broken as well.",
  "reachable-set-before-listing-without-proof":
    "Cleanup notes the files in use too early, and the last check before a delete is broken as well.",
  "delete-after-ambiguous-commit-without-proof":
    "A commit that worked is taken as failed, and the last check before its files are deleted is broken as well.",
  "trailing-slash-alias-deleted":
    "The guard accepts a location that ends with a slash, and the store then opens the file that such a path leads to.",
  "local-store-follows-rewritten-paths":
    "The store opens the file that a rewritten path leads to. Nothing else is wrong.",
  "proof-ignores-reachability":
    "The last check before a file is deleted does not ask whether the file is in use. Nothing else is wrong.",
  "expiry-age-read-as-timestamp": "The age from which old versions are removed is read as a point in time.",
};

export const mistakeWords = ({ name, mistake }: Pick<Mutant, "name" | "mistake">): string =>
  MISTAKES[name] ?? (mistake.endsWith(".") ? mistake : `${mistake}.`);

/** What each check looks for. */
export const CHECKS: Readonly<Record<InvariantId, string>> = {
  I1: "The table holds the rows it should",
  I2: "Old versions of the table still read the same",
  I3: "No file that is in use is missing",
  I4: "No file of an unfinished write is deleted",
  I5: "No deleted row comes back",
  I6: "Rows keep their identity",
  I7: "The records about the files are right",
  I8: "The engine reports what really happened",
  I9: "Cleanup removes all that it should",
  "reader-disagreement": "All readers see the same rows",
};
