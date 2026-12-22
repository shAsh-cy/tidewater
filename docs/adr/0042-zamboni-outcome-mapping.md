# 0042: Mapping Zamboni runs to outcomes

Status: accepted

## Context

Zamboni 0.8.1 is run as a black box (ADR 0004). The harness needs each run reduced to one
`Outcome` without guessing. The mapping below was derived from running the CLI against the
local stack and reading its exit codes and output. Observed:

| Situation | Exit code | Output |
| --- | --- | --- |
| compaction done | 0 | `ns.t2: rewrote 9 file(s) (4629 bytes) into 1 (1498 bytes) across 1 compaction group(s)` |
| nothing to compact | 0 | `rewrote 0 file(s) ... across no groups` |
| run without `--yes` | 0 | `would rewrite ...` and `dry run -- re-run with --yes` |
| format version 3 table | 3 | `cannot compact ns.t3:` then `[blocker] format-version-3: ...` |
| table missing | 1 | traceback ending in `NoSuchTableError` |
| commit answered 409 | 1 | traceback ending in `pyiceberg.exceptions.CommitFailedException` |
| expire | 0 | `expired 9 snapshot(s), retained 1, deleted 18 file(s)` |
| orphans | 0 | `scanned 29 file(s), 20 referenced, 9 unreferenced` and `deleted 9 file(s) (4.5KiB)` |
| dangling deletes | 0 | `2 delete file(s), 2 dangling` and `removed 2 delete file(s) (1.7KiB)` |

Its documentation gives exit codes 2 (usage or configuration), 3 (blocked or unsupported)
and 4 (aborted). Age options are whole days. Credentials are read from
`ZAMBONI_S3_ACCESS_KEY_ID` and `ZAMBONI_S3_SECRET_ACCESS_KEY`.

## Decision

`ZamboniEngine` runs one CLI call per request in a sandbox directory with a scrubbed
environment and a timeout, and classifies the result:

- exit 0 with a recognized summary: `committed` when it changed something, `nothing-to-do`
  when the counts are zero or the run was a dry run. An unrecognized summary is `failed`;
  the adapter never assumes success.
- exit 3: `unsupported` when the output names one of the documented blockers
  (`format-version-1`, `format-version-3`, `equality-deletes`) or `UnsupportedOperation`,
  otherwise `refused`.
- exit 4: `safety-abort`.
- exit 1 with `CommitFailedException` in the traceback: `conflict`; with
  `ConcurrentModification` or `ValidationException`: `validation`; anything else `failed`.
- exit 2, a timeout, or any other code: `failed`.

The reason carries the engine's own words (the last lines of its output) with secrets
redacted. Options in milliseconds are rounded up to whole days. A partition filter is
answered `unsupported` without running, because the CLI has none. Compaction passes
`--skip-partitions-newer-than-windows 0` unless the request sets it, so fresh test tables
are not skipped. `--yes` is left out (a dry run) when the request asks for a dry run, or
when an expire or orphan request sets `allow_delete` to false.

## Rejected alternatives

- Importing Zamboni as a library: ties the harness to its internals and its dependency
  set, and stops it being measured as users run it.
- Treating every exit 0 as committed: a dry run and an empty plan also exit 0.

## Consequences

- The mapping is tied to the text of 0.8.1. The engine reports the version it read from
  `zamboni --version`; a different version must be re-checked against the table above.
- Rounding to days makes retention thresholds coarser than the request.

## Update: exit 3 defaults to refused

The code did the opposite of the exit 3 rule above: it answered `refused` only for a
message that starts with `cannot compact` and names no documented blocker, and
`unsupported` for everything else, so an unknown refusal was reported as a capability gap
(quality review M6). The code now follows the rule. `unsupported` needs one of the three
documented blockers or the wording of Zamboni's `UnsupportedOperation`, which in 0.8.1 is
`<engine> cannot <operation>: ...` at the start of the message. Any other exit 3 is
`refused`. Tests: `tests/adapters/test_engines.py`, the exit 3 rows of the classification
table.
