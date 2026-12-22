# Final audit: SOLID and smells

Read-only review of `src/tidewater`, `bench`, `tools` and `web/src` at the commit of 2026-12-14. No
file other than this one was created or changed. Throwaway scripts and a scratch copy of
`src/` used for the import-contract probe are under `<scratch>/final-solid/`. No test suite
was run.

## Verdict

No high finding. The Python code passes its own gates for this lens with little suppressed:
no function above mccabe 10 except one that carries a `noqa`, no commented-out code, no TODO
or FIXME, two `type: ignore` (both with a code and a reason), no bare `except`, and no
module-level state that is written after import. `core` imports nothing that does I/O.

What is left falls in three groups:

- The gates are looser than the standard in three places: the import contracts do not
  enforce everything section 7 states, the argument limit is 8 where the standard is 5, and
  the web app has no complexity or length gate at all.
- The harness `World` is still a god object, now with a subclass that overrides 16 of its
  private methods and a helper module that reads 19 of its private attributes.
- About twenty functions in `src/` are called only by tests, and `docs/STATUS.md` lists
  fewer open findings of the earlier quality review than are open.

Counts: 0 high, 7 medium, 8 low.

## Findings

### Medium

**M1. `World` is a god object, extended by overriding its private methods.**
- Where: `src/tidewater/harness/world.py:245` (`World`), `src/tidewater/harness/engine_world.py:284`
  (`EngineWorld(World)`), `src/tidewater/harness/worldops.py`.
- What is wrong:
  - `World` has 56 methods in 678 lines. It builds the catalog, stores, writers and
    maintainers; dispatches every op kind; tracks runs and staged writes; builds playback
    frames; runs invariant checks. The earlier quality review (L3) counted about 45 methods.
  - `EngineWorld` subclasses it and overrides 19 methods, 16 of them private: `_abandon`,
    `_advance`, `_append`, `_arm`, `_check`, `_delete`, `_faults_fired`, `_finished`,
    `_fired_since`, `_launch`, `_lists_snapshots`, `_maintainer`, `_observe`, `_open`,
    `_settle`, `_upsert`, `_written_by`. The base class has no declared extension points, so
    any rename or reordering inside `World` can break the engine tier without a type error.
    CONTRIBUTING.md asks for composition over inheritance and no god objects.
  - `worldops.py` was split out of `World` but takes the whole `World` and reads its private
    attributes 19 times (`world._manifests`, `world._step_index`, `world._writers`,
    `world._raw_catalog`, `world._scan`, `world._resolve`). The file moved; the coupling did not.
  - `EngineWorld.__init__` sets fields before `super().__init__` and wraps it in
    `except BaseException` (line 308) because the base constructor calls the overridden `_open`.
- Why it matters: this is the class every conformance result passes through. A change to one
  tier is a change to both, and the two tiers cannot be tested apart.
- Fix: give `World` a small `Tier` protocol (open, launch a run, arm a fault, observe a run,
  settle, close) with a model-tier and an engine-tier implementation passed in; move run
  tracking and frame building into their own classes; give `worldops` functions the narrow
  collaborators they use (manifest store, writer, step counter) and not the `World`.
- Also: `docs/STATUS.md` ("Review findings left open") lists quality L1, L2 and L6 only. L3
  is recorded in `docs/reviews/quality.md` as "for the owner" and is still open.
- Verified: `<scratch>/final-solid/funclen.py` (class sizes), `more.py` (set of method names
  shared by the two classes), `grep -c "world\._" src/tidewater/harness/worldops.py` gives 19.

**M2. The import-linter contracts are weaker than section 7 in four ways.**
- Where: `pyproject.toml:95-128`.
- What is wrong, each point probed on a scratch copy of `src/` with one import added and
  `lint-imports` run against it (all four contracts stayed KEPT unless stated):
  1. `report` is in no layer and is not a forbidden target for `core`, `store`, `iceberg` or
     `engine`. `import tidewater.report.tables` in `engine/planner.py` and
     `import tidewater.report.build` in `store/local.py` both pass. The same import in
     `core/types.py` is caught, but only by accident: `meter` imports `core`, and the meter
     contract forbids `report` transitively. This is quality L9, which has no row in that
     review's resolution table.
  2. "core: no I/O" is not enforced. `import subprocess, socket, duckdb, boto3` in
     `core/errors.py` passes. Today `core` is clean (it imports only `pyarrow` and `pyiceberg`
     model types), by discipline and not by a gate.
  3. "`compat.py` is the only module allowed to touch PyIceberg private APIs" is not
     enforced. `from pyiceberg.table import _parquet_files_to_data_files` in
     `engine/planner.py` passes lint-imports. Today the only underscore import from PyIceberg
     is `iceberg/compat.py:62`.
  4. "nothing depends on `harness` and `adapters`": the fourth contract omits `tidewater.cli`
     from its sources, and the layers contract puts `harness` above `adapters`. `cli` imports
     `harness` 13 times and `harness` imports `adapters` 7 times. Both are needed (`tidewater
     check`) and `docs/ARCHITECTURE.md` describes them, but no ADR records the departure
     from the stated direction.
  - `bench` is outside `root_package`, so nothing constrains it (it imports eight packages).
