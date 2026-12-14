# Architecture

Tidewater is one Python package (`src/tidewater`), a benchmark package (`bench`), a set of
injected-bug patches (`harness/mutants`) and a static web app (`web`). There is no server.
Every command reads a catalog and an object store, does its work, writes files and exits.

## Packages and dependency direction

Higher rows may import lower rows, never the reverse. `make check-fast` enforces this with
import-linter contracts in `pyproject.toml`.

| Package | Role |
|---|---|
| `cli` | Argument parsing and wiring only. Builds the real clock, stores and catalog and hands them down. |
| `harness` | Model of expected table contents, workloads, schedules, fault injection, invariants, reader panel, minimizer, reproduction scripts, mutant runner, soak. |
| `adapters` | `MaintenanceEngine`, `Writer` and `Reader` implementations for third-party tools, each run as a subprocess in a sandbox. |
| `stack` | Starts and stops the local services of the engine tier: PostgreSQL, Lakekeeper, versitygw, the counting S3 proxy and the catalog proxy. |
| `engine` | The reference maintenance engine: planner, compaction, snapshot expiry, orphan cleanup, dangling delete removal, deletion proof, audit log. |
| `iceberg` | Metadata reading, delete index, reachability, path safety, rewrite validation, snapshot building and the committer. |
| `meter` | Request classification, price tables, cost prediction, predicted against measured. |
| `store` | `LocalStore`, `S3Store`, decorators (counting, faults, virtual clock), the FileIO bridge for PyIceberg, and the one module that reads the system clock. |
| `core` | Types, protocols, errors, plans, outcomes, units and the clock and id source of a deterministic run. No I/O. |

`report` stands beside the stack: it depends on `core` only, reads files under `evidence/`,
validates them against `report/schema.json` and builds the bundle the web app loads.

`meter` may not import `iceberg` or anything above it. Nothing below `stack` may import
`harness`, `adapters` or `stack`.

## Contracts in `core`

- `protocols.py`: `Clock`, `IdSource`, `ObjectStore`, `Meter`, `Catalog`, `TableState`,
  `MaintenanceEngine` (with `MaintenanceRequest` and `MaintenanceRun`), `Writer`, `Reader`.
- `types.py`: `FileRef`, `ManifestRef`, `TableView`, `SnapshotChange`, `RewriteValidation`,
  `CommitResult`.
- `plan.py`: `Plan` and `Action`, serialized as canonical JSON with a SHA-256 over the content.
- `outcome.py`: `Outcome`, `GroupOutcome`, the outcome kinds and their exit codes.
- `errors.py`: one hierarchy under `TidewaterError`. The command line maps each class to an
  exit code; anything else is a defect.
- `invariants.py`: the identifiers and titles of invariants I1 to I9.

Dependencies are constructed at the edge (`cli/wiring.py`, harness setup, benchmark setup) and
passed in. Library code does not read the wall clock, generate identifiers or pick random
numbers on its own; it takes a `Clock` and an `IdSource`. That is what lets the harness replay
a run from a seed.

## PyIceberg boundary

PyIceberg is pinned to one exact version. Public model types (metadata, snapshots, schemas,
partition specs) are used directly. Every private or unstable API is wrapped in
`iceberg/compat.py`, each with a probe. `tidewater doctor` prints the probe results, and a
failed probe disables the feature that depends on it. See ADRs 0001, 0002 and 0013.

## One maintenance run

A run moves through phases a caller can step one at a time (the harness interleaves other
writers between them):

1. **Plan.** Load the table state, select candidates, estimate the cost, produce a `Plan`.
   `tidewater plan` stops here and writes the plan file; `tidewater explain` prints it.
2. **Execute.** For compaction: read the group's data files, apply position deletes, deletion
   vectors and equality deletes, and stream the surviving rows into replacement files near the
   target size.
3. **Commit.** `iceberg/committer.py` builds manifests and a snapshot on top of the current
   branch head, validates that nothing committed since the starting snapshot conflicts with
   the rewrite, and swaps the metadata pointer with requirements on the table UUID and the
   branch head. A definite conflict is retried from a fresh load. A commit whose outcome is
   unknown is resolved by looking for the attempt identifier in the table; if it cannot be
   resolved the run ends as ambiguous and deletes nothing.
4. **Cleanup.** Every delete of a stored object goes through `engine/deleter.py`: deletion
   proof against freshly loaded metadata, permission (`--allow-delete`), an audit line
   written and synced, then the delete.

The decisions behind each step are in the ADRs: 0020 (replacement files carry the starting
sequence number), 0021 (candidate selection), 0022 (cleanup after failures), 0023 (expiry
retention), 0024 (dangling delete validation), 0012 and 0014 (committer scope and outcomes).

## Two tiers of the harness

- **Model tier.** In-process: local file store with a virtual clock, SQLite catalog, fault
  decorators on the store and the catalog. Fast enough for searches, mutants and soak.
- **Engine tier.** Real services on localhost: PostgreSQL, Lakekeeper (REST catalog),
  versitygw (S3) behind a proxy that counts requests per client and can hold or fail them, and
  a catalog proxy that injects commit faults. Third-party engines run here.

The harness keeps its own model of what rows the table must contain and reads Iceberg metadata
with its own code rather than the engine's (ADR 0031), so that an error in `iceberg/` does not
hide itself. `docs/HARNESS.md` describes invariants, faults, mutants and what the harness does
not cover.

## Evidence flow

```
bench, harness, mutants, soak  ->  evidence/*.json and evidence/raw/*.jsonl.gz
evidence/*.json                ->  tidewater report  ->  evidence/bundle.json
evidence/*.json                ->  generated regions in README.md and docs/*.md
evidence/                      ->  web app (fetched as static files, validated on load)
```

Every number in the README, the docs and the UI comes from a file under `evidence/`. Tables in
Markdown sit between `<!-- generated:NAME -->` markers and are rewritten by the report
command, never by hand.

## Web app

React, TypeScript and Vite, built to static files. One store holds the loaded documents and
view state; views read through selectors. The hero drawing is a plain renderer class on a
canvas. Report documents are validated with validators compiled at build time from
`src/tidewater/report/schema.json`, so the page runs under a content security policy with no
inline script, no inline style and no `eval`. A report dropped onto the page is read and
validated in the browser and never uploaded. See ADRs 0060 to 0062.

## What is deliberately absent

- No daemon, scheduler or service: maintenance is a command another system invokes.
- No writes of format v3 manifests: PyIceberg cannot write them at the pinned version, so v3
  compaction and dangling delete removal are refused (ADR 0005).
- No mutation flags in production code: injected bugs are patches applied to a temporary copy.
