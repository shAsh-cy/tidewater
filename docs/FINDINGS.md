# Findings

Results of the engine tier, per engine and version. The table is generated from
`evidence/matrix.json`; each cell has a playback under `evidence/playbacks/` that the web app
shows step by step, except a cell whose report is pending.

## Rules used here

- A result is a **finding** only when its reproduction violated the same invariant in three
  runs out of three, each from a clean catalog and a clean bucket.
- A violation that did not repeat, or that depends on an answer a client may read as a plain
  failure, is **observed**, not a finding.
- An operation the engine documents that it does not support is **unsupported (documented)**.
  It is not a defect.
- **not_exercised** means the run ended with no violation but the thing the scenario exists to
  test did not happen in that run. Nothing is claimed for such a cell.
- A finding in a third-party engine is reported to its maintainers before any detail is
  published. Until then the evidence, the web app and this file give the engine, the scenario
  and the status only (ADR 0125).
- A pass means the invariants held in these runs, at this version, with default settings, on
  small tables against a local REST catalog and a local S3 gateway. It says nothing more.

## Matrix

<!-- generated:matrix -->
| Scenario | tidewater | zamboni | pyiceberg | iceberg-go |
|---|---|---|---|---|
| Fragment and heal | pass (engine) | pass (engine) | pass (engine) | pass (engine) |
| Merge pressure | pass (engine) | not_exercised (engine) | pass (engine) | pass (engine) |
| Race the merge | pass (engine) | pass (engine) | pass (engine) | not_exercised (engine) |
| Crash mid rewrite | pass (engine) | pass (engine) | pass (engine) | pass (engine) |
| Ambiguous commit | pass (engine) | finding, report pending (engine) | pass (engine) | pass (engine) |
| Two maintainers | pass (engine) | pass (engine) | pass (engine) | pass (engine) |
| Branch and tag | pass (engine) | pass (engine) | pass (engine) | pass (engine) |
<!-- /generated:matrix -->

Scenarios and what each one needs to see before it counts as exercised are described in
`docs/HARNESS.md`. In this tier the crash of `crash-mid-rewrite` is replaced by a refused
commit, because a third-party process cannot be stopped between two of its steps (ADR 0036).

## Engines

### tidewater 0.1.0 (the reference engine of this repository)

All operations offered. Any cell of this column that is not a pass is a defect or a gap of
this project, and `docs/STATUS.md` lists it.

### zamboni 0.8.1

Run through its command line with default settings (ADR 0042).

- Equality deletes: Zamboni refuses a table that holds equality deletes with an explicit
  message. Runs that meet them end as unsupported (documented).
- `merge-pressure`: not_exercised. The scenario needs a dangling delete removal that commits.
  In this run Zamboni reported dangling delete files and kept them, so the subject did not
  occur. Why it kept them was not investigated; keeping a file violates no invariant.
- `ambiguous-commit`: **finding, report pending.** Details are withheld until the maintainers
  have the report. The cell in `evidence/` holds none, and there is no playback of it.

### pyiceberg 0.12.0 (Tidewater's overwrite recipe, not a PyIceberg feature)

PyIceberg at this version has snapshot expiry of metadata only and no compaction, orphan
cleanup or dangling delete removal. This column runs a recipe written for this project on
PyIceberg's public API: read the table and overwrite it (ADR 0043). It shows what a user who
writes that recipe gets. It does not judge PyIceberg.

- Orphan cleanup and dangling delete removal: not offered by the recipe; those steps end as
  unsupported.
- Observation: the recipe's overwrite commits two snapshots in one catalog commit. The first
  never heads a ref and is not compared with the model. The engine note in the matrix gives
  the count.
- `two-maintainers`: pass. Until 2026-12-22 it was not_exercised, because two runs with work never
  overlapped. Each maintainer now has its own proxy listeners and the harness holds one until the
  other has work (ADR 0129).

### iceberg-go v0.8.0

Run through its command line (ADR 0045).

- `race-the-merge`: not_exercised. No compaction that had work ended after a writer committed
  during it.

### Spark

Spark 4.0.5 with Iceberg 1.12.0 is an optional reader (ADR 0133). It is not an engine of the matrix
and has not read the engine tier. In the model tier it agrees with the other readers on every state
of the seven scenarios. It found one fault, in Tidewater: the declared type of `equality_ids` in our
manifests (`docs/STATUS.md`, "Tables an earlier build wrote").

## Open pull requests of PyIceberg

Harness results for open maintenance pull requests are in `docs/UPSTREAM.md`. One has a
finding with status pending report.

## Status values

- pending report: not yet reported to the maintainers. The draft is with the owner.
- reported: reported, with the link to the report.
- fixed: fixed upstream, with the version.