- Why it matters: the contract is the only thing that keeps the direction once the people who
  know it move on. Points 1 to 3 are rules the documents state as enforced.
- Fix:
  - Add `tidewater.report` to the forbidden modules of the fourth contract's sources, or
    add a contract "only cli, harness and bench import report".
  - Set `include_external_packages = true` and add a forbidden contract for `tidewater.core`
    against `os`, `pathlib`, `subprocess`, `socket`, `http`, `urllib`, `sqlite3`, `boto3`,
    `duckdb`, `requests`, `sqlalchemy`.
  - Enforce point 3 with a ruff `flake8-tidy-imports` banned-api entry or a short check in
    `tools/` that fails on an underscore name imported from `pyiceberg` outside `compat.py`.
  - Use `root_packages = ["tidewater", "bench"]` and forbid `tidewater` from importing `bench`.
  - Record point 4 in an ADR.
- Verified: `uv run lint-imports` on the repository (4 kept, 128 files, 641 dependencies);
  the probes above; `<scratch>/final-solid/imports.py` for the real import graph.

**M3. The web app has no complexity or function-length gate, and five functions exceed 10.**
- Where: `web/eslint.config.js` (no `complexity`, `max-lines-per-function` or `max-params`
  rule). Python is gated at mccabe 10.
- Measured with the three rules added on the command line (tests excluded):
  - Complexity above 10: `PlaybackBody` 20 (`web/src/matrix/PlaybackPanel.tsx:86`),
    `quietStep` 14 (`web/src/format/narrate.ts:139`), `squarify` 14
    (`web/src/hero/layout.ts:42`), `action` 13 (`narrate.ts:159`), `reasonNote` 12
    (`narrate.ts:78`), `SidePanel` 11 (`web/src/hero/HeroView.tsx:305`).
  - Over 40 lines: 22 functions. The longest are `PlaybackBody` 129, `PaybackChart` 120
    (`web/src/cost/WhatIfPanel.tsx:40`), `MatrixTable` 106 (`web/src/matrix/MatrixView.tsx:77`),
    `WhatIfPanel` 93, `CostReady` 82 (`web/src/cost/CostView.tsx:216`), `HeroCanvas` 80 with a
    65-line effect body (`web/src/hero/HeroCanvas.tsx:12,20`).
  - No function has more than 5 parameters.
- Why it matters: "SOLID in the idiom of each language" is held to a number on one side of
  the repository only. `PlaybackBody` mixes selection of the frame, narration, the violation
  panel and the layout in one component.
- Fix: add `complexity: ["error", 10]` to the ESLint config; split `PlaybackBody` into the
  frame header, the step narration and the detail panels; move the branches of `quietStep`,
  `action` and `reasonNote` into lookup tables keyed by op and outcome. A line limit for JSX
  is a judgment call; 80 would catch the six worst.
- Verified: `npx --no-install eslint src --ignore-pattern '**/*.test.*' --rule
  '{"complexity":["warn",10],"max-lines-per-function":["warn",{"max":40,"skipBlankLines":true,"skipComments":true}],"max-params":["warn",5]}'`
  run in `web/`.

**M4. The argument limit is gated at 8, and 26 functions take more than 5.**
- Where: `pyproject.toml:55-56` (`max-args = 8`); three `noqa: PLR0913` on top of that.
- Worst cases:
  - `src/tidewater/harness/ops.py:225` `arm`: 13 parameters.
  - `src/tidewater/iceberg/datafile.py:80` `write_data_file`: 11, with the reason "signature
    fixed by the workstream contract". The workstreams are merged; the reason no longer
    holds. Its siblings `write_equality_delete_file` (line 185, 7) and
    `write_position_delete_file` (line 137, 6) repeat the same leading group
    `store, path, schema, spec_id, partition, partition_path`.
  - `bench/costdoc.py:43` `operation_entry`: 9.
  - `src/tidewater/harness/documents.py:78,123,51` `cell`, `soak_document`,
    `scenario_document`: 8, 8, 7. `src/tidewater/iceberg/committer.py:205` and
    `src/tidewater/iceberg/compat.py:397`: 8 each. `src/tidewater/iceberg/scan.py:208`
    `read_data_file`: 7.
