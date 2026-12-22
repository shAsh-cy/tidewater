# Final audit, lens 2: reuse and duplication

Read-only review of the repository at the commit of 2026-12-14. No file other than this one was
written. Experiment scripts and raw jscpd output are in the scratch directory of the review
session, written here as `<scratch>/final-reuse/`.

## Verdict

The duplication gate is met with a wide margin, and it stays met when the threshold is
halved and the trees the gate does not scan are added. Token-level copy and paste is not the
problem of this codebase. What remains is a small number of ideas that exist twice, most of
them at the seams between workstreams, and most of them already named by the earlier quality
review and left open as "refactors with no change of behaviour". Two of them have drifted far
enough that the two copies now give different answers for the same input (M1, M2). The web
app is in better shape than the Python side: one color source, one formatting module with a
few leaks, generated document types used throughout.

No high finding. 5 medium, 7 low.

## Measurements

All runs from `web/`, jscpd 5.4.3, `--min-tokens 30 --min-lines 3 --threshold 100`, generated
code and `node_modules` ignored, test files included.

| Tree | Files | Clones | Duplicated lines | Duplicated tokens |
|---|---|---|---|---|
| `../src` (Python) | 117 | 51 | 353 (1.55%) | 2376 (1.45%) |
| `./src` (TypeScript and TSX, tests included) | 48 | 24 | 130 (1.30%) | 985 (1.28%) |
| `../bench` | 16 | 0 | 0 | 0 |
| `../tests` | 81 | 149 | 818 (4.47%) | 6889 (4.25%) |
| `../tools` | 4 | 0 | 0 | 0 |
| all Python trees in one run | 218 | 220 | 1269 (2.91%) | 10025 (2.92%) |
| `./src ./e2e ./scripts` in one run | 58 | 38 | 197 (1.65%) | 1586 (1.74%) |

For reference, the gate as configured (`.jscpd.json`, 60 tokens, 6 lines, `../src ./src`, web
test files ignored) reports 6 clones and 0.27 percent. The same settings over `src`, `web/src`,
`bench`, `tests`, `tools` and `web/e2e` report 24 clones and 0.56 percent.

`tests/` is the only tree above 3 percent at 30 tokens, and the gate does not scan it. The
single-tree runs miss clones between trees; the combined Python run adds 20 of them, all
between `bench/model.py` or `src/tidewater/harness/` and the test support modules (M3).

### How the clones read

Real duplication of an idea (each is a finding below):

- `adapters/iceberg_go.py` against `adapters/zamboni.py`: 8 clones, 82 lines, 554 tokens. M4.
- `harness/engine_world.py` against `harness/world.py`: 7 clones, 332 tokens. M5.
- `adapters/readers.py:83` against `harness/readers.py:227`: the visible part of M1.
- `tests/engine/support.py` against `tests/iceberg/support.py`: 13 clones, 128 lines, 1020
  tokens; the two `v3_support.py` files: 7 clones, 72 lines, 351 tokens;
  `tests/engine/support.py:155` against `tests/iceberg/test_committer.py:91`: 118 tokens. M3.
- `core/fakes.py:99` against `harness/journal.py:111`, and `core/plan.py:30` against
  `meter/meter.py:85`: L1.
- `bench/costdoc.py:69` against `core/plan.py:44`: L1.
- `bench/engines.py:250` against `cli/wiring.py:86`: L3.
- `web/e2e/states.ts:17` against `web/e2e/support.ts:32`, `web/src/testing/harness.tsx:20`
  against `:34`, the repeated openings in `web/e2e/smoke.spec.ts`: L7.
- `web/src/matrix/MatrixView.tsx:131` against `:140`: L7.

Incidental (same shape, no shared idea worth a helper):

- Import blocks: `cli/check.py:6` and `cli/soak.py:10`; `harness/check.py:14`, `repro.py:17`,
  `directed.py:17`, `scheduler.py:13`, `machine.py:24`; `engine/expiry.py:38` and
  `orphans.py:23`; `engine/rolling.py:16`, `iceberg/datafile.py:13`, `harness/invariants.py:5`,
  `iceberg/compat.py:25`; `harness/engine_check.py:50`, `tests/stack/live.py:12`,
  `tools/engine_smoke.py:16`.
