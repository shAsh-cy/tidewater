# Threat model

Written before implementation and revised after the Phase 3 security review
(`docs/reviews/security.md`). Every "Where checked" cell names a test file, a test, an
invariant or a command that exists in this repository.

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
  can name any path, and the table location itself is a field of that metadata.
- Whoever can edit a plan file between `plan` and `apply`.
- Third-party engines under test. They run code Tidewater does not control.
- A visitor to the static site who drops a report file onto the page.

## Trust boundaries

1. Tidewater process to object store (read, write, delete).
2. Tidewater process to catalog (load, commit).
3. Metadata content to Tidewater's path handling.
4. Plan file to `tidewater apply`.
5. Harness process to third-party engine subprocess.
6. Report file to the web page.

## Threats and mitigations

| # | Threat | Mitigation | Where checked |
|---|---|---|---|
| T1 | Tidewater's own bug deletes a live file | Dry run by default. Deletes need `--allow-delete`. Every candidate is re-derived from fresh metadata at execution time: in the plan, unreachable now, older than the grace window, inside the table location, and the object the store reports is the one that was proven (the deletion proof). One parser decides what a location means for the guard and for every store, so two spellings of one object cannot be told apart by one and merged by the other (ADR 0071). | Invariants I3 and I4 (`src/tidewater/harness/invariants.py`); `tests/engine/test_proof.py`; `tests/iceberg/test_guard_with_stores.py`; `tests/iceberg/test_paths.py`; `tests/store/test_local.py` |
| T2 | Files committed during an orphan scan are deleted | Storage is listed first; the reachable set is computed from metadata loaded after the listing ends. Grace window of 3 days by default. The 24 hour minimum is a constant (`engine.config.MIN_GRACE_MS`); no option, plan file or command line flag lowers it, and the switch that bypasses it can be set from code only. The limits a run deletes under come from the `apply` invocation, never from the plan file (ADR 0075). | `tests/engine/test_orphans.py` (`test_reachability_uses_metadata_loaded_after_the_listing`, `test_a_commit_between_the_listing_and_the_metadata_load_is_safe`, `test_a_grace_window_under_the_minimum_is_refused`); `tests/engine/test_apply.py` (section "safety limits belong to the apply invocation"); `tests/cli/test_commands.py` |
| T3 | A commit times out but landed, and cleanup deletes its files | After an ambiguous outcome no file of the attempt is deleted, whatever error ends the call later: a commit call that had one ambiguous attempt can only end as committed or as ambiguous (ADR 0070). The attempt is looked up by `tidewater.attempt-id`. | `tests/iceberg/test_committer.py` (the `test_ambiguous_*` tests and `test_a_store_error_after_an_ambiguous_attempt_is_ambiguous_and_the_late_commit_reads`); `tests/engine/test_compaction.py` (`test_a_store_error_after_an_ambiguous_commit_deletes_nothing`, `test_a_refusal_after_an_ambiguous_commit_deletes_nothing`); harness scenario `ambiguous-commit` (`src/tidewater/harness/scenarios.py`) |
| T4 | Rewrite commits over a concurrent delete and resurrects rows | Validation on every attempt against snapshots added since the starting snapshot; replacement files keep the starting sequence number. A delete file is dropped because "an earlier group rewrote its data files" only when the head no longer holds those files (ADR 0074). Expiry requires every ref it saw to be unchanged at the swap and skips file cleanup when the committed metadata is not the selection applied to the metadata it loaded (ADR 0073). | Invariant I5 (`src/tidewater/harness/invariants.py`); `tests/iceberg/test_validation.py`; `tests/engine/test_compaction.py`; `tests/engine/test_expiry.py` (section "races between the load and the swap") |
| T5 | Crafted metadata points at another table's files or outside the bucket | Every path is normalized and must fall under the table location before any delete and before any read of a manifest list, manifest, delete file or deletion vector. Spellings that a store or gateway could resolve to another object (trailing slash, control characters, encoded dots and slashes) are refused. The table location is not trusted either: while it overlaps the location of another table in the same catalog, the deletion proof rejects every path, for every operation (ADR 0072). | `tests/iceberg/test_paths.py`; `tests/engine/test_read_confinement.py`; `tests/engine/test_proof.py` (`test_no_path_survives_while_another_table_overlaps_the_location`); `tests/engine/test_expiry.py`; `tests/engine/test_orphans.py` (`test_abort_when_another_table_nests_inside_the_location`) |
| T6 | Mass deletion from a wrong listing or an empty reference set | Abort when the listing errors, when it lacks the current metadata file, when a reference category is unexpectedly empty, or when more than 20 percent of listed files would be deleted. The fraction is the applying run's, not the plan's. | `tests/engine/test_orphans.py` (the `test_abort_when_*` tests); `tests/engine/test_apply.py` (`test_a_plan_cannot_weaken_the_delete_fraction`) |
| T7 | Oversized or malformed Avro or Parquet exhausts memory | Manifests and manifest lists: a size limit on the file, and a pass over the Avro block headers before anything is decoded that bounds the record count and the decoded size of deflate blocks. Parquet delete files and deletion vectors: a size limit before the read. Malformed input is `UntrustedMetadataError`, a safety abort. | `tests/iceberg/test_avro_limits.py`; `tests/iceberg/test_metadata.py`; `tests/iceberg/test_scan.py`; `tests/iceberg/test_delete_index.py` |
| T8 | Credentials leak through logs, plans or reports | Plans carry configuration without credentials; `CatalogConfig` hides keys from `repr`; third-party engines get a scrubbed environment and their output is redacted. | `tests/cli/test_wired_commands.py` (`test_plan_files_contain_no_secrets`); `tests/adapters/test_config_duck_sandbox.py` (`test_secrets_stay_out_of_repr_and_redacted_form`, `test_environment_is_scrubbed`); `tests/adapters/test_engines.py` (`test_zamboni_runs_in_the_sandbox_with_a_scrubbed_environment`) |
| T9 | A third-party engine under test damages the host or other tables | Subprocess in its own environment, working directory inside the scenario sandbox, timeout, no cloud credentials, storage wiped per scenario. | `tests/adapters/test_config_duck_sandbox.py`; `tests/adapters/test_engines.py`; `tests/adapters/test_iceberg_go.py` |
| T10 | A tampered binary download | SHA-256 values and source URLs in `tools/checksums.txt`. `tidewater doctor` hashes every recorded archive it finds in a download directory and exits non-zero on a mismatch; an archive it cannot find is reported as "not checked", never as ok. The nightly workflow installs fixed engine versions. Python and npm dependencies of the project itself are locked with hashes (`uv.lock`, `web/package-lock.json`). | `tidewater doctor` (`src/tidewater/stack/checksums.py`); `tests/cli/test_commands.py` (`test_doctor_checks_recorded_downloads_it_can_find_and_says_so_for_the_rest`), `tests/stack/test_checksums.py`; `.github/workflows/nightly-conformance.yml` |
| T11 | A dropped report file injects script or markup into the page | Content Security Policy without inline script or third-party origins; schema validation with a 20 MB cap; strings rendered as text only; lint bans `innerHTML`. | `web/eslint.config.js`; `web/src/data/data.test.ts`; `web/e2e/smoke.spec.ts` |
| T12 | Audit log damaged or edited after the fact | Each line carries its position in the table's chain and the SHA-256 of the line before; `tidewater doctor --verify-audit` checks both and that every line belongs to the log it is in. `tidewater apply` prints the head of the chain (line count and hash) when it ends, and `doctor --verify-audit` prints it again for comparison. See "What the audit chain detects" below. | `tests/engine/test_units.py` (`test_what_the_chain_does_and_does_not_detect`, `test_a_log_copied_under_another_tables_name_is_found`, `test_a_table_named_like_a_segment_does_not_break_another_tables_chain`); `tests/cli/test_commands.py` |