- Why it matters: `spec_id`, `partition` and `partition_path` travel together through three
  writers and the rolling writer as loose primitives; callers can pass a partition tuple
  with the path of another.
- Fix: a frozen `FileTarget(path, spec_id, partition, partition_path)` in `core/types.py`
  for the three writers; a `FaultSpec` dataclass for `arm` (its body already assembles a
  dict of the same fields); dataclasses for the published entries in place of one keyword
  per field. Then lower `max-args` to 5 and delete the three `noqa`.
- Verified: `uv run ruff check --select PLR0913 --config 'lint.pylint.max-args=5' src bench
  tools --statistics` reports 26; `funclen.py` gives the per-function counts.

**M5. About twenty functions in `src/` are reachable only from tests, and two from nowhere.**
- vulture at 80 percent confidence reports six items, all false positives: parameter names
  fixed by a protocol or a base class (`adapters/duck.py:30,32`, `cli/common.py:17`,
  `stack/stack.py:116`, `store/fileio.py:164`). At 60 percent it reports 109; each function
  and method among them was then searched for by name in `src`, `bench`, `tools`,
  `harness/mutants`, the Makefile and `tests`.
- No reference at all outside the definition:
  - `src/tidewater/harness/readers.py:294` `default_readers`.
  - `src/tidewater/harness/manifests.py:168` `ManifestStore.forget`.
- Referenced by tests only:
  - `src/tidewater/core/outcome.py:128` `worst`. ADR 0079 kept it as a deprecated alias
    because `tests/harness/engines.py` imported it. That import is gone; the only caller is
    its own test in `tests/core/test_outcome.py`. Its docstring still calls it the deprecated
    name of the behaviour that let a partly failed run exit 0.
  - `src/tidewater/adapters/pyiceberg_engine.py:62` `ensure_environment`. The error at line
    164 tells the user to "run ensure_environment", but no command, Makefile target or tool
    calls it.
  - `src/tidewater/meter/cost.py:178` `predict_query_ms`; `src/tidewater/meter/meter.py:217-223`
    `totals_by_operation`, `totals_by_stage`, `totals_by_store_op`.
  - `src/tidewater/iceberg/scan.py:256` `read_view`; `src/tidewater/core/types.py:86` `is_delete`.
  - `src/tidewater/report/tables.py:456` `is_current`.
  - `src/tidewater/harness/ops.py:92,96` `dump_ops`, `load_ops`;
    `src/tidewater/harness/repro.py:125` `reproduces`; `src/tidewater/harness/world.py:408,925`
    `request_totals`, `head_of`; `src/tidewater/harness/canonical.py:54` `version_id`;
    `src/tidewater/harness/checker.py:86` `reader_names`; `src/tidewater/harness/faults.py:116`
    `disarm`.
  - `src/tidewater/stack/catalog_proxy.py:197` `clear_faults`; `src/tidewater/stack/config.py:176`
    `forget_ports`; `src/tidewater/store/decorators.py:33` `set_created`;
    `src/tidewater/adapters/config.py:88` `redacted`.
- Why it matters: these count toward the coverage figure while covering nothing a user can
  reach, and each is an API a maintainer must keep working. `worst` is the one with a known
  wrong meaning.
- Fix: delete the two unreferenced ones and `worst` with its test. For the rest, delete or
  move to `tests/` support, except where a command should exist (`ensure_environment`: add
  it to `tidewater doctor` or a Makefile target, or change the message). Add vulture with a
  whitelist to `make lint` so the list cannot grow.
- Verified: `uv run --with vulture vulture src bench --min-confidence 80` and `60`; a `grep
  -rnw` loop per name over the paths above.