- Pass-through methods of store decorators: `harness/journal.py:63-77` against
  `store/decorators.py:38-52`. A decorator of a seven-method protocol repeats seven
  signatures; a base class would hide which calls each decorator changes.
- Thin delegation to the shared `ForwardingServer`: `stack/catalog_proxy.py:148-158,237-243`
  against `stack/proxy.py:238-248,333-339`. The shared part is already in `stack/forward.py`.
- Constructors and `first_steps`/`abort` of the four operation classes in `engine/`
  (`compaction.py:168`, `dangling.py:133`, `expiry.py:314`, `orphans.py:212`). Each holds its own
  state; the common fields are four assignments.
- `store/fileio.py:116` against `:184`: `__len__` and `exists` of the PyIceberg `InputFile` and
  `OutputFile` subclasses, two methods each, imposed by two unrelated base classes.
- `iceberg/reachability.py:92` against `:118`: two constructions of `ReachableSet` from the
  same tuple, six lines.
- `meter/cost.py:301` against `:323`: the term dictionaries of expiry and orphan cleanup, which
  are the documented cost model written out.
- `harness/scenarios.py` and `harness/machine.py` self-clones: scenario scripts and Hypothesis
  rules, four to seven lines each, which read as data.
- `web/src/App.test.tsx` (19 clones, the largest 75 tokens) and the self-clones of
  `tests/iceberg/test_committer.py` (23) and `tests/engine/test_compaction.py` (11): arrange
  lines of neighbouring tests. They already go through `env`, `started()` and `fixture()`;
  what repeats is three to six lines of calls into those helpers.

## Findings

### Medium

**M1. Two pairs of readers classify the same library error differently, and one lets an
error through unclassified.**

- Where: `src/tidewater/adapters/readers.py:54` (`PyIcebergReader`) and `:70` (`DuckDBReader`),
  with the rule in `unsupported_reason` at `:31`; `src/tidewater/harness/readers.py:176`
  (`PyIcebergReader`) and `:206` (`DuckDBReader`), with the rule inline at `:198-203` and
  `:241-242`. `harness/engine_world.py:37-38` imports the first pair under other names
  beside the second.
- What is wrong: the quality review filed this as M4. Its resolution moved `ReadFailedError`
  to `core/errors.py` and both pairs now raise it, but there are still two classes named
  `PyIcebergReader` and two named `DuckDBReader`, each with `name = "pyiceberg"` or
  `"duckdb"`, and the rule that decides between "this reader cannot read that" (tolerated)
  and "the read failed" (a result) exists twice. The harness pair knows one marker
  (`"equality deletes"`, on `ValueError` only); the adapters pair knows two markers and three
  exception types. The harness `PyIcebergReader` catches neither `NotImplementedError` nor
  anything outside its list, and `ReaderPanel.read` (`harness/readers.py:279-285`) catches
  only the two reader errors.
- Why it matters: the model tier and the engine tier judge the same reader on the same table
  state by different rules, so a cell can be a tolerated limitation in one tier and a failed
  read in the other. A change to the rule has to be made twice.
- Verified: `<scratch>/final-reuse/readers_exp.py` replaces `StaticTable` in both modules
  with a stub that raises a chosen error and calls `read` on each class.

  | Error raised by the scan | adapters pair | harness pair |
  |---|---|---|
  | `NotImplementedError("deletion vectors are not supported")` | `ReaderUnsupportedError` | `NotImplementedError` escapes |
  | `ValueError("PyIceberg does not yet support ...")` | `ReaderUnsupportedError` | `ReadFailedError` |
  | `ValueError("found equality deletes in the scan")` | `ReaderUnsupportedError` | `ReaderUnsupportedError` |
  | `ValueError("file is equality delete encoded")` | `ReaderUnsupportedError` | `ReadFailedError` |
  | `duckdb.NotImplementedException` | `ReaderUnsupportedError` | `ReadFailedError` |