The injected bugs that test the mitigations of T1 to T4 (`harness/mutants/`, measured
detection in `evidence/mutants.json` and `docs/HARNESS.md`):

| Threat | Injected bugs |
|---|---|
| T1 | B03, B04, B05 and B05+P01, B20, B21 and B21+S01, P01 |
| T2 | B03, B06 and B06+P01 |
| T3 | B12 and B12+P01, B17 |
| T4 | B01, B02, B11, B16, B18, B19 |

B21 and S01 alone are not detected by the harness; `docs/HARNESS.md` gives the reason for
each.

## What the audit chain detects

The chain has no key. Anybody who can write the audit directory can compute it again
(ADR 0076). It is a check against accidental damage and careless edits, and the printed
head is what turns a rewrite into something visible.

| Change to a log | `doctor --verify-audit` alone | Compared with the head printed by `apply` |
|---|---|---|
| A line edited, hashes not recomputed | detected | detected |
| A line removed in the middle, hashes not recomputed | detected (hash and counter) | detected |
| A line removed, `prev` fixed by hand, counter left | detected (counter) | detected |
| A line edited or removed and the whole chain computed again | not detected | detected (hash differs, and the count when a line went) |
| The newest lines cut off | not detected | detected (count and hash differ) |
| The whole log removed | not detected | detected (the head is the empty one) |
| One table's log copied under another table's name | detected | detected |
| The same, with the table field rewritten and the chain computed again | not detected | detected only when a head of the target table was kept |
| The oldest segments removed and the rest left as later segments | not detected | not detected (the head is unchanged); a later segment starts on trust by design, so that old segments can be archived |