**M6. `Any` crosses package boundaries where a type exists or could.**
- Where and what:
  - `src/tidewater/harness/world.py:862` and `src/tidewater/harness/engine_world.py:640`:
    `_finished(self, run, outcome: Any, effect)`. The value is always a `core.outcome.Outcome`
    (it comes from `MaintenanceRun.outcome()` and is handed to `i8_honest_outcome(step,
    outcome: Outcome, ...)`). With `Any`, mypy checks none of `outcome.kind`,
    `outcome.reason`, `outcome.files_deleted` in that method.
  - Published documents are `dict[str, Any]` from the function that builds them to the file:
    `harness/documents.py` (6 functions), `harness/mutants.py` (12), `harness/check.py` (5),
    `harness/engine_check.py` (4), `bench/evidence.py` (5), `cli/published.py:17`. 93
    functions in `src` and `bench` return a type that contains `Any`. The web side has types
    generated from `report/schema.json`; the Python side that produces the same documents has
    none, so a misspelt key is found only when the schema validator runs on the output.
  - `Op` (`harness/ops.py:77`) is `kind: str` plus `args: dict[str, Any]`; every handler in
    `world.py` takes `args: Mapping[str, Any]` and does `int(args["run"])` style reads. ADR
    0033 wants ops to be JSON; that fixes the stored form, not the in-memory one.
  - ruff `ANN401` (not selected in the gate) reports 29 parameters typed `Any`. The ones for
    untyped libraries (`duckdb` connections, the boto3 client, fastavro values) are at a real
    boundary and are fine.
- Fix: type `outcome` as `Outcome` (a two-line change). Generate `TypedDict`s from
  `report/schema.json` for Python as is done for TypeScript, and return them from the
  document builders. Give each op kind a frozen dataclass with `to_json` and `from_json`,
  keeping the JSON form of ADR 0033.
- Verified: `uv run ruff check --select ANN401 src bench tools`; `more.py` (count of return
  annotations containing `Any`); reading the two `_finished` methods and their callers.

**M7. `cli` holds logic, and its checksum parser drops malformed lines without a word.**
- Where: `src/tidewater/cli/checksums.py` (103 lines), `src/tidewater/cli/soak.py:36-87`,
  `src/tidewater/cli/check.py:108-167`.
- What is wrong:
  - Section 7 and `docs/ARCHITECTURE.md` say `cli` is argument parsing and wiring only.
    `checksums.py` parses a file format, hashes files, searches directories and decides a
    status. `soak.py` splits a step budget over workers, runs a process pool and merges the
    results into the published document (`merged_document`). `check.py` holds the exit-code
    policy for the engine tier (`engine_exit_code`).
  - `parse_checksums` (line 46) skips any line whose first field is not 64 hex digits. A
    recorded archive whose hash was mistyped or truncated disappears from the report:
    `tidewater doctor` prints nothing for it, not "not checked". The module docstring says
    reporting "ok" without evidence would be a claim without evidence; saying nothing has
    the same effect on a reader who counts lines.
- Verified: `parse_checksums` called on three lines (one valid, one with a 63-digit hash,
  one short) returns one `Recorded`; the other two leave no trace.
- Fix: return a `Checked(name, "not checked", "line N is not a SHA-256 entry")` for every
  non-comment line that fails to parse. Move `checksums.py` beside the stack configuration
  that owns the downloads (`stack/`), the worker split and merge into `harness/soak.py`, and
  `engine_exit_code` into `harness/engine_check.py`; `cli` then calls and prints.

### Low

**L1. Fourteen Python functions are longer than 40 lines.**
- Counting signature and docstring: `harness/machine.py:67` `build_machine` 113;
  `harness/world.py:248` `World.__init__` 67; `harness/engine_world.py:323` `_open` 56;
  `engine/compaction.py:247` `_write` 51; `harness/ops.py:225` `arm` 51;
  `harness/mutants.py:532` `markdown` 50; `adapters/sandbox.py:65` `run_sandboxed` 50;
  `harness/invariants.py:518` `i8_honest_outcome` 49; `iceberg/datafile.py:137,185,80` 46, 42,
  41; `iceberg/scan.py:208` 46; `engine/proof.py:144` `prove` 44; `stack/stack.py:278`
  `create_warehouse` 43. Seven remain over 40 when the docstring is not counted. `bench` and
  `tools` have none.
- `build_machine` carries `noqa: C901`; without it ruff measures complexity 19. The cause is
  a class defined inside a function so that Hypothesis rules can close over four arguments.
- Fix: define `HarnessMachine` at module level with the four values as class attributes set
  by a three-line factory (`type(...)` or a subclass); split `World.__init__` and `_open`
  with M1; the writers shrink with M4.
- Verified: `funclen.py`; `uv run ruff check --select C901 --ignore-noqa
  src/tidewater/harness/machine.py`. The highest unsuppressed complexity is 9 (`prove`).

