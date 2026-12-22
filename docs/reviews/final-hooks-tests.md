# Final audit: React hooks and test quality

Lens 4 of the final audit. Read-only review of `web/src`, `tests/`, `web/src/**/*.test.*`,
`src/tidewater/harness/invariants.py` and `harness/mutants/` at the commit of 2026-12-14.

## Verdict

Hooks: the web app keeps to its own rule better than most. There is no `useState`, no
`useCallback`, no `useReducer`, one `useEffect` (renderer lifecycle, with its reason comment)
and one `useRef` (the canvas). The one deviation is eight `useMemo` calls that derive data
inside components; the quality review recorded them as L8 and its resolution table has no row
for them. Nothing in ESLint enforces the hook policy.

Tests: the unit tests kill every mutant patch, and most by several tests. Three things do not
hold up. One test of the fast gate fails today, because a harness writer stamps snapshots with
the wall clock and the wall clock has passed the simulated clock; three sibling tests pass
without exercising their subject for the same reason. Invariant I7 is never demanded from the
world by any test of the fast gate, and four of its checks fire in no test. Three mutants
(B11, B16, S01) are killed by one test each.

Counts: 1 high, 5 medium, 7 low.

How this was measured. The package, tests and patches were copied to a scratch directory
(`<scratch>`), and every run used that copy with the repository's virtual environment, with
bytecode writing off. Nothing was run in the repository except one unmodified test (H1). Per
test coverage contexts (`dynamic_context = test_function`) were recorded once for
`tests/harness` and once for `tests/iceberg tests/engine tests/store tests/core`; they say
which tests execute a given line. The machine was shared and slow, so mutant runs were limited
to the tests that execute the changed lines, or to the test files of the patched module.

## Hook inventory

Every hook call in `web/src` outside test files and `web/src/testing/`. `useController` and
`useStore` are the project's two custom hooks (`app/controller.ts:216`, `state/store.ts:118`).

