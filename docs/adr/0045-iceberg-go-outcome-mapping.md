# 0045: iceberg-go CLI as a third black-box engine

Status: accepted

## Context

ADR 0004 left open whether iceberg-go offers maintenance through a command line. Version
v0.8.0 was installed with `go install github.com/apache/iceberg-go/cmd/iceberg@v0.8.0`
(Go 1.27.4) and run against the local stack on 2026-12-04. The CLI has these maintenance
commands: `compact analyze`, `compact run`, `rewrite-manifests`, `expire-snapshots` and
`clean-orphan-files`. It has no command for dangling delete files and no partition filter.

Observed against a REST catalog (Lakekeeper) with `--output json`:

| Situation | Exit code | Output |
| --- | --- | --- |
| `compact run` on 6 data files and 2 position delete files (v2) | 0 | `Done. Rewrote 6 -> 1 files. Removed 2 delete files (2 position, 0 equality).` |
| `compact run`, nothing to do | 0 | `No files need compaction.` |
| `compact analyze` | 0 | `Compaction Plan: 6 files scanned, 6 to rewrite, 0 already optimal` |
| `compact run --rewrite-all` on a format version 3 table | 0 | `Done. Rewrote 3 -> 1 files.` |
| table missing | 1 | stderr `NoSuchTableException: Error getting tabular from catalog` |
| commit answered 409 | 1 | stderr `commit failed: CommitFailedException: ...` |
| commit answered 503 | 1 | stderr `commit failed: ServiceUnavailableException: ...` |
| `expire-snapshots --older-than 0s --retain-last 1 --yes` | 0 | JSON with `expired_snapshot_count: 8` |
| `clean-orphan-files --older-than 0s --yes` | 0 | JSON with `dry_run`, `orphan_file_count`, `total_size_bytes` |

Other facts: text output contains terminal colour codes, JSON output does not. Every error
exits with code 1 and one log line on stderr. Durations are Go durations (`0s`, `72h`,
`7d`). Without `--yes` or `--dry-run` the deleting commands ask for confirmation. Storage
credentials are taken from `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_REGION`;
the storage endpoint is the one the catalog advertises for the table. In the same session
the row counts read back through PyIceberg were unchanged after each successful command
(58 of 58 on the v2 table, 30 of 30 on the v3 table).

## Decision

`IcebergGoEngine` runs one CLI call per request with `--output json`, in a sandbox
directory with a scrubbed environment and a timeout.

- compact: `compact run` (`compact analyze` for a dry run). `committed` on the `Done.
  Rewrote` line, `nothing-to-do` on `No files need compaction.` or a plan without a run,
  `failed` on anything else.
- expire: `expire-snapshots` with `--older-than` (the age of the requested cutoff, in whole
  seconds, rounded up) and `--retain-last`; `--yes`, or `--dry-run` when the request
  forbids deletes. `committed` when the JSON count is above zero and `dry_run` is false.
- orphans: `clean-orphan-files` with `--older-than` from the grace period; same rule.
- dangling deletes and partition filters: `unsupported`, answered without running.
- exit 1 with `CommitFailedException`: `conflict`. Every other failure: `failed`,
  including a commit whose answer was lost, because the CLI cannot know whether it applied.

## Rejected alternatives

- Parsing the text output: it carries colour codes and table drawing.
- Calling the Go library from a small Go program: that would be an engine written by this
  project, not the tool a user runs.
- Mapping `rewrite-manifests` to an operation: the harness has no operation for it yet.

## Consequences

- Three independent black-box engines can be compared: Zamboni, the PyIceberg recipe and
  iceberg-go. Only iceberg-go compacted the format version 3 table in these runs. Whether
  its rewrite keeps row lineage was not checked here and must not be assumed.
- The mapping is tied to the wording of v0.8.0 and must be re-checked for other versions.
- The binary is found on PATH or at `~/.local/bin/iceberg`. The name `iceberg` is generic;
  `read_version` requires the `iceberg vX.Y.Z` version line before the engine is used.
- The engine-tier tests skip when the binary is not installed. Installing it needs a Go
  toolchain and network access, and took several minutes of build time on this machine.
