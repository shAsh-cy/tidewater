# Threat model

First draft, written before implementation. Reviewed against the code in Phase 3
(`docs/reviews/security.md`).

## Assets

| Asset | Why it matters |
|---|---|
| The user's table data and metadata files | Deleting a live file loses data; some losses are silent until a query touches the file |
| Catalog pointer for each table | A wrong commit can resurrect deleted rows or drop committed ones |
| Object-store and catalog credentials | Grant write and delete on the whole bucket |
| Audit log | The record of what was deleted and why |
| Evidence files | Published numbers; a forged or stale file misleads readers |

## Actors

- The operator who runs Tidewater against their own tables.
- Concurrent writers and other maintenance engines on the same table. Not malicious, but they
  commit at any moment.
- Whoever can write table metadata. Metadata is treated as untrusted input: a crafted manifest
  can name any path.
- Third-party engines under test. They run code Tidewater does not control.
- A visitor to the static site who drops a report file onto the page.

## Trust boundaries

1. Tidewater process to object store (read, write, delete).
2. Tidewater process to catalog (load, commit).
3. Metadata content to Tidewater's path handling.
4. Harness process to third-party engine subprocess.
5. Report file to the web page.

## Threats and mitigations

| # | Threat | Mitigation | Where checked |
|---|---|---|---|
| T1 | Tidewater's own bug deletes a live file | Dry run by default. Deletes need `--allow-delete`. Every candidate is re-derived from fresh metadata at execution time: in the plan, unreachable now, older than the grace window, inside the table location (the deletion proof). | Invariants I3, I4; mutants B03, B04, B05, B06, B12 |
| T2 | Files committed during an orphan scan are deleted | Storage is listed first; the reachable set is computed from metadata loaded after the listing ends. Grace window of 3 days by default, 24 hours minimum. | Mutant B06 |
| T3 | A commit times out but landed, and cleanup deletes its files | After an ambiguous outcome no file of the attempt is deleted. The attempt is looked up by `tidewater.attempt-id`. | Mutant B12, scenario `ambiguous-commit` |
| T4 | Rewrite commits over a concurrent delete and resurrects rows | Validation on every attempt against snapshots added since the starting snapshot; replacement files keep the starting sequence number. | Invariant I5; mutants B01, B02, B11 |
| T5 | Crafted metadata points at another table's files or outside the bucket | Every path is normalized (scheme, authority, `..`) and must fall under the table location before any read or delete. Orphan cleanup aborts when the table location nests with another table's. | Path-safety unit tests |
| T6 | Mass deletion from a wrong listing or an empty reference set | Abort when the listing errors, when a reference category is unexpectedly empty, or when more than 20 percent of listed files would be deleted. | Orphan cleanup tests |
| T7 | Oversized or malformed Avro or Parquet exhausts memory | Size and count limits on manifests and manifest lists; errors are classified, not swallowed. | Metadata limit tests |
| T8 | Credentials leak through logs, plans or reports | Plans and reports carry no credentials; logging never prints configuration values; third-party engines get a scrubbed environment. | Tests on plan and report content; adapter environment test |
| T9 | A third-party engine under test damages the host or other tables | Subprocess in its own environment, working directory inside the scenario sandbox, timeout, no cloud credentials, storage wiped per scenario. | Adapter tests |
| T10 | A tampered binary download | SHA-256 values and source URLs in `tools/checksums.txt`; lockfiles with hashes for Python and npm. | `tidewater doctor` |
| T11 | A dropped report file injects script or markup into the page | Content Security Policy without inline script or third-party origins; schema validation with a 20 MB cap; strings rendered as text only; lint bans `innerHTML`. | Web tests, ESLint rule |
| T12 | Audit log edited after the fact | Each line carries the SHA-256 of the previous line; `tidewater doctor --verify-audit` checks the chain. | Audit tests |

## Credentials for live object stores

Live R2 runs are P2 and are never part of a gate. The intended setup is two tokens: a read-only
token for `inspect`, `plan` and harness readers, and a read-write token for `apply`. R2 tokens
cannot grant write without delete, so the token is not the control for deletes. The deletion
proof is.

## Residual risk

- The deletion proof depends on reachability being computed correctly. The harness and the
  injected bugs measure that; they do not prove it.
- The grace window assumes writers commit within it. A writer that holds uncommitted files
  longer than the window can lose them to orphan cleanup. This is true of every Iceberg
  orphan cleaner and is stated in the README.
- Object creation time comes from the store. A store with a skewed clock shifts the window.
- The audit chain detects edits and truncation in the middle, not removal of the newest lines.
- A hostile third-party engine could still read files the user account can read. The sandbox
  is a working directory and an environment, not a kernel boundary.