| File (under `web/src/`) | Line | Hook | Purpose | Allowed or finding |
|---|---|---|---|---|
| `App.tsx` | 23 | `useController` | FilePicker: hands a chosen file to the controller | allowed (context read of the action object, no state) |
| `App.tsx` | 43 | `useController` | UserBanner: action to drop the user's report | allowed (context read) |
| `App.tsx` | 44 | `useStore` | UserBanner: file name of the user's report | allowed |
| `App.tsx` | 69 | `useController` | DropError: action to dismiss the error | allowed (context read) |
| `App.tsx` | 70 | `useStore` | DropError: the error text | allowed |
| `App.tsx` | 71 | `useStore` | DropError: whether a user report is loaded (inline copy of `isUserReport`) | allowed; see L1 |
| `App.tsx` | 107 | `useController` | App: view switch and theme actions | allowed (context read) |
| `App.tsx` | 108 | `useStore` | App: current view | allowed |
| `App.tsx` | 109 | `useStore` | App: theme | allowed |
| `App.tsx` | 110 | `useStore` | App: whether a drop failed | allowed |
| `shell/EvidenceStrip.tsx` | 142 | `useStore` | Tiles: the active dataset | allowed |
| `shell/EvidenceStrip.tsx` | 189 | `useStore` | EvidenceStrip: the summary resource | allowed |
| `shell/EvidenceStrip.tsx` | 190 | `useStore` | EvidenceStrip: whether a user report is loaded (inline copy) | allowed; see L1 |
| `shell/ResourceGate.tsx` | 18 | `useStore` | ResourceGate: `isUserReport` | allowed |
| `shell/ResourceGate.tsx` | 19 | `useController` | ResourceGate: retry action | allowed (context read) |
| `shell/ResourceGate.tsx` | 90 | `useStore` | SectionStatus: `isUserReport` | allowed |
| `teeth/TeethView.tsx` | 354 | `useStore` | TeethView: mutants resource | allowed |
| `teeth/TeethView.tsx` | 355 | `useStore` | TeethView: soak resource | allowed |
| `teeth/TeethView.tsx` | 356 | `useStore` | TeethView: whether a user report is loaded (inline copy) | allowed; see L1 |
| `cost/CostView.tsx` | 217 | `useController` | CostReady: cost view actions | allowed (context read) |
| `cost/CostView.tsx` | 218 | `useStore` | CostReady: cost view state | allowed |
| `cost/CostView.tsx` | 300 | `useStore` | CostView: cost resource | allowed |
| `cost/CostView.tsx` | 301 | `useStore` | CostView: benchmarks resource | allowed |
| `cost/CostView.tsx` | 303 | `useStore` | CostView: whether a user report is loaded (inline copy) | allowed; see L1 |
| `cost/WhatIfPanel.tsx` | 45 | `useId` | PaybackChart: id that ties the chart to its label box | not one of the five kinds; no finding |
| `cost/WhatIfPanel.tsx` | 249 | `useController` | WhatIfPanel: what-if actions | allowed (context read) |
| `cost/WhatIfPanel.tsx` | 250 | `useId` | WhatIfPanel: id for label and select | not one of the five kinds; no finding |
| `cost/WhatIfPanel.tsx` | 251 | `useStore` | WhatIfPanel: cost view state | allowed |
| `state/store.ts` | 119 | `useContext` | inside `useStore`: the store supplied by the provider | allowed (part of the single store hook) |
| `state/store.ts` | 121 | `useSyncExternalStore` | inside `useStore`: the subscription itself | allowed (part of the single store hook) |
| `matrix/MatrixView.tsx` | 27 | `useController` | CellButton: open a cell | allowed (context read) |
| `matrix/MatrixView.tsx` | 78 | `useStore` | MatrixTable: the open cell | allowed |
| `matrix/MatrixView.tsx` | 80 | `useMemo` | MatrixTable: column definitions built from the matrix and the open cell | finding M2 |
| `matrix/MatrixView.tsx` | 186 | `useController` | PlaybackList: open a playback | allowed (context read) |
| `matrix/MatrixView.tsx` | 210 | `useStore` | OpenPlayback: the open cell | allowed |
| `matrix/MatrixView.tsx` | 216 | `useStore` | MatrixView: matrix resource | allowed |
| `matrix/MatrixView.tsx` | 217 | `useStore` | MatrixView: playback resources | allowed |
| `matrix/MatrixView.tsx` | 218 | `useStore` | MatrixView: whether a user report is loaded (inline copy) | allowed; see L1 |
| `matrix/MatrixView.tsx` | 219 | `useMemo` | MatrixView: the ready playbacks, flattened | finding M2 |
| `hero/HeroCanvas.tsx` | 13 | `useRef` | HeroCanvas: the canvas node | allowed (DOM ref) |
| `hero/HeroCanvas.tsx` | 14 | `useContext` | HeroCanvas: the store object, so the effect can subscribe and read snapshots while drawing | allowed (feeds the renderer subscription); see L2 |
| `hero/HeroCanvas.tsx` | 15 | `useController` | HeroCanvas: hover and focus actions for the pointer listeners | allowed (context read) |
| `hero/HeroCanvas.tsx` | 16 | `useStore` | HeroCanvas: current frame, for the aria-label | allowed |
| `hero/HeroCanvas.tsx` | 17 | `useStore` | HeroCanvas: frame index, for the aria-label | allowed |
| `hero/HeroCanvas.tsx` | 20 | `useEffect` | HeroCanvas: renderer lifecycle, ResizeObserver, store subscription, pointer listeners; has the reason comment | allowed (outside React) |
| `matrix/PlaybackPanel.tsx` | 88 | `useController` | PlaybackBody: step selection | allowed (context read) |
| `matrix/PlaybackPanel.tsx` | 89 | `useStore` | PlaybackBody: `playbackStepIndex` | allowed |
| `matrix/PlaybackPanel.tsx` | 369 | `useController` | PlaybackPanel: close action | allowed (context read) |
| `matrix/PlaybackPanel.tsx` | 370 | `useStore` | PlaybackPanel: `openCell` | allowed |
| `matrix/PlaybackPanel.tsx` | 371 | `useStore` | PlaybackPanel: `openPlayback` | allowed |
| `app/controller.ts` | 217 | `useContext` | inside `useController`: the controller supplied by the provider | allowed (context read, no state) |
| `hero/HeroView.tsx` | 18 | `useController` | ScenarioPicker: select a scenario | allowed (context read) |
| `hero/HeroView.tsx` | 19 | `useId` | ScenarioPicker: id for label and select | not one of the five kinds; no finding |
| `hero/HeroView.tsx` | 20 | `useStore` | ScenarioPicker: selected scenario name | allowed |
| `hero/HeroView.tsx` | 21 | `useStore` | ScenarioPicker: matrix resource | allowed |
| `hero/HeroView.tsx` | 22 | `useStore` | ScenarioPicker: loaded scenarios | allowed |
| `hero/HeroView.tsx` | 23 | `useStore` | ScenarioPicker: whether a user report is loaded (inline copy) | allowed; see L1 |
| `hero/HeroView.tsx` | 24 | `useStore` | ScenarioPicker: `heroResource` | allowed |
| `hero/HeroView.tsx` | 27 | `useMemo` | ScenarioPicker: the list of scenario names for the select | finding M2 |
| `hero/HeroView.tsx` | 67 | `useController` | PartitionLabels: set the highlighted partition | allowed (context read) |
| `hero/HeroView.tsx` | 68 | `useStore` | PartitionLabels: `heroFocus` | allowed |
| `hero/HeroView.tsx` | 101 | `useMemo` | Scale: `scaleBytes(scenario)` | finding M2 |
| `hero/HeroView.tsx` | 181 | `useStore` | HoverDetails: hovered file | allowed |
| `hero/HeroView.tsx` | 242 | `useMemo` | Sparkline: polyline points and peak from all frames | finding M2 |
| `hero/HeroView.tsx` | 306 | `useStore` | SidePanel: frame index | allowed |
| `hero/HeroView.tsx` | 307 | `useStore` | SidePanel: `heroFocus` | allowed |
| `hero/HeroView.tsx` | 356 | `useController` | Controls: play, step, seek | allowed (context read) |
| `hero/HeroView.tsx` | 357 | `useStore` | Controls: frame index | allowed |
| `hero/HeroView.tsx` | 358 | `useStore` | Controls: playing flag | allowed |
| `hero/HeroView.tsx` | 410 | `useStore` | Narration: playing flag | allowed |
| `hero/HeroView.tsx` | 420 | `useStore` | HeroReady: `heroFrame` | allowed |
| `hero/HeroView.tsx` | 421 | `useStore` | HeroReady: frame index | allowed |
| `hero/HeroView.tsx` | 422 | `useMemo` | HeroReady: whether any frame is a maintenance step | finding M2 |
| `hero/HeroView.tsx` | 423 | `useMemo` | HeroReady: largest number of partitions in any frame | finding M2 |
| `hero/HeroView.tsx` | 424 | `useMemo` | HeroReady: `changedPartitions(scenario, index)` | finding M2 |
| `hero/HeroView.tsx` | 467 | `useStore` | HeroView: `heroResource` | allowed |
| `design/components.tsx` | 75 | `useId` | Slider: id for label and input | not one of the five kinds; no finding |
| `design/components.tsx` | 198 | `useId` | Tooltip: id for aria-describedby | not one of the five kinds; no finding |
| `design/components.tsx` | 248 | `useId` | DataTable: id of the caption paragraph | not one of the five kinds; no finding |

