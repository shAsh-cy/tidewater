# Tidewater

Tidewater runs the programs that maintain Apache Iceberg tables against live writers and faults, and
checks after every step that no row was lost, changed or brought back.

**Live site: <https://tidewater.ashyato4.workers.dev/>**. It shows recorded results.

[![The landing page of Tidewater: the question "Does table maintenance lose your data?" above a sea with small orange files](docs/screenshots/landing-hero-fragmented-1366x768-light.png)](https://tidewater.ashyato4.workers.dev/)

Every engine in every scenario. Choose a square [on the site](https://tidewater.ashyato4.workers.dev/explore/matrix/) to
replay its run. The run behind the finding is withheld until its report is public.

[![A table of engines and scenarios with the result of each run](docs/screenshots/matrix-ready-1366x768-light.png)](https://tidewater.ashyato4.workers.dev/explore/matrix/)

Run a scenario on your own machine and see it in the same pages. "Quickstart" below lists what this
needs.

```
make setup
(cd web && npm run build)
uv run tidewater live --scenario fragment-and-heal
```

## What it is

Tidewater is a conformance and cost harness for Apache Iceberg table maintenance, with a small
reference maintenance engine. The harness drives writers and a maintenance engine against the
same table, keeps its own model of what the table must contain, and checks nine invariants
after every step. The reference engine does compaction, snapshot expiry, orphan file cleanup
and dangling delete removal for format v2 tables on top of PyIceberg. Other engines are run
unmodified as subprocesses against a local REST catalog and a local S3 endpoint. Everything is
a command that reads a catalog and an object store, writes files and exits. There is no
server.

New to Iceberg? Start with the [beginner guide](docs/BEGINNERS.md).

Every table and number below is generated from a file under `evidence/` by `make report`.
`docs/STATUS.md` lists the gates, the targets that were missed and the parts that were never
run.

## What is claimed, and the evidence

1. **Maintenance safety is checked by a harness with a model, not by example tests.**
   Invariants I1 to I9 (`docs/HARNESS.md`) are judged after every step of curated scenarios,
   seeded schedules with injected faults, and a soak.
2. **The harness is measured against injected bugs.** Each patch in `harness/mutants/` puts
   one maintenance mistake into a copy of the engine. The table in `docs/HARNESS.md` gives,
   for each one, in how many of the searches it was detected by the invariant it should
   violate. Every mistake that is not detected has a written reason in the same table.
3. **Cost is measured.** A meter counts object-store requests by price class and bytes. The
   planner's prediction is published beside the measurement, with the computed minimum and
   the number of full reads after which a compaction has paid for itself
   (`docs/COST_MODEL.md`, `docs/BENCHMARKS.md`).

<!-- generated:summary -->
| Metric | Value | Unit | Source |
|---|---|---|---|
| Seeds explored | 663 | seeds | `evidence/soak.json` |
| Scenarios run | 7 | scenarios | `evidence/matrix.json` |
| Engines tested | 4 | engines | `evidence/matrix.json` |
| Injected mistakes caught | 25 of 27 | mutants | `evidence/mutants.json` |
| Rewrite time over the measured floor | 2.31 | x floor | `evidence/benchmarks.json` |
<!-- /generated:summary -->

"Injected mistakes caught" counts a mistake when at least one search detected it. The rate
for each mistake is in `docs/HARNESS.md`; several are detected in a minority of searches.

## Conformance matrix

Cells are `pass`, `finding` (an invariant was violated in three runs out of three from a clean
state), `observed`, `not_exercised` (the run finished but the thing the scenario tests never
happened), `unsupported` (the engine documents that it does not support the operation) or
`not_run`. Only `pass` is a pass. The details of a finding whose report is pending are withheld.
`docs/FINDINGS.md` describes each engine, its version and every cell that is not a pass.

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

The `pyiceberg` column is not a PyIceberg maintenance feature. PyIceberg at the pinned version
has no compaction; the column runs an overwrite recipe written for this project on PyIceberg's
public API (ADR 0043).

## Quickstart

Requirements: Linux, `uv`, Node 26 and npm. The engine tier also needs user-local installs of
PostgreSQL, Lakekeeper, versitygw and the third-party engines; `docs/ENVIRONMENT.md` lists the
versions and how each was installed, and `uv run tidewater doctor` reports what it finds.

```
make setup     # Python and web dependencies, git hook
make demo      # one scenario against the reference engine, then the web app on its evidence
uv run tidewater live --scenario fragment-and-heal   # a real run on this machine, shown in the built web app
make check     # lint, types, tests, harness smoke, quick mutants, engine smoke, browser tests
```

`make full` adds the slow and engine-tier tests, the full mutant suite, the matrix, a soak,
the benchmarks, the report and the screenshots.

Using the reference engine on a table:

```
uv run tidewater inspect --help
uv run tidewater plan --help      # writes a plan file; changes nothing
uv run tidewater explain --help   # prints what a plan would do and what it would cost
uv run tidewater apply --help     # deletes nothing without --allow-delete
```

## Limitations

- Format v3 tables are read and checked, not rewritten: v3 compaction and dangling delete
  removal are refused (ADR 0005). Format v1 was not tested.
- The reference engine is written for the harness to have a subject. It has run only on
  small tables, on a local file store and a local S3 gateway. It has not run against a cloud
  object store.
- The harness covers what `docs/HARNESS.md` lists and no more. Independent review found six
  defects in the reference engine that could lose data and that the harness had not found
  (`docs/RETRO.md`). They are fixed and the harness was extended; the section "What the
  harness does not cover" of `docs/HARNESS.md` is the current list of what it still cannot express.
- Third-party engines were tested at one version each, with their default settings, on small
  tables. Spark was not tested as an engine; it serves as an optional third reader (ADR 0133). A
  cell says what happened in this setup and nothing about other versions or settings.
- Benchmarks come from one machine under WSL2. `docs/BENCHMARKS.md` records the load average
  at the time of each run. Other work was running on the machine during the published
  runs. Rewrite time and rewrite memory miss their targets (`docs/STATUS.md`).
- The model tier is deterministic: the same seed gives the same published documents and the
  same stored objects on any date and in any directory, apart from a 16-byte Avro sync
  marker that PyIceberg draws at random (ADR 0090). The engine tier runs on the real clock
  and on real services, and is not deterministic. Its results are repeated three times
  before a violation is called a finding.
- In the engine tier, a run is parked by leaving one of its requests unanswered. An engine
  whose client gives such a request up ends before its release when the machine is slow.
  The run is then reported as not run (ADR 0129).
- The harness's world is one large class (ADR 0095), and concurrent object-store requests
  were left out to keep the model tier's request order fixed (ADR 0104).
- The CI workflows under `.github/workflows/` were written and have never run on GitHub.

## Documents

- `docs/STATUS.md`: gate results, missed targets, what is not under the harness, what was not run
- `docs/ARCHITECTURE.md`, `docs/SPEC_NOTES.md`, `docs/adr/`
- `docs/HARNESS.md`: tiers, invariants, faults, the injected bugs table, what is not covered
- `docs/FINDINGS.md`: results per engine and version
- `docs/BENCHMARKS.md`, `docs/COST_MODEL.md`
- `docs/THREAT_MODEL.md`, `docs/reviews/`
- `docs/ENVIRONMENT.md`, `docs/PUBLISHING.md`, `docs/UPSTREAM.md`
- `docs/RETRO.md`, `docs/FINAL_REPORT.md`
- `CONTRIBUTING.md`

## Licence

Apache License 2.0. See `LICENSE`.
