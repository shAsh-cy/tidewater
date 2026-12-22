# Review: code quality, duplication and SOLID

**Verdict.** The codebase is disciplined in most places the standard cares about. The import contracts hold, `core` does no I/O, collaborators are injected, there are no bare excepts, and the web app follows the store and renderer rules with zero clones at a lowered jscpd threshold. The real problems sit at the seams between workstreams built in parallel, where the same concept was defined twice with different meanings:

- `older_than_ms` is an age in the reference engine and an absolute cutoff everywhere else. A harness expiry run against the reference engine does nothing and reports no violation.
- The engine and the meter each have a cost vocabulary. The adapter between them drops fields, so the published expiry prediction is far off.
- "Prediction error" is computed two different ways in Python and TypeScript.
- Readers exist twice with different error contracts.
- `file:` locations are parsed three times with different results.

One naming defect (`worst()` returns the best kind) lets a partly failed compaction exit 0. Nothing found can corrupt table data. No file in the repository was modified; experiment scripts are under `<scratch>/exp/`.

## Findings

### High

**H1. `older_than_ms` has two opposite meanings; harness expiry against the Tidewater engine is a no-op that passes.** (Latent on `main`: no harness factory for `TidewaterEngine` exists yet. Downgrade to medium if the worktree wiring already translates the option.)
- Where:
  - `src/tidewater/engine/config.py:24` and `src/tidewater/engine/expiry.py:84-88` treat it as an age (ADR 0023).
  - `src/tidewater/harness/world.py:602-603` and `src/tidewater/harness/ops.py:123` convert `older_than_age_ms` into an absolute timestamp.
  - `src/tidewater/adapters/zamboni.py:181`, `src/tidewater/adapters/iceberg_go.py:171` and `src/tidewater/adapters/pyiceberg_driver.py:55` treat it as an absolute timestamp.
  - `src/tidewater/core/protocols.py:134` lists it as a "common key" without saying which.
- What is wrong: one `MaintenanceRequest` option key carries two meanings. Sent through the harness, the reference engine reads a timestamp near 1.8e12 as an age, so no snapshot is ever old enough.
- Verified by experiment (`world_expire.py`): a `World` with a `TidewaterEngine` factory, four appends, clock advanced 10 days, then `ops.start(1, EXPIRE, options={"older_than_age_ms": 0, "retain_last": 1})`. Result: `nothing-to-do | no snapshot or ref to expire`, 4 snapshots left, 0 violations. A second run (`expire_cost.py`) with `older_than_ms=now` on a table with 11 expirable snapshots also returned nothing-to-do.
- Consequence once wired: every expiry step in `make harness-smoke` and the scenarios is vacuous for the reference engine, so invariants I2, I3 and I5 are never exercised after expiry.
- Related: the harness expiry options (`scenarios.py:30`, `scheduler.py:160`, `machine.py:131`) do not pass `allow_delete`. The engine default is `False`, so even with the age fixed, expiry would never delete files.
- Fix: use two distinct keys in `core` (`older_than_age_ms` and `older_than_timestamp_ms`), documented on `MaintenanceRequest`, and have each engine refuse the one it cannot honour. Add a harness test that asserts an expiry step against the reference engine removes snapshots.

### Medium