- Fix: keep `classified()` of `adapters/readers.py` as the one rule (move it to `core` or
  to a module both may import; `harness` may already import `adapters`) and have the harness
  readers call it. Then make one `PyIcebergReader` and one `DuckDBReader` that take how I/O
  is obtained (a `StoreFileIO` or S3 properties; a connection factory) as a constructor
  argument, as the quality review proposed.

**M2. Evidence documents are serialized by four pieces of code in two formats.**

- Where: `src/tidewater/report/documents.py:112` (`dump_json`: sorted keys, non-ASCII kept);
  `src/tidewater/cli/published.py:17` (`write_document`: `indent=1`, insertion order, ASCII
  escapes); `src/tidewater/harness/engine_check.py:237` and `:239` (inline, same as
  `write_document`); `src/tidewater/harness/mutants.py:593` (inline again).
- Related copies of the same seam: the UTC timestamp of a document is formatted in
  `cli/published.py:13` and in `report/build.py:105`; `SCHEMA_VERSION = "1.0"` is defined in
  `report/__init__.py:3` and again in `harness/documents.py:15`, although `harness/documents.py`
  already imports `tidewater.report.validate` two lines above.
- Why it matters: "how a published document is written" is one decision and it has been made
  twice. The files under `evidence/` show it. A diff of a regenerated document is only
  readable if key order is stable by rule; for half of the documents it is stable only as long
  as nobody reorders a dictionary literal.
- Verified: a script that loads each file and tests whether every object has sorted keys.
  `benchmarks.json`, `cost.json`, `summary.json` and `bundle.json` are sorted; `matrix.json`,
  `mutants.json`, `soak.json`, every file under `scenarios/` and `playbacks/` is in insertion
  order (first keys `schema_version`, `kind`, ...). Call sites found with
  `grep -rnE 'json\.dumps?\(' src bench tools`.
- Fix: one `write_document(path, document)` in `tidewater.report.documents` that validates,
  serializes with `dump_json` and writes; `cli/published.py`, `engine_check.py` and
  `mutants.py` call it. One `timestamp(now_ms)` in `report`, with `cli/published.timestamp`
  reduced to `timestamp(clock.now_ms())` or removed. `harness/documents.py` imports
  `SCHEMA_VERSION` from `tidewater.report`.

**M3. Test setup is copied between packages and not gated.**

- Where and what:
  - `tests/engine/support.py` (394 lines) starts as a copy of `tests/iceberg/support.py`
    (194 lines): schema and partition constants, `day_target`, `rows_on`, `arrow_rows`,
    `keys_of`, `duckdb_scan`, and an `Env` dataclass with the same store, catalog and
    committer stack and the same `create_table`, `state`, `view`, `new_path`, `data_file`.
    13 clones, 128 lines, 1020 tokens; the largest is 25 lines and 240 tokens
    (`engine/support.py:65-89`, `iceberg/support.py:49-73`).
  - `tests/engine/v3_support.py:45-77` and `tests/iceberg/v3_support.py:65-108`: the same
    `_V3ManifestWriter` and `_v3_data_file`. 7 clones, 72 lines.
  - `ScriptedCatalog` is defined twice: `tests/engine/support.py:127` and
    `tests/iceberg/test_committer.py:59`. The `commit` bodies are the same for four script
    words and then differ (`"ambiguous-held"` in one, `"ambiguous-late"` in the other).
  - Four `Meter` doubles with the same no-op `scope`: `core/fakes.py:96` (`NullMeter`),
    `tests/store/recording.py:13` (`RecordingMeter`), `tests/engine/support.py:102`
    (`CountingMeter`), `harness/journal.py:98` (`RequestTally`). `CountingMeter.counts` is
    `RecordingMeter.count` kept as a dictionary.
  - `SimulatedCrash` is defined in `tests/engine/support.py:61` and in
    `src/tidewater/harness/faults.py:29`.
  - A third environment of the same stack: `bench/model.py:105` (`ModelEnv`), which shares 9
    clones with the two test supports (`bench/model.py:40-50,74-78,112-116,144-155`), and a
    fourth in `harness/world.py:320-330`.