**L2. Boolean flag parameters.**
- Where: `src/tidewater/harness/check.py:243` `run_check(..., tier: str = ..., faults: bool =
  False, *, options)`: a positional flag with a default beside a string-typed tier;
  `src/tidewater/store/s3.py:77`; `src/tidewater/adapters/smoke.py:99` `_require(condition,
  message)`; `src/tidewater/harness/machine.py:102,160` (Hypothesis draws, acceptable).
  `src/tidewater/store/fileio.py:127,149,198` are fixed by PyIceberg's `FileIO` signatures.
- The gate selects only `FBT003`, so definitions are not checked.
- Fix: make `faults` keyword-only or a field of `CheckOptions`; make the `s3.py` flag
  keyword-only; select `FBT001` and `FBT002` with a per-file ignore for `store/fileio.py`.
- Verified: `uv run ruff check --select FBT001,FBT002 src bench tools` (8 and 5 hits).

**L3. States carried as bare strings where an enum exists or is one line away.**
- Where: `tier: str` checked at run time (`harness/check.py:90,242`,
  `harness/documents.py:33,58,84`); `status: str` (`cli/checksums.py:38`,
  `harness/engine_check.py:99,143`, `harness/mutants.py:405`); `outcome: str` in
  `harness/world.py:854,889`, `harness/worldops.py:180,187` and `harness/timeline.py:31`
  although `OutcomeKind` is in `core`; `lane`, `via`, `relation`, `variant` in
  `harness/ops.py` and `harness/worldops.py`. 42 annotated parameters or fields of this kind
  in `src`.
- `src/tidewater/harness/engine_world.py:633` `_lists_snapshots` decides a capability by
  `engine.name == TIDEWATER`; a second engine with the capability needs an edit there.
- Fix: `StrEnum`s for tier, status and lane (the JSON form does not change); pass
  `OutcomeKind` and convert at the document boundary; make "lists snapshots" a declared
  capability of the engine handle.
- Verified: grep for the annotations; reading.

**L4. "Step a run to its end" is written three times.**
- Where: `src/tidewater/engine/run.py:78` `drive`, `src/tidewater/harness/engine_world.py:243`
  `run_to_end`, `bench/engines.py:327` `drive_engine`, with the same `while run.step() is not
  None: pass` body. `drive` is typed to `PhasedRun`, so callers holding a `MaintenanceRun`
  cannot use it. Quality L7 noted this; it is unchanged and too short for jscpd to see.
- Fix: one `drive(run: MaintenanceRun) -> Outcome` beside the protocol in `core`.
- Verified: reading the three sites.

**L5. Module-level lookup tables declared as mutable `dict` or `set`.**
- Where: `stack/proxy.py:59,127`, `stack/catalog_proxy.py:51`, `harness/engine_check.py:60,70`,
  `engine/run.py:25`, `report/validate.py:37`, `core/outcome.py:31`, `core/invariants.py:20`,
  `iceberg/compat.py:89,90,196`. Others in the same packages are `Mapping` or
  `MappingProxyType` (`harness/scenarios.py:55`).
- None is written after import (grep for item assignment and mutating calls on each name
  found nothing), so this is a typing gap, not shared state. `INVARIANT_TITLES` is public.
- Fix: annotate as `Mapping[...]` or `Final`, as the neighbours do.

**L6. `core/fakes.py` supplies production collaborators.**
- Where: `NullMeter` in `src/tidewater/cli/wiring.py:91` and `src/tidewater/cli/stack.py:22`;
  `InMemoryStore` in `src/tidewater/iceberg/compat.py:73`. Quality L7 noted the first; it is
  unchanged.
- Why it matters: a reader of `wiring.py` sees the real command line built from a module
  named for test doubles, and cannot tell whether running unmetered is intended.
- Fix: move `NullMeter` to `meter/` (or `core/protocols.py` as the null object of `Meter`)
  and keep `fakes.py` for tests.
- Verified: grep for imports of `tidewater.core.fakes` outside tests.