**M1. The expiry cost prediction is fed the wrong quantities; the HEAD-prediction commit has no effect for expiry.**
- Where: `src/tidewater/engine/expiry.py:198`, `src/tidewater/engine/priced_cost.py:41-47`, `src/tidewater/engine/cost.py:35-42`.
- What is wrong: the expiry planner builds `MetadataShape(manifests_read=len(selection.expired), manifests_written=1)`. That is the number of expired snapshots labelled as manifests, with `files_read` and `deleted_objects` left at 0. `PricedCostPredictor.expire` maps `files_read` to `manifest_lists_read` and `deleted_objects` to `files_deleted`, so both are always 0.
- Verified (`expire_cost.py`, quick layout): plan terms were `manifest_list_gets 0, manifest_gets 11, proof_heads 0, deletes 0`. Measured was class B 76, free 44.
- Published evidence shows the same: `evidence/cost.json` `model.expire` has class B 27 predicted against 318 measured, and free 0 against 238.
- The commit of 2026-12-05 added `proof_heads` to `predict_expire`, but the term stays 0 because the shape never carries a delete count.
- `docs/COST_MODEL.md:88-91` still says the planner's estimate does not include the HEAD requests. That is stale for orphans and misdescribes the cause for expiry.
- The same generic shape leaks elsewhere:
  - Dangling passes `files_read=unscoped` (`dangling.py:107`), which `PricedCostPredictor.dangling` ignores.
  - Orphans puts manifest lists inside `manifests_read` (`orphans.py:148`) and the predictor then adds `max(1, files_read)` manifest lists again.
- Fix: delete `engine.cost.MetadataShape` and have each operation build the meter's `ExpireShape`, `OrphanShape` or `DanglingShape` directly, with real manifest-list, manifest and to-delete counts. Regenerate the evidence and fix the doc paragraph.

**M2. `core.outcome.worst()` returns the best kind, so a partly failed compaction exits 0.**
- Where: `src/tidewater/core/outcome.py:80-89`, used at `src/tidewater/engine/compaction.py:350`.
- What is wrong: the docstring says "any commit wins", against the name. Verified (`misc.py`): `worst([SAFETY_ABORT, FAILED, COMMITTED])` gives `committed`, exit code 0. `worst([CONFLICT, SAFETY_ABORT])` gives `conflict`, so a safety abort is reported as exit 3, not 5.
- A maintainer reading `kind=worst(kinds)` will assume failures dominate. `tidewater apply` returns 0 when one group committed and the rest failed or were ambiguous; only the reason text says so.
- Fix: rename to what it does (`summary_kind`), or add a `PARTIAL` kind or a non-zero exit when any group is not committed or nothing-to-do. Order the non-commit kinds by severity instead of first-seen.

**M3. Two cost models and two `CompactionShape` types.**
- Where: `src/tidewater/engine/cost.py` (`CompactionShape`, `list_requests`, `payback_reads`, `RequestCountPredictor`) against `src/tidewater/meter/cost.py` (same names, different arithmetic).
- What is wrong:
  - `engine/cost.py` says "the planner never does cost arithmetic itself", then `RequestCountPredictor` does it, and it is the `EngineContext` default.
  - `payback_reads` means requests over requests in one module and dollars over dollars in the other.
  - `PricedCostPredictor.compaction` copies eight fields by hand between the two identical dataclasses.
  - The list page size lives in `store.decorators.LIST_PAGE_SIZE` and again in `CostModel.list_page_size`.
  - `predict_orphans` takes positional numbers while its siblings take a shape, although `OrphanShape` exists.