- Why it matters: this is the "copy-pasted test setup that should be fixtures or factories"
  the standard names. `tests/` is 4.47 percent duplicated at 30 tokens against 1.55 percent
  for `src/`, and neither `tests/` nor `bench/` is in the gate, so the figure can only grow.
  The two `ScriptedCatalog` classes have already drifted.
- Verified: the jscpd runs above; `diff` of the first 140 lines of the two support modules;
  `grep -rn 'class ScriptedCatalog\|class SimulatedCrash\|def scope(self, operation'`.
  The quality review filed part of this as L2 and it was left open; the counts here are
  higher than its counts because the threshold is lower and `ScriptedCatalog` is added.
- Fix: one `tests/support/` package: `tables.py` (schema, spec, row helpers, `duckdb_scan`),
  `env.py` (one `Env`; the engine tests extend it by composition with the engine context and
  audit log), `catalogs.py` (one `ScriptedCatalog` with the union of the script words),
  `v3.py`. `tests/engine/support.py` keeps only what is about the engine (`FailNth`,
  `step_through`, `finish`). Import `SimulatedCrash` from `harness.faults` or move it to
  `core/fakes.py`. Then add `../tests ../bench` to the `dup` target of the `Makefile`; at the
  gate's own thresholds the wider run is at 0.56 percent, so it passes today.

**M4. The two command-line adapters are one class written twice.**

- Where: `src/tidewater/adapters/iceberg_go.py:142-167,217-238,248-254` and
  `src/tidewater/adapters/zamboni.py:159-184,233-251,254-260`. Constructor, `discover`,
  `capabilities`, the whole of `_execute` after the capability check, `start` and
  `read_version` are the same text with the engine name changed. 8 clones, 82 lines, 554
  tokens, which is 23 percent of all duplicated tokens in `src/` at this threshold.
- Why it matters: the option handling added for the quality review (`cutoff_conflict`,
  `ignored_keys`, `with_ignored`) had to be wired into both `_execute` bodies. A third
  command-line engine would be a third copy. This was L1 of the quality review, left open.
- Verified: jscpd output for `../src`; side by side reading of both files.
- Fix: a `CliEngine` class in `adapters/` that owns config, sandbox, clock, binary, version,
  timeout, the REST check, `_execute` and `start`, and takes a small per-engine object with
  `name`, `subcommands`, `honoured_options`, `environment(config, sandbox)`,
  `command(request, ...)`, `classify(op, result)` and the version pattern. The two modules keep
  their flag tables and classifiers, which are the parts that differ.

**M5. `EngineWorld` overrides step handlers of `World` by copying their bodies.**

- Where: `src/tidewater/harness/engine_world.py:484-525` (`_append`, `_delete`, `_upsert`) and
  `:529-532` (`_arm`) against `src/tidewater/harness/world.py:523-534,567-594,658-661`; the
  table creation at `engine_world.py:336-343` against `world.py:323-330`. 7 clones, 332
  tokens.
- What is wrong: the handlers differ in two points only: which writer is chosen, and how its
  result becomes a snapshot id (`_resolve(writer, result, effect)` against
  `_written(result, effect)`). Everything around those two points (skip when no key is live,
  compute the next revisions, apply to the model at the step index) is repeated. The copies
  are no longer equal: `World._delete` handles `REASON_NO_ROWS` (`world.py:574-577`) and the
  override does not.
- Why it matters: the bookkeeping that keeps the model in step with the table is the part of
  the harness every invariant depends on, and it exists once per tier.
- Verified: jscpd output; reading both classes. Whether the missing `REASON_NO_ROWS` branch
  can be reached with the DuckDB writer was not tested.
- Fix: keep `_append`, `_delete`, `_upsert` in `World` only, and give them two hooks that
  `EngineWorld` overrides: `_writer_for(kind, args)` and `_committed(writer, result, effect)`
  returning the snapshot id or None. The same for `_create_table(raw_catalog)`.