Totals: 79 calls. `useStore` 44, `useController` 15, `useMemo` 8, `useId` 6, `useContext` 3,
`useEffect` 1, `useRef` 1, `useSyncExternalStore` 1, `useState` 0, `useCallback` 0,
`useReducer` 0, `useLayoutEffect` 0. Findings: the 8 `useMemo` calls. `useId` and the three
`useContext` reads are not among the five kinds the lens names and hold no state; they are
listed for completeness.

Method: `grep -rnE "use(State|Effect|Memo|Callback|Ref|Reducer|LayoutEffect|Context|Id|SyncExternalStore)\b" web/src`
and a second pass for any `use[A-Z]` call, then each site read.

## Findings

### H1. A test of the fast gate fails, and three more pass without testing anything, because a harness writer uses the wall clock

Where: `src/tidewater/harness/testwriter.py:121-145` (`commit_reference`) and `:147-153`
(`append_pyiceberg`, reached from `src/tidewater/harness/world.py:530`);
`src/tidewater/core/fakes.py:17` (the simulated clock starts at 1796342400000, which is
2026-12-04T00:00:00Z); `src/tidewater/harness/worldops.py:390-422` (`hostile`);
`tests/harness/test_worldops.py:356-383`.

What: both writer methods commit through PyIceberg's own snapshot producer, which stamps the
snapshot with the real time of day. Every other snapshot in a world carries the simulated time.
The hostile snapshot of `ops.hostile(...)` is therefore dated "now" on the wall clock. The
tests then advance the simulated clock by five days, to 2026-12-09, and ask for an expiry of
everything older than that. From 2026-12-09 on the real calendar the hostile snapshot is newer
than the simulated present and is never expired.

Consequences (1 to 3 measured, 4 from reading):

1. `tests/harness/test_worldops.py::TestMisleadingPaths::test_a_file_outside_the_table_must_not_be_deleted`
   fails at HEAD. It is part of `make test-py`, so `make check-fast` cannot pass, while
   `docs/STATUS.md:11` records it as pass. The coverage file of the last gate run
   (`out/coverage-py.json`, 2026-12-14 14:38) already lists `worldops.py` lines 445 and 446, the
   body of the violation this test expects, as never executed.
2. The three rows of `test_an_unreferenced_snapshot_names_a_live_file_under_another_spelling`
   (`test_worldops.py:356-378`) pass vacuously. They assert that an expiry of the crafted
   snapshot deletes no live file, and the expiry never selects the crafted snapshot. An engine
   that deleted through the alias would pass them today.
