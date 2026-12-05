# 0076: What the audit chain is for, and the head printed at the end of a run

Status: accepted

## Context

Every destructive action is appended to a per-table log in which each line holds the
SHA-256 of the line before. The threat model listed this as the mitigation for "audit log
edited after the fact". The security review (M5) showed by experiment that the following
all verify without a problem: a record dropped or edited with the hashes after it computed
again, the newest lines removed, the oldest lines removed and the rest renamed to a later
segment, the log deleted, and one table's log copied under another table's name. It also
found a false alarm: a table named `db.t.000001` writes a file that is read as segment 1 of
`db.t`.

The cause is not a bug in the chain. A chain without a key, stored in one place, can be
recomputed by anybody who can write that place.

## Decision

The chain stays unkeyed, and the documentation says what it is: a check against accidental
damage and against edits made without recomputing the chain. Four changes make it say more:

- Every line carries `seq`, its position in the table's chain from 1. `verify` requires it
  to grow by one, so a removed line shows even when `prev` was fixed by hand, and the head
  of the chain is a pair: how many lines there have been, and the hash of the last one.
- `verify` compares the `table` field of every line with the log it is in.
- `file_stem` treats an identifier that ends like a segment number as unsafe and gives it
  the cleaned-plus-hash name.
- `tidewater apply` prints the head (`audit head <table>: line N, sha256 H`) at the end of
  a run, and `tidewater doctor --verify-audit` prints the same line for every log. A log
  that was rewritten, shortened or removed differs from the head printed when the run
  ended. Keeping that line (a job log, a ticket) is the operator's part.

`docs/THREAT_MODEL.md` lists what is and is not detected, case by case.

## Rejected alternatives

- An HMAC over each line. The key would sit next to the log, readable by the same account
  that can edit it.
- Writing the head into the snapshot summary of the commit. Orphan cleanup makes no commit,
  and a metadata-only expiry has no snapshot to put it in. A table property would work and
  would make every cleanup a table commit; that is a larger change than this pass.
- Dropping the chain. It does catch a truncated write, a half-synced file and a careless
  edit, which are the common cases.

## Consequences

- New lines have one more field. Logs written before still verify: lines without `seq` are
  accepted until the first line that has one, and the counter of a log that continues an
  old one starts at 1 after them.
- The head is only as good as the place it is kept. Tidewater prints it and does not store
  it anywhere else.
- A log whose oldest segments were archived away still starts "on trust" at a later
  segment. That is by design and is in the list of what is not detected.
- Tests: `tests/engine/test_units.py` (section "audit"), `tests/cli/test_commands.py`.