### Low

**L1. The billing classes and the request-count record exist three times.**

- Where: the mapping of store operations to Class A, Class B and free is in
  `src/tidewater/meter/prices.py:21` (`DEFAULT_CLASSES`), in every table of
  `meter/price_tables.toml`, and hard-coded in `src/tidewater/harness/journal.py:116-125`
  (`RequestTally.record`). The five fields `class_a, class_b, free_ops, bytes_read,
  bytes_written` are declared in `core/plan.py:21-25` (`CostEstimate`), `meter/meter.py:79-83`
  (`Requests`) and `harness/journal.py:105-109` (`RequestTally`), with `to_dict` twice
  (`core/plan.py:30`, `meter/meter.py:85`) and the inverse written by hand twice
  (`core/plan.py:43`, `bench/costdoc.py:68`).
- Why it matters: a price table with another class mapping would change the meter and not the
  harness totals that the scenario documents publish. The quality review listed the tally under
  L4; it is unchanged.
- Verified: reading; `grep -rn 'class_a' src bench`.
- Fix: `RequestTally.record` looks the class up in `DEFAULT_CLASSES` (harness may import
  meter) or holds a `Requests` and adds to it. Give `Requests` a `from_dict` and let
  `CostEstimate` hold a `Requests` or reuse its field list.

**L2. Invariant titles are written in three places and two names are dead.**

- Where: `src/tidewater/core/invariants.py:20` (`INVARIANT_TITLES`), `web/src/format/invariants.ts:4`
  (`NAMES`), and the table in `docs/HARNESS.md:40-48`. The wording differs: "Logical content"
  against "logical content invariant", "Row lineage (v3)" against "row lineage".
- `INVARIANT_TITLES` is read by nothing but its own test (`tests/core/test_outcome.py:32`).
  `core/outcome.py:128` (`worst`) is a deprecated alias that only `tests/core/test_outcome.py`
  still calls.
- Why it matters: the docstring of the Python module says the titles are "used in reports, UI
  and injected-bug tables"; none of the three uses it. The TypeScript table is keyed by the
  generated `InvariantId`, so a missing id fails the build, but the text is free to drift.
- Verified: `grep -rn INVARIANT_TITLES src bench tools tests`, `grep -rn '\bworst\b' src tests bench`.
- Fix: either delete `INVARIANT_TITLES` and `worst` with their tests, or make the Python
  table the source: write it to a small JSON file beside the schema, have
  `web/scripts/gen-types.mjs` emit it as a typed constant, and render the first column of the
  `docs/HARNESS.md` table from it.

**L3. Small helpers and constants repeated (quality L4 and L7, still open).**

- `MIB = 1024 * 1024`: `engine/config.py:13`, `meter/cost.py:39`, `report/budget.py:8`,
  `bench/calibrate.py:34`, `bench/memory.py:24`, `bench/rewrite.py:35`,
  `tests/meter/test_cost.py:32`.
- Hour and day in milliseconds: `engine/config.py:14-15`, `adapters/zamboni.py:33`,
  `harness/workloads.py:26`, `tests/engine/support.py:56-57`, `tests/adapters/test_engines.py:34`.
- The branch name: `iceberg/metadata.py:27` (`MAIN_BRANCH`), `harness/checker.py:38` and
  `harness/worldops.py:49` (`MAIN`), and the bare literal in `harness/world.py:403,499`,
  `harness/readers.py:149`, `harness/testwriter.py:207`, `core/types.py:152`.
- One compact canonical JSON line: `core/plan.py:151`, `meter/meter.py:247,271`,
  `bench/raw.py:33` (only the first passes `ensure_ascii=False`). The gzip writer with
  `mtime=0`: `meter/meter.py:273`, `bench/raw.py:27`.
- `head_snapshot_id`: `engine/planfile.py:20` and `harness/checker.py:52`.
- The loop that steps a run to its end: `engine/run.py:78` (`drive`, typed to `PhasedRun`) and
  `bench/engines.py:327` (`drive_engine`).