3. The check `worldops.outside_deletes` (I4, "existing file(s) outside the table location were
   deleted", `worldops.py:434-446`) fires in no test.
4. `via="pyiceberg"` appends in the model tier go through the same producer, so they carry
   wall clock timestamps too and what an expiry by age removes depends on the day the harness
   runs. CONTRIBUTING.md calls
   nondeterminism in the model tier a bug.

Why it matters: the gate is red on a clean checkout, the published statement that it passes
is stale, and the tests that guard the path-alias defects (security review H3, mutants B21 and
B21+S01) have stopped guarding them without any signal.

Fix: give snapshots written through PyIceberg the simulated time. The narrowest change is in
`TestWriter`: build the snapshot as now, and before the catalog commit replace
`timestamp_ms` of the added snapshot with `clock.now_ms()` (a wrapper in `iceberg/compat.py`,
since it touches the producer's updates), or commit the crafted file reference through a
harness helper that takes the timestamp as an argument. Then add two guards so this cannot
come back silently: in the three alias tests assert
`world.state().metadata.snapshot_by_id(crafted_id) is None` after the expiry, and add a world
test that every snapshot timestamp is at most `world.clock.now_ms()` after one operation of
each writer path.

Verified:

- In the repository, unmodified:
  `.venv/bin/python -m pytest "tests/harness/test_worldops.py::TestMisleadingPaths::test_a_file_outside_the_table_must_not_be_deleted" --no-cov -q`
  gives 1 failed (`test_worldops.py:383: assert False`).
- A script that builds the same world prints the snapshot timestamps: four at 1796342400000
  to 1796342400003, the hostile one at 1797263924470 (2026-12-14, the time of the run), with
  the simulated clock at 1796774400000.
- The same script with `time.time` replaced by a clock that starts at 2026-12-05: the crafted
  snapshot is removed by the expiry and the violation "I4: 1 existing file(s) outside the
  table location were deleted" appears. With the real clock: the crafted snapshot is still in
  the metadata after the expiry, for the test engine (`outside`) and for the reference engine
  (`trailing-slash`), and there is no violation.

### M1. Invariant I7 is not demanded from the world by any fast-gate test, and four of its checks fire in no test

Where: `src/tidewater/harness/checker.py:210-211` (the only call of `i7_metadata_validity`),
`src/tidewater/harness/invariants.py:302-322` (`sequence_problems`), `:367-380`
(`_entry_problems`), `:421-436` (`summary_problems`), `tests/harness/test_invariants.py:247-281`
and `:311-313`, `tests/harness/test_scenarios.py:19-30` (`EXPECTED_FAILURES`).

What:

- No row of `EXPECTED_FAILURES` expects I7, and no other test asserts an I7 violation that came
  out of `World`. The only assertion on an I7 violation object is
  `test_i7_fires_on_a_wrong_summary_count`, which calls the function directly with a doctored
  `SnapshotFiles`.
- Checks that fire in no test (coverage contexts, and the repository's own
  `out/coverage-py.json` agrees): `invariants.py:312` (a branch points at a missing snapshot),
  `:317` (a sequence number not above its parent's), `:372` (a live entry without a data
  sequence number), `:379` (an unknown entry status). `sequence_problems` has one test,
  `test_sequence_problems_on_a_real_table`, which asserts only that a good table has no
  problem. "Sequence numbers increase" is the first clause of I7 in its docstring.
- Checks whose only tests assert truthiness and are satisfied by another check:
  `test_invariants.py:267-268` (an entry without a snapshot id) also trips the manifest check at
  `invariants.py:358-363`; `:251-253` (a dropped entry) trips totals, changes and manifest
  counts at once.

Why it matters: I7 is the invariant mutants B10 and B14 are expected to violate. In the fast
gate nothing would notice if the checker stopped calling it. Only `make mutants-quick` (B14 on
two pinned seeds, part of `make check`) stands behind the wiring.

Fix: add flawed engines to `tests/harness/engines.py` that produce an I7 defect through a
real run (a wrong `total-data-files` in the summary, a replacement file under the wrong
partition value) and rows for them in `EXPECTED_FAILURES` with I7 as the invariant. Add direct
tests for the four silent checks with a doctored state or entry, and replace the truthiness
assertions by the exact message, as `test_i7_compares_the_columns_of_a_data_file_with_the_table_schema`
already does.

Verified: a copy of the package with three changes (`checker.py:211` replaced by
`del checked`, `invariants.py:369` and `:428` replaced by `if False:`) passes
`tests/harness/test_invariants.py tests/harness/test_scenarios.py tests/harness/test_world.py tests/harness/test_reference.py`
with no failure (116 tests). The coverage contexts show that these are the only harness test
files in which line 460 (the I7 violation) runs.

### M2. Eight `useMemo` calls derive data inside components

Where: `web/src/hero/HeroView.tsx:27`, `:101`, `:242`, `:422`, `:423`, `:424`;
`web/src/matrix/MatrixView.tsx:80`, `:219`.

What: each memoizes a value derived from store data or props. CONTRIBUTING.md says derived
values belong in selectors, and the lens allows no `useMemo`. No component in `web/src` is
wrapped in `memo(` (`grep -rn "memo(" web/src` finds nothing), so no memoized
value protects a child from rendering; the hooks only save recomputation, and for four of the
eight the computation is small.

- `MatrixView.tsx:80` (column definitions) and `:219` (ready playbacks, flattened),
  `HeroView.tsx:27` (scenario names): small arrays, consumed by plain components. The memo buys
  nothing.
- `HeroView.tsx:101`, `:242`, `:422`, `:423`: values that depend on the scenario object only.
  `scaleBytes(scenario)` walks every file of every frame, so recomputing it on every frame of
  playback would cost. It is also computed a second time in `HeroCanvas.tsx:27`, and
  `SidePanel` recomputes "has any maintenance frame" without a memo on every frame
  (`HeroView.tsx:312`, the same expression as `:422`).
- `HeroView.tsx:424`: `changedPartitions(scenario, index)`, computed again by the renderer for
  the same frame (`HeroCanvas.tsx:38`).

Why it matters: it is the one place where the rule "no hooks where they are not needed" is
broken, the same value is derived in two or three places, and the earlier review's finding was
left without a resolution.

Fix: for the three small ones, compute in render and delete the hook. For the per-scenario
values, add one pure function in `web/src/hero/layout.ts`, for example
`scenarioFacts(scenario)` returning `{ maxBytes, bands, hasMaintenance, spark }`, cached in a
module-level `WeakMap<Scenario, ScenarioFacts>` (a cache keyed by an immutable document, not
state), and call it from `Scale`, `Sparkline`, `HeroReady`, `SidePanel` and the effect in
`HeroCanvas`. For the changed partitions, add a selector `heroChanged(state)` in
`state/selectors.ts` with a one-entry cache keyed on the scenario object and the frame index, so
it returns a stable reference as `useStore` requires, and use it in `HeroReady` and in the
renderer's `draw`. That removes all eight hooks and the duplicate work.

Verified: by reading each site and its consumers; the `memo(` search above. The removal was
not tried.

### M3. Mutant B16 is killed by one unit test, and not by any test of dangling delete removal

Where: `harness/mutants/B16-dangling-pass-removes-applicable-delete.patch`
(`src/tidewater/iceberg/delete_index.py:149`), `tests/engine/test_dangling.py`,
`tests/iceberg/test_delete_index.py:157`.

What: the patch makes `DeleteIndex.dangling()` look at the first live data file only, so a
delete file that applies to any other data file is reported as dangling and removed. 24 unit
tests execute that line. Exactly one fails with the patch:
`tests/iceberg/test_delete_index.py::test_deletion_vector_hides_position_delete_files_but_not_equality_deletes`,
a test about deletion vectors. All ten tests of `tests/engine/test_dangling.py` pass, including
`test_a_position_delete_that_still_applies_to_one_live_file_stays`: in each of them the delete
that must stay applies to the first data file.

Why it matters: this is the mutant whose effect is resurrected rows, and the searches find it
in 7 of 20 (`evidence/mutants.md`). Its only unit-level guard is incidental, and a rewrite of
that one test would remove it without anyone noticing.

Fix: in `tests/engine/test_dangling.py` add a case with at least two live data files in which
the delete applies only to a file that is not first in manifest order, and assert the delete
file stays and the readers agree. Add the same shape to `tests/iceberg/test_delete_index.py`
(two data files, one delete on the second, `dangling() == ()`).

Verified: `<scratch>/mutexact.sh B16` applies the patch to a copy and runs the 24 tests whose
coverage context includes `delete_index.py:149`: 1 failed, 23 passed.

### M4. Mutant B11 is killed by one unit test out of 217 that reach the line

Where: `harness/mutants/B11-retry-without-validation.patch`
(`src/tidewater/iceberg/committer.py:359`), `tests/iceberg/test_committer.py:442`.

What: the patch validates a rewrite on the first commit attempt only, so a retry after a
conflict commits over whatever the interloper did. 217 unit tests execute the changed line.
One fails: `test_validation_runs_again_on_the_retry`. It is the right test and it is direct,
but no test at the engine level (a compaction whose first attempt conflicts and whose
interloper deletes a row of the group) notices, although `tests/engine/test_compaction.py` has
retry tests (`test_a_conflict_is_retried_and_then_commits` and others).

Why it matters: this is the lost-delete defect of `race-the-merge`. The harness finds it in 3
of 20 searches (`evidence/mutants.md`, the lowest non-zero rate), so the unit level is the
dependable guard, and it is one test deep.

Fix: add to `tests/engine/test_compaction.py` a compaction whose first commit attempt gets a
conflict from a writer that position-deletes a row of a file in the group, and assert the
outcome is `validation` for that group and the readers do not see the row. A second committer
test with an equality delete as the interloper would cover the other validation rule on retry.

Verified: `<scratch>/mutexact.sh B11` ran all 217 tests whose coverage context includes
`committer.py:359`: 1 failed, 216 passed.

### M5. Mutant S01 is killed by one test function

Where: `harness/mutants/S01-local-store-follows-rewritten-paths.patch`
(`src/tidewater/store/local.py:38-39`), `tests/iceberg/test_guard_with_stores.py:102`,
`tests/store/test_local.py`.

What: the patch removes the local store's refusal of a location the filesystem would rewrite.
The only failures are the four parameter rows of one function,
`test_an_alias_of_a_live_file_is_refused_by_the_guard_and_by_the_local_store`. No test in
`tests/store/test_local.py`, the store's own test file, notices.

Why it matters: ADR 0071 makes this refusal the second of two barriers against deleting a live
file through an alias, and the harness cannot see S01 alone (its row in `evidence/mutants.md`
is 0 of 20 by design). After H1 the harness tests of the alias path are vacuous as well, so
this one function is all that holds the barrier.

Fix: add to `tests/store/test_local.py` a direct test of `object_fs_path` and of `get`,
`head`, `delete` and `put` for each rewritten spelling (`x.parquet/`, `a//b`, `a/./b`,
`a/../b`), each expecting `PermanentStoreError` and an untouched file.

Verified: `<scratch>/mutexact.sh S01` ran the 258 test functions whose coverage context
includes `local.py:38-39` (tests of iceberg, engine, store and core): the 4 rows of that one
function failed, everything else passed.

### L1. The derived value "a user report is loaded" is written inline seven times

Where: `web/src/App.tsx:71`, `web/src/shell/EvidenceStrip.tsx:190`,
`web/src/cost/CostView.tsx:303`, `web/src/teeth/TeethView.tsx:356`,
`web/src/hero/HeroView.tsx:23`, `web/src/matrix/MatrixView.tsx:218`, and `App.tsx:110` in the
same style for the drop error. `web/src/state/selectors.ts:11` already exports `isUserReport`,
which only `ResourceGate.tsx` uses.

Why it matters: a derived read repeated in six files instead of the selector that exists for it.

Fix: use `useStore(isUserReport)` at the six sites. `CostView.tsx:303` and `TeethView.tsx:356`
also repeat one expression shape ("user report, this resource not ready, that one ready");
a selector per view would name it.

Verified: `grep -rn "s.user !== null" web/src`.

### L2. Nothing enforces the hook policy

Where: `web/eslint.config.js`.

What: the config applies `react-hooks` recommended rules and bans `innerHTML`. No rule stops a
new `useState`, `useMemo` or a second `useEffect`, and the reason comment on an effect is a
convention. M2 shows the convention drifting.

Fix: add `no-restricted-imports` for `react` with `importNames: ["useState", "useReducer",
"useMemo", "useCallback", "useLayoutEffect"]`, and the same for `useEffect` and `useRef` with an
override that allows them in `src/hero/HeroCanvas.tsx` only.

Verified: by reading the config.

### L3. The cleanup of the one effect is not tested

Where: `web/src/hero/HeroCanvas.tsx:77-83`.

What: the cleanup disconnects the resize observer, unsubscribes from the store and removes
three pointer listeners. No test asserts any of it: the `ResizeObserver` stub's `disconnect`
does nothing and no test counts store listeners after a scenario change or unmount. Coverage
counts the lines because every test unmounts.

Why it matters: without the cleanup every scenario change would leave one more store listener
drawing into a detached canvas. This is the only effect in the app, so it is the only place
this kind of leak can come from.

Fix: in `App.test.tsx`, after switching scenario and after `unmount()`, assert that the first
canvas no longer reacts (a store update does not call `fillRect` on a cleared recorder) and
give the observer stub a `disconnect` spy.

Verified: in a scratch copy of `web` the cleanup function was replaced by `return undefined`;
`vitest run src/App.test.tsx src/hero/hero.test.ts` gives 96 passed.

### L4. Property tests of the path guard return early without saying so

Where: `tests/iceberg/test_guard_with_stores.py:42-98` (four `@given` tests).

What: each returns (or `continue`s) when the guard rejects a generated spelling, and asserts
only on accepted ones. Today that is not vacuous: of 400 examples 143 (local) and 109 (S3)
reach the assertions and 80 and 51 hit the "equal" side; 176 of 400 single tails are accepted.
But a guard that rejected everything would pass all four.

Fix: use `hypothesis.assume(checked is not None)` in place of the early return, so the
filter health check fails the test when acceptance collapses, or assert a minimum with
`hypothesis.event`/`target`.

Verified: a script that replays the three strategies with `derandomize=True` and counts.

### L5. Web tests whose assertions sit in a loop over computed data

Where: `web/src/hero/hero.test.ts:30-41` and `:52-61` (`rects.forEach`), `:153-162`
(`scenario.frames.forEach`, and the expected value is a second implementation of
`changedPartitions`), `web/src/format/format.test.ts:279-285` (loop over fixture steps; the
check is only that the text has no "undefined", "null" or "NaN").

What: each passes if the collection is empty. The two fixtures have 10 and 11 steps and the sibling
tests would catch an empty `squarify`, so none is vacuous today.

Fix: one `expect(rects).toHaveLength(values.length)` (and the like) before each loop.

Verified: a TypeScript AST scan of all `it` and `test` calls for bodies with no `expect`
outside a loop or branch (259 calls scanned), then reading the hits.

### L6. Two Python tests have no assertion

Where: `tests/core/test_fakes.py:46-50` (`test_null_meter_accepts_calls`),
`tests/meter/test_meter.py:43-46` (`test_meter_satisfies_the_core_protocol`).

What: both only call methods. The second is a type annotation that mypy already checks. They
count toward coverage and can only fail on an exception.

Fix: assert what the calls did (`RequestMeter.events()` after the scope) or delete the second in
favour of the mypy check.

Verified: an AST scan of all 966 test functions for bodies without `assert`, `pytest.raises`
or `pytest.warns`. Six hits; the other four use an asserting helper (`assert_aborted`) or
`validate_document`, which raises.

### L7. Four invariant checks fire in exactly one test, a direct call

Where: `src/tidewater/harness/invariants.py:188-189` (I3 wrong size), `:220-222` (I4 file of
an in-flight writer), `:538-540` (I8 phantom snapshot), `:549-550` (I8 file reported deleted
and still present).

What: each has one unit test that calls the function with hand-built arguments. No test shows
that `World` hands the check the right inputs (`world.py:823-830` for `in_flight`, the
computation of `still_present`), so a wiring mistake there would not be seen.

Fix: one flawed engine per check in `tests/harness/engines.py` (deletes a staged file,
reports a snapshot it did not commit, reports a delete it did not make) with a row in
`EXPECTED_FAILURES`.

Verified: coverage contexts of the `tests/harness` run for those lines.

## Invariant checks and a test in which each fires

From the coverage contexts of `tests/harness` (non-slow, non-engine-tier). "World" means the
violation came out of a `World` run, "direct" means the test called the function.

| Check | Line | Fires in |
|---|---|---|
| I1 content | `invariants.py:104` | 10 tests; direct `test_i1_fires_on_a_missing_row`; World `test_wrong_engine_fails_as_expected` |
| I2 time travel | `:112` | 4 tests; direct `test_i2_fires_on_a_changed_old_snapshot`; World `test_wrong_engine_fails_as_expected` |
| I5 resurrection | `:132` | 9 tests; direct and World |
| failed read (I1 or I2) | `:139` | 3 tests; World `test_world_reports_i3_after_tampering` |
| reader disagreement | `:156` | direct `test_reader_disagreement`; World `test_a_lying_reader_is_a_disagreement` |
| I3 missing file | `:185` | 4 tests; World `test_an_expiry_must_not_delete_what_a_clone_still_names` |
| I3 wrong size | `:189` | 1 test, direct (L7) |
| I4 in-flight file | `:222` | 1 test, direct (L7) |
| I4 young orphan | `:225` | direct; World `test_wrong_engine_fails_as_expected` (`ignore_grace`) |
| I4 outside the table (`worldops.py:445`) | | none: its test fails (H1) |
| I6 row lineage | `:232-235` | never, by design (not applicable, ADR 0005) |
| I7 physical schema, five checks | `:252-268` | 1 test, direct, exact messages |
| I7 file cannot be read | `:288` | World, incidentally; no assertion |
| I7 record count, partition value | `:291`, `:296` | 1 test, direct, truthiness only |
| I7 branch at missing snapshot | `:312` | none (M1) |
| I7 sequence not above parent | `:317` | none (M1) |
| I7 path live twice | `:339` | 1 test, direct |
| I7 manifest counts | `:357` | 2 tests, direct, never asserted by name |
| I7 entry without snapshot id | `:370` | 1 test, direct, masked (M1) |
| I7 live entry without sequence number | `:372` | none (M1) |
| I7 sequence above the snapshot's | `:374` | 1 test, direct |
| I7 unknown entry status | `:379` | none (M1) |
| I7 summary totals, changes | `:429`, `:432` | 1 test, direct, truthiness only (M1) |
| I8 silent no-op | `:533` | direct; World (`report_success_always`) |
| I8 phantom snapshot | `:540` | 1 test, direct (L7) |
| I8 denied commit | `:546` | direct; World (`deny_commit`, scheduler, soak) |
| I8 reported deleted, still present | `:550` | 1 test, direct (L7) |
| I8 quiet outcome removed snapshots or files | `:553`, `:558` | direct `test_an_outcome_that_says_nothing_changed_is_held_to_it` (read, not in the measured run) |
| I9 leak | `:596` | direct; World (`leave_half_the_orphans`) |

## Mutant patches against the unit tests

Each patch applied to a copy of `src`, then unit tests run with that copy first on the path.
"Exact" means every test whose coverage context includes a changed line was run; "files" means
the named test files; "stopped" means the run was ended at the third failure, which is enough
to say "more than one".

| Mutant | Tests run | Failing |
|---|---|---|
| B01 | `tests/iceberg tests/engine tests/core`, ended at 75 percent | 10 |
| B02 | exact, 218 selected, stopped | at least 3 |
| B03 | files: engine `test_orphans`, `test_proof`, `test_units` | 4 |
| B04 | files: iceberg `test_reachability`, engine `test_orphans`, `test_expiry` | 2 |
| B05 | files: engine `test_expiry`, `test_units` | 14 |
| B06 | files: engine `test_orphans`, `test_units` | 2 |
| B07 | exact, 23 selected, stopped | at least 3 |
| B08 | exact, 26 selected, stopped | at least 3 |
| B09 | exact, 38 selected, stopped | at least 3 |
| B10 | exact, 37 selected, stopped | at least 3 |
| B11 | exact, 217 selected, run to the end | 1 (M4) |
| B12 | files: engine `test_units`, `test_compaction`, `test_engine` | 5 |
| B14 | exact, 216 selected, stopped | at least 3 |
| B15 | exact (tests reaching `failure_kind`), 29 selected, stopped | at least 3 |
| B16 | exact, 24 selected, run to the end | 1 (M3) |
| B17 | files: iceberg `test_committer` | 3 |
| B18 | files: engine `test_expiry` | 3 |
| B19 | files: iceberg `test_validation`, engine `test_compaction` | 2 |
| B20 | files: engine `test_proof`, `test_orphans`, `test_expiry` | 3 |
| B21 | files: iceberg `test_paths`, `test_guard_with_stores` | 8 |
| B22 | files: engine `test_expiry`, `test_units`, `test_engine` | 3 |
| P01 | files: engine `test_proof`, `test_orphans`, `test_expiry` | 5 |
| S01 | exact, 258 test functions selected, run to the end | 4, all rows of one function (M5) |

B13 has no patch (not applicable, ADR 0005). Every patch applied cleanly to HEAD.

## Not verified

- That `make mutants-full` now misses B21+S01. Its published detections (5 of 20) come from
  the `misleading_paths` motif (`src/tidewater/harness/directed.py:300-307`), which is
  `hostile`, an advance of five days and an expiry: the sequence H1 shows to be inert today. I
  did not run a mutant search. If it holds, the minimum-detection rule fails `make full`, and
  `evidence/mutants.json` can no longer be reproduced.
- That `summary_problems` loses nothing when the change-count check (`invariants.py:431`) is
  removed alone. Reasoned from `test_invariants.py:251-253`; only the totals check was removed
  in the run for M1.
- Whether the three alias tests of H1 would fail for an engine that deletes through an alias
  once the clock is fixed. I showed only that they do not exercise the expiry today.
- `tests/cli/test_wired_commands.py::test_bench_runs_the_module` failed in the scratch copy.
  The copy had the real `bench` package on the path ahead of the test's stand-in, so I take it
  for an artifact of my setup; I did not run it in the repository.

## What is in good shape

- Hooks: one store hook over `useSyncExternalStore`, selectors that return primitives or held
  references, one effect with a reason comment for the renderer, resize observer, store
  subscription and pointer listeners, one DOM ref, renderers as plain classes, no component
  state at all. Scrolling and focus use ref callbacks, not effects
  (`matrix/Lanes.tsx:77`, `matrix/PlaybackPanel.tsx:362`).
- Every mutant patch is killed by the unit tests, 20 of 23 by two or more tests. The patched
  functions are small and named, and most have a direct test.
- Python: 966 test functions, 6 without an assertion of their own (L6 covers the two that
  matter). No `xfail`, no skipped test outside the engine tier and environment probes, no
  trivial assertion (`assert True` and the like). No snapshot or golden-file test of trivial
  output in either language (`toMatchSnapshot` does not occur).
- Web: 259 `it`/`test` calls; none without an expectation except the screenshot generator
  (`e2e/screenshots.spec.ts`, a tool by design). The 100 or so `expect(getBy...).toBeTruthy()`
  are sound, since the query throws when the element is absent.
- The I1, I2, I5, I8 and I9 checks fire from real `World` runs with flawed engines
  (`tests/harness/test_scenarios.py`), and the physical schema check asserts exact messages.
- Coverage at the last recorded runs: Python 94.4 percent (`out/coverage-py.json`),
  TypeScript 99.8 percent of lines and 91.7 percent of branches
  (`web/coverage/coverage-summary.json`, dated 2026-12-06).
- Review `tests.md` findings M1, L1, L3 and H6: the covering tests named in its resolution
  table exist and assert what the table says (read; L3 and the tests before the H1 failure in
  file order also ran green in the `tests/harness` pass). The other rows were not checked.

## Not examined

- The full Python suite and the full web suite were not run; gate status other than H1 is
  not confirmed. The `tests/harness` run stopped at the H1 failure, so `TestHonestOutcome`,
  `TestLeaks`, `TestIntermediateSnapshots` and `TestSubjects` of `test_worldops.py` were read,
  not run.
- Mutants against `tests/harness`, `tests/cli`, `tests/adapters`, `tests/meter`, `tests/report`,
  `tests/bench` and `tests/stack`. For the mutants marked "files" a test outside the named
  files could also fail; the counts are lower bounds, which is enough for all but S01 (see M5).
- `slow` and `engine_tier` tests, Playwright specs beyond the assertion scan, the Hypothesis
  state machine.
- Test by test reading of `tests/stack`, `tests/adapters`, `tests/bench`, `tests/report`,
  `tests/cli` and most of `web/src/App.test.tsx`; these were covered by the scans only.
- Mocks and monkeypatching were not audited for tests that replace the unit under test.
- Whether the web tests would notice the removal of each `useMemo` (the fix in M2 should not
  need a test change).