Keeping the printed head somewhere the account that can edit the log cannot write (a job
log, a ticket) is the operator's part. Tidewater does not store it anywhere else.

## Credentials for live object stores

Live R2 runs are P2 and are never part of a gate. The intended setup is two tokens: a read-only
token for `inspect`, `plan` and harness readers, and a read-write token for `apply`. R2 tokens
cannot grant write without delete, so the token is not the control for deletes. The deletion
proof is.

## The local stack

The local stack (`tidewater stack`) is for generated test data on a single-user machine.
PostgreSQL runs with `--auth=trust` on 127.0.0.1 and the gateway uses fixed, published
keys. Any local user of the host can read and change what the stack holds. Do not put
real data in it and do not expose its ports.

## Residual risk

- The deletion proof depends on reachability being computed correctly. The harness and the
  injected bugs measure that; they do not prove it.
- The grace window assumes writers commit within it. A writer that holds uncommitted files
  longer than the window can lose them to orphan cleanup. This is true of every Iceberg
  orphan cleaner and is stated in the README.
- Object creation time comes from the store. A store with a skewed clock shifts the window.
- The overlap check sees the tables of the same catalog only. Two catalogs, or a table and
  some other system, that share a prefix are not detected. The check costs one listing of
  the catalog's tables per deletion proof.
- The location parser matches the local store and S3 key semantics. A gateway that
  rewrites keys in a way the parser does not model (for example folding repeated slashes)
  was not tested; the proof's comparison of the returned object path with the proven one
  catches a store that reports the rewritten key, not one that hides it.
- A table whose data files lie outside its location cannot be maintained: reads of such
  files are refused. That is a limit chosen for safety, not an attack.
- Avro blocks compressed with snappy, zstandard or bzip2 are bounded by the file size limit
  and the record count only, not by decoded size. Data files are not size-checked at all;
  they are read in row batches.
- Between an expiry's load and its swap, a tag created under a new name on a snapshot that
  is being expired is dropped by the catalog together with the snapshot. Tidewater notices
  afterwards and deletes no file, so the tag can be restored by hand; it does not prevent
  the drop.
- The audit chain is unkeyed; see the table above for what it does not detect.
- `tidewater doctor` can check an archive only where the archive is still on disk. A binary
  that was unpacked and whose archive was removed is "not checked". The nightly workflow
  pins engine versions, not hashes, and GitHub Actions by tag, not by commit. The micromamba
  URL in `tools/checksums.txt` is a moving "latest" URL.
- Error text from the catalog client can carry a catalog URI into an outcome reason and
  from there into a report. SQLAlchemy masks passwords; the command line applies no further
  redaction.
- A hostile third-party engine could still read files the user account can read. The sandbox
  is a working directory and an environment, not a kernel boundary: a child that starts its
  own session escapes the process-group kill, and captured output is not bounded.
- The Content Security Policy of the site is a `<meta>` tag, which cannot carry
  `frame-ancestors`. `web/public/_headers` makes Cloudflare send it, and the live site cannot be
  framed. Another host has to be told in its own way.