- The engine context of a real catalog: `cli/wiring.py:86-95` and `bench/engines.py:250-257`.
- Verified: one grep per item over `src`, `bench`, `tests` and `tools` (for example
  `grep -rnE '^\s*_?MIB\s*=' --include=*.py`, `grep -rn 'sort_keys=True'`, `grep -rn 'mtime=0'`,
  `grep -rn '"main"'`); every hit listed above was opened.
- Fix: `core/units.py` with `MIB`, `HOUR_MS`, `DAY_MS`; `MAIN_BRANCH` in `core/types.py`,
  re-exported by `iceberg/metadata.py`; `canonical_json` exported from `core/plan.py` and
  a `gzip_reproducible(text)` beside it; type `drive` to `MaintenanceRun` and delete
  `drive_engine`.

**L4. A second location normalizer in the harness, and a third splitter in the S3 store.**

- Where: `src/tidewater/harness/worldops.py:423` (`canonical`), used by `outside_deletes` at
  `:436-441`; `src/tidewater/store/s3.py:33` (`split_s3_location`) beside
  `src/tidewater/store/location.py:48` (`parse_location`) in the same package.
- What is wrong: the quality review's M7 put one parser in `store/location.py` and built the
  three production spellings on it. These two were not part of that. They disagree with it:

  | Input | `harness.worldops.canonical` | `iceberg.paths.normalize_location` | `store.s3.split_s3_location` |
  |---|---|---|---|
  | `s3a://B/k/x` | `s3a://B/k/x` | `s3://B/k/x` | `("s3a", "B", "k/x")` |
  | `S3://b/k` | `S3://b/k` | `s3://b/k` | refused |
  | `s3://b//k` | `s3://b/k` | `s3://b//k` | `("s3", "b", "/k")` |
  | `file:///a/./b/../c` | `/a/c` | `file:///a/./b/../c` | refused |

- Why it matters: `canonical` decides the invariant "no delete outside the table location".
  With a table at `s3://` and a delete recorded through an `s3a://` spelling it would report a
  violation that is not one. The tiers as they run today use one spelling each, so nothing
  published is affected. Resolving `..` is something the harness judge needs and the
  production normalizer must not do, so part of the difference is wanted; it is not written
  down (ADR 0031 covers manifests and scans, not paths).
- Verified: a script that calls the three functions on ten spellings (output above).
- Fix: `canonical` calls `parse_location`, then applies `posixpath.normpath` to the path part,
  and a line in ADR 0031 says why the harness resolves relative segments itself.
  `split_s3_location` takes scheme, authority and key from `parse_location` and keeps its own
  error class.

**L5. Number formatting outside `web/src/format/format.ts`.**

- `web/src/data/parse.ts:35,38` format counts with `toLocaleString("en-US")` where
  `formatCount` exists; `:103-104` formats megabytes with `toFixed(1)` and hard-codes
  "20 MB" beside `MAX_REPORT_BYTES` at `:23`. This is L8 of the quality review; its
  resolution table has no row for L8 or L9, so it was neither fixed nor recorded as open.
- `web/src/format/prose.ts:74` groups digits with `toLocaleString` instead of `formatCount`.
- The CSS percentage of a share is written twice: `web/src/cost/WhatIfPanel.tsx:34-36`
  (`percent`) and inline at `web/src/hero/HeroView.tsx:105`.
- `web/src/format/format.ts:6` (`cents`) and `:18` (`fixedTwo`) are the same
  `Intl.NumberFormat`.
- `1024 * 1024` is in `web/src/cost/model.ts:11` and `web/src/data/parse.ts:23,103`; the
  milliseconds of a day in `web/src/cost/model.ts:12` and `web/src/format/format.ts:57`.
- Verified: `grep -rnE 'toFixed|toLocaleString|Intl\.' web/src` with tests excluded.
- Fix: `parse.ts` uses `formatCount` and `formatBytes(MAX_REPORT_BYTES)`; export a
  `cssPercent(share)` from `format.ts` for the two geometry uses; delete `fixedTwo` and use
  `cents`; export `MIB` and `MS_PER_DAY` from `format.ts`.