**L7. `docs/STATUS.md` lists fewer open quality findings than are open.**
- The table "Review findings left open" names quality L1, L2 and L6. Still open by the
  review's own resolution table or by inspection today:
  - L3 (`World`, see M1).
  - L4 (canonical JSON, the gzip writer, `MIB` and the `"main"` literal; recorded "partly
    fixed").
  - L5: `ValueError` at `adapters/writers.py:37,140` and `core/fakes.py:28`, `TypeError` at
    `stack/config.py:127`, `AssertionError` at `harness/rng.py:64`.
  - L7: `orphans.py:69-75` still takes a parameter only to `del` it; `cli/main.py:36` still
    builds a COMPACT outcome to look up an exit code.
  - L8 and L9 have no row in the resolution table at all (see L8 below and M2).
- Fix: add the rows, with the reason each stays open.
- Verified: reading `docs/reviews/quality.md` against the code at the lines given.

**L8. Derived data is computed with `useMemo` inside components.**
- Where: `web/src/hero/HeroView.tsx:27,101,242,422,423,424`, `web/src/matrix/MatrixView.tsx:219`.
  CONTRIBUTING.md says to derive in selectors. Three of the six in `HeroView` wrap one
  `some`, `map` or function call over the frames of one scenario. Quality L8 raised this; it
  has no resolution.
- Fix: move the derivations to selectors over the store (memoized once per scenario there),
  or compute the cheap ones inline without a hook.
- Verified: grep for hook calls in `web/src` outside tests. The other hooks are `useId` (6),
  one `useSyncExternalStore` in the store, and one `useEffect` with its reason comment.

## Not verified

- Whether any of the test-only functions in M5 is called from the injected-bug patches in a
  way a name search misses (the patches were searched by name only).
- Whether `EngineWorld` behaves wrongly today because of the override coupling in M1. The
  finding is structural; no failing case was looked for.
- Duplication percentage. jscpd was not run in this review; the earlier figure (0.90 percent
  at a lowered threshold) is taken from `docs/reviews/quality.md`.

## What is in good shape

- **Complexity in Python.** No function above 10 apart from the suppressed `build_machine`;
  the highest is 9. At a limit of 8 only `prove` would fail.
- **Suppressions.** 25 `noqa` in `src`, `bench` and `tools`, all but one with a reason on the line
  (`harness/readers.py:238` has none);
  two `type: ignore`, each with a code and a reason.
- **Exceptions.** No bare `except`. The broad handlers either re-raise
  (`stack/forward.py:332,341`, `harness/engine_world.py:308`), convert to
  `AmbiguousCommitError` under ADR 0070 (`iceberg/committer.py:247,298,336`), or record what
  a third party raised (`harness/world.py:713,788`, `harness/engine_world.py:175,219`,
  `iceberg/compat.py:691`). `ValueError` and `KeyError` raised inside `iceberg/avro_limits.py`
  and `iceberg/delete_index.py` are converted to `UntrustedMetadataError` in the same module.
- **No commented-out code and no TODO, FIXME, XXX or HACK** in `src`, `bench`, `tools`,
  `web/src`, `web/e2e` or the Makefile (ruff `ERA` is in the gate and passes; grep).
- **Module state.** No `global`, no module-level container written after import, one
  `functools.cache` (the schema validator in `report/validate.py`).
- **Import direction as it stands.** The real graph matches the documented one: `core`
  imports no sibling; `store` imports `core`; `iceberg` imports `core` and `store`; `meter`
  imports `core` and `store`; `engine` imports `core`, `store`, `meter`, `iceberg`; `report`
  imports `core` only. The only underscore name imported from PyIceberg is in `compat.py`.
- **Earlier fixes confirmed in place.** One cost vocabulary (`engine/cost.py` re-exports the
  meter's shapes); `summary_kind` in `core/outcome.py`; `ReadFailedError` in `core/errors.py`
  and imported by both reader modules; the harness sends `older_than_age_ms` and
  `allow_delete` for expiry (`harness/scenarios.py:56`, `machine.py:131`, `scheduler.py:162`,
  `directed.py:71`).
- **Web.** No `any`, no `@ts-ignore`; one `as unknown as` at the validated parse boundary
  (`web/src/data/parse.ts:90`); one `eslint-disable` in a test; no module-level `let`.
- **`bench` and `tools`.** No function over 40 lines, no complexity finding.

## Not examined

- Correctness of the commit protocol, validation, retention, the deletion proof and the
  cost arithmetic. This review looked at structure only.
- Tests (`tests/`, `web/src/**/*.test.*`, `web/e2e`) for length, duplication or smells.
- Duplication (jscpd) and coverage: other lenses.
- Performance, request counts and hook necessity beyond L8: other lenses.
- `tools/` and the Makefile beyond the lint results; CSS; the generated TypeScript types;
  the patches under `harness/mutants/`.
- The adapter duplication (quality L1), the test fixtures (L2) and the direct monotonic
  timer reads (L6) are recorded as open in `docs/STATUS.md` and were not re-filed. The timer
  reads are still present in 11 files.