- From reading. M1 is a direct consequence.
- Fix: keep one shape vocabulary (the meter's; engine may import meter). Make the unpriced predictor the priced one with an empty price list, or delete it.

**M4. Two reader implementations with the same names and different error contracts.**
- Where: `src/tidewater/adapters/readers.py:42,61` and `src/tidewater/harness/readers.py:178,208`; `ReaderPanel.read` at `harness/readers.py:269-279`; `core/protocols.py:191`.
- What is wrong: both packages define `PyIcebergReader` and `DuckDBReader` with `name = "pyiceberg"` and `"duckdb"`.
  - The harness pair wraps failures in `ReadFailedError`, a `TidewaterError` defined in `harness`, not in `core/errors.py`.
  - The adapters pair passes "every other error on unchanged" (raw `duckdb.Error`, `OSError`, `ValueError`).
  - `ReaderPanel.read` catches only `ReaderUnsupportedError` and `ReadFailedError`. Placing the adapter readers in the panel turns a missing data file into an uncaught exception, not a recorded failed read.
  - The `Reader` protocol documents only `ReaderUnsupportedError`.
  - "Unsupported" detection differs too: the harness matches `"equality deletes"`; the adapters match five substrings, including a bare `"unsupported"` or `"not supported"` anywhere in the message, which can reclassify a real failure as a tolerated limitation.
- From reading; jscpd also reports the shared `close`/`read` body (`adapters/readers.py:74` and `harness/readers.py:229`).
- Fix: move `ReadFailedError` to `core/errors.py`, state both exceptions on the `Reader` protocol, and keep one pair of readers parameterized by how I/O is obtained (store-backed FileIO or S3 properties).

**M5. "Prediction error" is defined twice with opposite sign and a different denominator.**
- Where: `src/tidewater/meter/cost.py:415-429` computes `100 * (predicted - measured) / measured`. `web/src/format/format.ts:67-71` (`formatDelta`) computes `(measured - predicted) / predicted`. Both appear on the cost view (`web/src/cost/CostView.tsx:101` per row, `:159` for the Python medians).
- Computed from `evidence/cost.json` class B: the Python median absolute error is 19.5 percent. The per-row figures the page shows are +24.2, +16.7, +1077.8, +57.1 and +14.5 percent, median 24.2. A reader cannot reconcile the rows with the summary.
- From reading plus arithmetic on the published file.
- Fix: publish the per-field error in the document (the schema already carries `prediction_error`) and render it, or make `formatDelta` use the Python definition and say so in its comment.

**M6. Zamboni exit 3 classification is the inverse of its docstring and ADR 0042.**
- Where: `src/tidewater/adapters/zamboni.py:97-101`.
- What is wrong: the docstring and ADR say unsupported for documented blockers or `UnsupportedOperation`, "otherwise refused". The code returns `REFUSED` only when stderr starts with `"cannot compact"` and names no documented blocker; everything else is `UNSUPPORTED`.
- Verified (`zam.py`): exit 3 with `"refusing to expire: table is locked by policy"` gives `unsupported`; with `"blocked: some new reason"` gives `unsupported`.
- An unknown refusal is therefore reported as a capability gap. No test covers the default branch.
- Fix: default to `REFUSED`, and return `UNSUPPORTED` only for the documented blockers and `UnsupportedOperation`. Add the two cases as tests.

**M7. Three parsers for `file:` locations that disagree; `VirtualClockStore` loses virtual creation times.**
- Where: `src/tidewater/store/local.py:15` (`local_fs_path`), `src/tidewater/store/decorators.py:19` (`_clock_key`), `src/tidewater/iceberg/paths.py:21` (`normalize_location`).
- Verified (`misc.py`): for `file://localhost/a/b` the three give `/a/b`, `/localhost/a/b` and `file:///a/b`. For `file:///a//b` they give `/a//b`, `/a//b` and `file:///a/b`.
- Effect: a `put` through `file://localhost<dir>/x` followed by `head("<dir>/x")` returns the real file mtime, not the virtual clock's time. A `put` to `<dir>//y` then `head("<dir>/y")` does the same.
- In the model tier that makes grace-window decisions depend on wall-clock mtimes for those spellings.
- Blast radius is small: the harness uses `file:///` consistently.
- Fix: put one pure location parser in `core` or `store` (no I/O is involved) and build `local_fs_path`, `_clock_key` and `normalize_location` on it.

**M8. Request fields accepted and silently ignored.**
- Where: `src/tidewater/engine/engine.py:33-40`.
- What is wrong:
  - `partitions` reaches only `CompactionOperation`. A dangling, expire or orphans request with `partitions` set acts on the whole table. The Zamboni and iceberg-go adapters answer `UNSUPPORTED` for the same request (`zamboni.py:205`, `iceberg_go.py:205`).
  - `TidewaterEngine.start` refuses unknown options (`config.py:75`), but the two CLI adapters ignore any key they do not know, such as `max_delete_fraction`, or `min_input_files` for iceberg-go.
  - The same request therefore means different things per engine, with nothing in the outcome saying so.
- From reading.
- Fix: refuse `partitions` for operations that cannot honour it. Have adapters list the options they honour and put ignored keys in `Outcome.reason` or refuse them.

**M9. `make check` cannot pass on `main`: four targets call commands that do not exist.**
- Where: `Makefile` targets `harness-smoke`, `mutants-quick`, `mutants-full`, `engines` and `demo` run `tidewater check` and `tidewater mutants`. `src/tidewater/cli/main.py:20` registers only doctor, inspect, plan, explain, apply, bench, stack and report.
- Verified: `uv run tidewater check --help` and `tidewater mutants` both end with `invalid choice`.
- `CONTRIBUTING.md` presents `make check` as a working gate. This is presumably the harness work in progress, but until it lands the documented gate fails at its second step.
- Fix: land the commands with the harness, or mark the targets as pending in the Makefile and `docs/STATUS.md`.

### Low

**L1. Adapter duplication.** `adapters/zamboni.py` and `adapters/iceberg_go.py` share the constructor, `discover`, `_execute`, `start`, `read_version` and `locate_*` almost line for line (8 jscpd clones, the largest 13 lines and 91 tokens). Fix: a small `CliEngine` helper holding config, sandbox, binary, version and timeout, with per-engine `command` and `classify`.

**L2. Test fixtures written twice.**
- `tests/engine/support.py` and `tests/iceberg/support.py` share 9 clones (the largest 25 lines, 240 tokens); `tests/engine/v3_support.py` and `tests/iceberg/v3_support.py` share 3.
- Four separate environment builders assemble the same LocalStore, VirtualClockStore, CountingStore, `compat.sql_catalog`, `PyIcebergCatalog` and `Committer` stack: `bench/model.py:ModelEnv`, `harness/world.py:World.__init__` and the two test supports.
- `bench/engines.py:250` repeats `cli/wiring.py:85`.
- `SimulatedCrash` is defined in both `tests/engine/support.py` and `harness/faults.py`.
- The jscpd gate does not scan `tests/` or `bench/`, so none of this is gated.

**L3. `harness/world.py:World` is a god object.** It is 735 lines with about 45 methods. It builds the catalog, stores, writers and maintainers, dispatches 13 op kinds, tracks runs and staged writes, builds playback frames and runs the invariant checks. Fix: split construction (a `WorldBuilder`), op handlers by lane, and run tracking. Raise it with the harness owner while that code is still moving.

**L4. Small helpers and constants repeated.**
- Canonical JSON (`sort_keys`, compact separators) is written five times: `core/plan.py:151`, `report/documents.py:115`, `meter/meter.py:247,271` and `bench/raw.py:33`. Only two pass `ensure_ascii=False`, so non-ASCII content serializes differently.
- The gzip `mtime=0` writer appears in `meter/meter.py:_compress` and `bench/raw.py:_compress`.
- `MIB` is defined six times; day and hour milliseconds three times (`engine/config.py`, `adapters/zamboni.py`, `harness/workloads.py`).
- The literal `"main"` appears six times beside `iceberg.metadata.MAIN_BRANCH` and `harness.checker.MAIN`.
- `harness/journal.py:RequestTally` hard-codes the A/B/free classification that `PriceTable.classify` owns.

**L5. Errors outside the hierarchy.**
- `ValueError` in `core/fakes.py:28` and `adapters/writers.py:37,140`; `TypeError` in `stack/config.py:127`; `AssertionError` in `harness/rng.py:64`.
- `iceberg/catalog.py`: `load` maps only `NoSuchTableError`, and `commit` re-raises unrecognized `ValueError` raw (line 99). Auth, server and network failures on load reach the CLI as tracebacks, because `cli/main.py` catches only `TidewaterError`.

**L6. Monotonic time read directly.** `store/clock.py:1` says it is the only library code that reads time. `time.perf_counter_ns` is also called in `store/decorators.py:82-118`, `stack/forward.py:243`, `adapters/sandbox.py:82`, `adapters/smoke.py:172` and `harness/soak.py:175`. `RequestMeter` takes an injectable `monotonic_ns`, but `CountingStore` does not, so `MeterEvent.latency_ns` is nondeterministic in the model tier. `export_jsonl_gz` describes its output as byte-for-byte reproducible, which holds only for identical latencies. Fix: inject the monotonic source into `CountingStore`, or drop `latency_ns` from the export.

**L7. Names and docstrings that mislead.**
- `core/protocols.py:132` points to `docs/ARCHITECTURE.md`, which does not exist.
- `core/fakes.py` holds `NullMeter`, which production wiring uses (`cli/wiring.py:92`, `cli/stack.py:23`).
- `engine/orphans.py:262` stores would-delete paths in `GroupOutcome.files_removed`, which is documented as paths dropped from metadata.
- `orphans.metadata_for_reachability` takes a parameter only to `del` it.
- `engine/run.py:drive` is typed to `PhasedRun`, not `MaintenanceRun`, so `bench/engines.py:drive_engine` reimplements it.
- `cli/main.py:error_exit_code` builds a fake COMPACT outcome to look up an exit code.
- `compaction._note` rebuilds `GroupOutcome` by hand and drops `snapshot_id` and the file lists.
- `store/clock.py` puts the system clock and id source in the `store` package.

**L8. Web.**
- `web/src/data/parse.ts:77-78` formats with `toFixed` outside `format/format.ts`, and hard-codes "20 MB" beside `MAX_REPORT_BYTES`.
- `HeroView.tsx:22,119,243` and `MatrixView.tsx:37,127` derive data with `useMemo` in components, where CONTRIBUTING says to derive in selectors. This is a style deviation, not a `useEffect` violation.

**L9. Import contract gaps.** `bench` is outside `root_package`, so nothing constrains what it imports. No contract stops `core`, `store`, `iceberg` or `engine` from importing `tidewater.report`.

## Checked and found correct

- **Import contracts:** `uv run lint-imports` reports 4 contracts kept, 0 broken. `core` imports only PyIceberg model types and `pyarrow` as data types (ADR 0002) and performs no I/O.
- **Module state:** no module-level mutable state or hidden singletons in `src/` or `bench/` (grep for module-level containers, `global`, caches). The only cache is the schema validator in `report/validate.py`. The web `appStore` is the sanctioned store.
- **Excepts:** no bare `except`. Each broad handler is justified and either re-raises or records: `harness/world.py:610,655`, `iceberg/compat.py:654`, `iceberg/committer.py:287`, `stack/forward.py:332,341`.
- **Wall clock, uuid, random:** read only in `store/clock.py`; everything else takes `Clock` and `IdSource` (monotonic timers excepted, see L6).
- **Data path:** `iceberg/scan.py`, `engine/rolling.py` and `engine/compaction.py` use Arrow batches and compute. The `to_pylist` uses are on key lists, harness model bookkeeping, or the documented mismatch-only `_slow_diff`.
- **`engine/run.py`:** catches only `TidewaterError`, has no `finally`, and lets a crash abandon the run, as its docstring says.
- **`engine/deleter.py`:** the single delete site, in the order proof, permission, audit, delete.
- **`EngineConfig`:** every field is used; unknown and wrongly typed options are refused.
- **Web:**
  - One `useEffect` (`HeroCanvas.tsx:20`), with a reason comment, for the canvas, resize observer and listeners.
  - No class components, `innerHTML` or `dangerouslySetInnerHTML`.
  - The renderer is a plain class and state is read through `useStore`.
  - Number formatting is in `format/format.ts`, except L8.
- **jscpd:**
  - Run from `web/`: `npx jscpd --config ../.jscpd.json --min-tokens 35 --min-lines 4 --threshold 100 ../src ./src ../bench`. Result: 27 clones, 217 duplicated lines (0.90 percent), all Python; 0 clones in TypeScript and TSX.
  - Second run over `../tests ../bench ../tools` at 50 tokens and 5 lines: 26 clones, 1.42 percent, concentrated in the support files (L2).
  - The gate itself (60 tokens, 6 lines, `src` and `web/src`) is well under 3 percent.
- **Harness independence:** `harness/manifests.py` and the reference reader duplicate `iceberg` logic on purpose (ADR 0031). Not counted as duplication.

## Not reviewed

- Correctness of the commit protocol, validation rules and retention logic (`iceberg/committer.py`, `validation.py`, `snapshot_build.py`, `delete_index.py`, `engine/proof.py`, `audit.py`, `planner.py`) beyond structure.
- `iceberg/compat.py` private-API use and probes.
- `stack/` (proxy, forwarder, process supervision) beyond the two jscpd clones and the exception handlers.
- `harness/` invariants, scheduler, minimizer, soak and repro beyond the points above. That package is still changing in a worktree.
- `adapters/smoke.py`, `pyiceberg_engine.py`, `pyiceberg_driver.py`, `tools/`.
- Web view components in detail, CSS and Playwright tests.
- No test suite was run. Findings marked "from reading" were not run.
- Security: plan-file trust was not assessed. Note for that reviewer: `engine/apply.py:29` takes every safety knob except `allow_delete` from the plan file, including `grace_ms`, `unsafe_short_grace` and `max_delete_fraction`.

## Resolution

The text above is the review as received. The only characters changed are the scratch
directory of the review session, written here as `<scratch>`, because the repository's
text check rejects the original path.

Status values: fixed, partly fixed, not fixed, for the owner (the fix lies in a part of
the repository this fix pass does not own). "Covering test"
names a test that fails without the fix unless the row says otherwise.

| Finding | Status | Date | Covering test | What remains |
|---|---|---|---|---|
| H1 `older_than_ms` has two meanings | partly fixed; harness side for the owner | 2026-12-05 | `tests/engine/test_expiry.py::test_the_cutoff_is_an_age_or_a_timestamp_and_each_key_means_one_thing`, `::test_expiry_by_timestamp_removes_snapshots_through_the_engine`, `tests/adapters/test_engines.py::test_a_cutoff_given_twice_is_refused_without_running` | `harness/world.py` still turns its age into the deprecated `older_than_ms`, which the reference engine reads as an age. The harness must send `older_than_timestamp_ms` (or pass `older_than_age_ms` through) and `allow_delete`, and add the test the review asks for. ADR 0077. |
| M1 expiry cost prediction is fed the wrong quantities | fixed in code; evidence and one doc paragraph for the owner | 2026-12-05 | `tests/engine/test_expiry.py::test_the_plan_predicts_what_the_cleanup_reads_and_deletes` (prediction against the requests a run sends), `tests/engine/test_planner.py::test_plan_covers_every_operation_in_a_fixed_order` | `evidence/cost.json` was produced with the old numbers and must be regenerated. `docs/COST_MODEL.md` (the paragraph that says the planner's estimate lacks the HEAD requests) is stale after that. Planning an expiry now reads manifests. ADR 0078. |
| M2 `worst()` returns the best kind | fixed | 2026-12-05 | `tests/core/test_outcome.py::test_summary_kind_lets_any_failed_part_decide_by_severity`, `tests/engine/test_compaction.py::test_a_concurrent_position_delete_loses_only_its_group`, `::test_a_store_failure_while_writing_fails_the_group_and_cleans_up` | `worst` stays as a deprecated alias of the old behaviour because `tests/harness/engines.py` imports it; the owner can move that caller to `summary_kind`. ADR 0079. |
| M3 two cost models and two `CompactionShape` types | fixed | 2026-12-05 | `tests/engine/test_priced_cost.py::test_the_engine_has_no_shape_of_its_own`, `::test_the_default_predictor_is_the_same_model_without_prices`, `tests/meter/test_cost.py::test_without_a_price_table_the_same_model_counts_requests_and_gives_no_dollars`, `::test_the_list_page_size_is_the_counting_stores` | Nothing in the engine or the meter. ADR 0078. |
| M4 two reader implementations with different error contracts | partly fixed; harness side for the owner | 2026-12-05 | `tests/adapters/test_writers_readers.py::test_unsupported_reason` (new rows), `::test_a_missing_data_file_is_a_failed_read_not_a_raw_error`, `::test_duckdb_reader_reports_other_errors_as_failed_reads` | `ReadFailedError` is in `core/errors.py` and the `Reader` protocol names both errors. `harness/readers.py` still defines its own `ReadFailedError` and its own reader pair; the harness should import the core class (its panel then records adapter readers' failures) and the two pairs can become one. |
| M5 prediction error defined twice | for the owner |  |  | Web workstream (`web/src/format/format.ts`). The Python definition in `meter/cost.py` is unchanged. |
| M6 Zamboni exit 3 classification inverted | fixed | 2026-12-05 | `tests/adapters/test_engines.py::test_zamboni_classification` (five new exit 3 rows) | Nothing. ADR 0042, Update. The wording of `UnsupportedOperation` is tied to Zamboni 0.8.1. |
| M7 three parsers for `file:` locations | fixed | 2026-12-05 | `tests/iceberg/test_guard_with_stores.py::test_virtual_creation_time_is_found_under_every_spelling` and the property tests there | Nothing. ADR 0071. |
| M8 request fields accepted and silently ignored | fixed | 2026-12-05 | `tests/engine/test_engine.py::test_a_partition_filter_is_refused_where_it_cannot_be_honoured`, `tests/adapters/test_engines.py::test_option_keys_an_adapter_has_no_setting_for_are_named_in_the_reason`, `tests/adapters/test_iceberg_go.py::test_option_keys_without_a_flag_are_named_in_the_reason` | The adapters name ignored keys in the reason and still run; they do not refuse. The PyIceberg adapter refuses `dry_run`. |
| M9 `make check` cannot pass on `main` | handled apart |  |  | Outside this pass by the plan. |
| L1 adapter duplication | not fixed |  |  | A refactor of two working adapters with no behaviour change; not cheap to do safely in this pass. The shared option handling added here is in one module (`adapters/options.py`). |
| L2 test fixtures written twice | not fixed |  |  | Touches `bench/` and `harness/`, which this pass does not own, and the test supports of two packages. |
| L3 `World` is a god object | for the owner |  |  | Harness workstream. |
| L4 small helpers and constants repeated | partly fixed | 2026-12-05 | `tests/meter/test_cost.py::test_the_list_page_size_is_the_counting_stores` | Only the list page size has one home now. Canonical JSON, the gzip writer, `MIB` and the `"main"` literal are spread over `report/`, `bench/` and `harness/` as well. |
| L5 errors outside the hierarchy | partly fixed | 2026-12-05 | `tests/iceberg/test_catalog.py::test_commit_failed_exception_is_a_conflict_and_a_value_error_is_classified`, `::test_metadata_that_cannot_be_loaded_is_untrusted_metadata` | The catalog wrapper no longer re-raises a raw `ValueError`. The `ValueError`, `TypeError` and `AssertionError` in `core/fakes.py`, `adapters/writers.py`, `stack/config.py` and `harness/rng.py` are unchanged, and the wrapper does not map other library errors raised on load. |
| L6 monotonic time read directly | not fixed |  |  | Injecting a monotonic source into `CountingStore` changes its constructor, which `bench/` and `harness/` call. |
| L7 names and docstrings that mislead | partly fixed | 2026-12-05 |  | The `MaintenanceRequest` docstring no longer points at a file that does not exist. The other points are unchanged; `metadata_for_reachability` keeps its signature because the mutation patches target it. |