**L6. Three fields of the schema are free strings, so the web app compares literals the
compiler cannot check.**

- Where: `src/tidewater/report/schema.json`: `Step.outcome` (the allowed values are listed in
  its description only), `CostOperation.op`, and `op` of the control work rows of `Mutants`.
  In the generated `web/src/generated/report.d.ts` they are `string` (lines 99, 274, 305).
  Python has `OutcomeKind` and `OpKind` for the same values.
- Consequence in the web app: `web/src/format/narrate.ts:140,174,209` and
  `web/src/matrix/explain.ts:7` compare `step.outcome` with `"ok"`;
  `web/src/cost/WhatIfPanel.tsx:252` compares `o.op` with `"compact"`;
  `web/src/teeth/control.ts:10` is a `Record<string, string>` keyed by operation names written
  by hand. `Step.op` and `Step.lane`, which are enums in the schema, are checked.
- Why it matters: these are the hand-written stand-ins for types that the schema should
  produce. A renamed outcome would pass validation and the build, and change what is narrated.
- Verified: reading the schema and the generated file; grep for the comparisons.
- Fix: add `OutcomeKind` and `MaintenanceOp` enum definitions to `schema.json`, reference them
  from the three fields, regenerate. `CONTROL_OPS` becomes `Record<MaintenanceOp, string>`.
  The schema is owned by the lead, so this is one decision, not a web change.

**L7. Web test setup repeated; one legend rendered twice.**

- `web/e2e/smoke.spec.ts`: no `beforeEach` and no `test.use`. `routeEvidence(page)` followed by
  `page.goto("/")` opens 20 tests; `setViewportSize({ width: 390, height: 844 })` is written 9
  times (lines 170 to 475) and `emulateMedia({ reducedMotion: "reduce" })` 9 times. Lines 54,
  153 and 195 set 1366x768, which `web/playwright.config.ts:15` already sets.
- `web/e2e/states.ts:17` (`routePublished`) and `web/e2e/support.ts:32` (`routeEvidence`) are
  one route handler with two fallbacks.
- The sample bundle is assembled in `web/e2e/support.ts:53` and in
  `web/src/testing/harness.tsx:44`; `fixture` and `published` in `harness.tsx:20-42` differ in
  the directory only.
- The viewport lists of `web/e2e/overflow.spec.ts:8` and `web/e2e/screenshots.spec.ts:12` are
  separate constants; they differ on purpose (the overflow test has no phone width), which a
  shared list with a filter would say.
- `web/src/matrix/MatrixView.tsx:131-139` and `:140-149` map `STATUS_ORDER` twice into the
  same list items, once hidden from assistive technology and once with the meaning appended.
- Verified: jscpd run over `./src ./e2e ./scripts`; `grep -c` on the spec file.
- Fix: in `smoke.spec.ts`, `test.describe("on a phone", ...)` with
  `test.use({ viewport: PHONE, reducedMotion: "reduce" })` and a `beforeEach` that routes and
  opens the page; one `routeEvidenceFrom(fallback)` in `support.ts`; one
  `readValidated(directory, path, kind)` in `harness.tsx`; a small `LegendItems` component
  with a `withMeaning` prop.

## Earlier findings checked

| Earlier finding | State now | How checked |
|---|---|---|
| quality M3, two cost models and two `CompactionShape` types | fixed: `engine/priced_cost.py` delegates every prediction to `meter/cost.py`, and `engine/cost.py` re-exports the meter's shapes | reading; `grep -n 'def ' src/tidewater/meter/cost.py` |
| quality M5, prediction error defined twice with opposite sign | fixed: `web/src/format/format.ts:88` uses the definition of `meter/cost.py:427` and says so; the formula still exists once per language | reading both |
| quality M7, three parsers for `file:` locations | fixed for the three it named (`store/location.py`); two more remain, see L4 | the script of L4 |
| quality M4, two reader implementations | partly fixed, see M1 | the experiment of M1 |
| quality L1, L2, L4, L7 | open as recorded in `docs/STATUS.md`; restated as M4, M3, L3 with current counts | jscpd and grep |
| quality L8 | not fixed and not recorded, see L5 | grep |

## Recorded as deliberate, and checked

- **A second cost calculator in the web app.** `web/src/cost/model.ts:14` (`requestDollars`)
  and `:83` (`whatIf`) repeat in simplified form what `meter/prices.py:63` and
  `meter/cost.py:401` (`payback_reads`) compute. ADR 0061 records why: the published figure is
  one number per operation and cannot follow the sliders. The two give different answers for
  the same run, computed here from `evidence/cost.json`: 2.85 full reads published against
  1.04 from the page's model for the first compaction, 1.56 against 1.03 for the second. The
  page shows both and explains the two bases (UI review rounds 1 to 9). Not filed.
- **The harness reads manifests and scans files with its own code** (`harness/manifests.py`,
  `harness/readers.py:ReferenceScan`), per ADR 0031. Not counted as duplication.

## Not verified

- Whether the `REASON_NO_ROWS` branch missing from `EngineWorld._delete` (M5) can be reached
  with the DuckDB writer of the engine tier. It needs the local stack.
- Whether PyIceberg at the pinned version raises a plain `NotImplementedError` from a scan
  of a table the model tier can produce (M1, first row of the table). The experiment
  injects the error; it does not show a real table that triggers it.
- Whether the fixtures under `web/src/fixtures/` are the current output of
  `web/scripts/make-samples.mjs`. The script was not run, because it writes into the
  repository.

## What is in good shape

- The gate itself: 0.27 percent at the configured thresholds, 0.56 percent when `bench`,
  `tests`, `tools` and `web/e2e` are added, against a limit of 3.
- `bench/` and `tools/` have no clone at 30 tokens.
- Colors: every color is in `web/src/design/tokens.ts`. No hex or `rgb()` literal in any CSS
  file or in any other TypeScript file (`grep -nE '#[0-9a-fA-F]{3,8}\b|rgba?\('`). The size
  scale of the hero is one function (`web/src/hero/scale.ts`) read by the canvas and the legend.
- Report document types: every document type in the web app comes from
  `web/src/generated/report.d.ts`. The hand-written types found (`Baseline`, `WhatIf`,
  `ControlRow`, `Outcome` of `teeth/outcome.ts`, `CostMeasure`, store state) are view models
  or are derived from generated types by indexing (`Cell["status"]`, `Matrix["scenarios"][number]`,
  `NonNullable<Mutants["control"]>`), not copies of them. Test fixtures get their type by
  passing the compiled validator (`web/src/testing/harness.tsx:20`).
- Number formatting in the web app is in one module apart from the leaks in L5; Markdown
  tables are formatted in one Python module (`report/tables.py`, `number`, `_stat`, `_ratio`).
- Cost arithmetic in Python is in one module (`meter/cost.py`); the engine has none of its own.
- Price tables are data (`meter/price_tables.toml`) loaded by one parser.
- Option handling shared by the adapters is in one module (`adapters/options.py`).
- The forwarding server shared by the two proxies is one class (`stack/forward.py`).

## Not examined

- `web/scripts/make-samples.mjs` (762 lines) beyond its first 60 lines. It is a second
  generator of report documents, in JavaScript, for sample data; whether its table simulator
  repeats logic of `harness/documents.py` was not compared.
- CSS (`web/src/design/views.css`, `components.css`) for repeated rule blocks. jscpd was run
  on Python, TypeScript, TSX and JavaScript only.
- `harness/mutants/` patches and `evidence/`.
- `src/tidewater/harness/testwriter.py` against `adapters/writers.py` and
  `iceberg/datafile.py`: three ways to write table files exist; only the jscpd output was
  read for them (two import-level clones).
- `tests/harness/engines.py` (451 lines of engine doubles) against the adapters.
- React hook use, request counts and latency: other lenses.
- No test suite was run. The two experiments import the package and call functions; they
  start no service and touch no table.
