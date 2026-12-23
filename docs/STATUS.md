# Status

Numbers in generated regions come from files a program wrote: the gate table from the stamps
under `out/gates/` (`make status`, ADR 0124), the other tables from `evidence/` (`make report`).
The build machine is described in `docs/ENVIRONMENT.md`.

## Final run of the third iteration

Started 2026-12-22 22:16 UTC, to end by 2026-12-23 06:16 UTC. `make full` ran once, in a fresh clone,
from 23:57 to 02:52, with a soak of 3600 s. Every gate in it passed. The run itself ended as failed,
at its last step: the search for withheld details found that `tools/withheld_digests.json` did not
cover the record the new matrix had just made of the pending finding. The digests were written again
and that search and the text check, the two steps left, pass. Nothing withheld was found. The run was
not repeated, so the row of `make full` below says fail.

Other work was running on the machine: the load average was between 4 and 33, on 6 cores. The table
has it for each gate and `docs/BENCHMARKS.md` for each suite.

The owner set the time limit and cut the following. Each is open, and nothing about it is claimed
anywhere else.

| Cut | What stays as it is |
|---|---|
| H4, structure | The `World` class of the harness is not split; `bench/` keeps a second copy of the four-object test stack |
| P1, rewrite time and memory | The rewrite misses its time and memory targets by the ratios in `docs/BENCHMARKS.md` |
| Step rate of the soak | The target of thousands of seeds a minute is not met; the soak row under "Missed targets" stands |
| `tidewater live --table` | Live mode shows scenarios only. `tidewater inspect` gives the health of a table as text |
| H2, a root of its own for each model-tier world | The independent check rejected it: it could hide a violation. PyIceberg's cache of manifests is emptied before each read, as before |
| Soak of 6 hours | The final soak runs one hour. The target of 6 hours or 1,000,000 steps is not met |

## Gates

Every `make` target below writes a stamp when it runs. A gate is reported here only when its last
run was on a clean tree and on the code of the current commit; a test fails when this table
reports a run of other code.

<!-- generated:gates -->
| Gate | Result | Time | Target | Load average at start (1, 5, 15 min) | Commit | Counts |
|---|---|---|---|---|---|---|
| `make lint` | pass | 30 s | none | 3.80, 6.13, 11.2 | `9b81cd12c218` |  |
| `make typecheck` | pass | 7 s | none | 3.80, 6.13, 11.2 | `9b81cd12c218` |  |
| `make test-fast` | pass | 54 s | none | 4.11, 5.99, 11.0 | `9b81cd12c218` | test-fast passed: 1,998; test-fast failed: 0; test-fast skipped: 0 |
| `make test-web` | pass | 32 s | none | 4.11, 5.99, 11.0 | `9b81cd12c218` | web tests passed: 713; web tests failed: 0; web tests skipped: 0; web statements %: 97.63; web branches %: 91.9; web lines %: 98.07 |
| `make dup` | pass | 1 s | none | 4.11, 5.99, 11.0 | `9b81cd12c218` | files compared: 406; duplicated lines %: 0.15 |
| `make check-fast` | pass | 1 min 25 s | under 2 min, met | 3.69, 6.15, 11.3 | `9b81cd12c218` | test-fast passed: 1,998; test-fast failed: 0; test-fast skipped: 0; web tests passed: 713; web tests failed: 0; web tests skipped: 0; web statements %: 97.63; web branches %: 91.9; web lines %: 98.07; files compared: 406; duplicated lines %: 0.15 |
| `make test-py SOAK_SECONDS=3600` | pass | 7 min 25 s | none | 21.1, 22.8, 25.4 | `5e6df8d2a336` | test-py passed: 2,307; test-py failed: 0; test-py skipped: 0; Python coverage %: 95.56 |
| `make date-shift SOAK_SECONDS=3600` | pass | 9 min 17 s | none | 23.8, 24.3, 25.1 | `5e6df8d2a336` | date-shift passed: 3; date-shift failed: 0; date-shift skipped: 0 |
| `make harness-smoke SOAK_SECONDS=3600` | pass | 8 min 6 s | none | 23.8, 24.3, 25.1 | `5e6df8d2a336` | harness-smoke runs: 32; harness-smoke scenarios: 7; harness-smoke seeded schedules: 25; harness-smoke runs with a violation: 0 |
| `make mutants-quick SOAK_SECONDS=3600` | pass | 2 min 32 s | none | 30.8, 28.8, 27.1 | `5e6df8d2a336` | mutants-quick searches: 8; mutants-quick mutants run: 4; mutants-quick mutants not run: 0 |
| `make engine-smoke SOAK_SECONDS=3600` | pass | 30 s | none | 27.8, 28.5, 27.3 | `5e6df8d2a336` | engine-smoke rows: 1,021 |
| `make e2e SOAK_SECONDS=3600` | pass | 19 min 4 s | none | 25.1, 27.8, 27.1 | `5e6df8d2a336` | e2e passed: 340; e2e failed: 0; e2e flaky: 0; e2e skipped: 0; water passed: 46; water failed: 0; water flaky: 0; water skipped: 0 |
| `make evidence-budget` | pass | 1 s | none | 4.63, 6, 10.5 | `6538f42e4cbe` | evidence-budget files: 74 |
| `make check SOAK_SECONDS=3600` | pass | 39 min 7 s | under 12 min | 23.5, 23.7, 25.9 | `5e6df8d2a336` | date-shift passed: 3; date-shift failed: 0; date-shift skipped: 0; test-py passed: 2,307; test-py failed: 0; test-py skipped: 0; Python coverage %: 95.56; web tests passed: 713; web tests failed: 0; web tests skipped: 0; web statements %: 97.63; web branches %: 91.9; web lines %: 98.07; files compared: 406; duplicated lines %: 0.15; e2e passed: 340; e2e failed: 0; e2e flaky: 0; e2e skipped: 0; water passed: 46; water failed: 0; water flaky: 0; water skipped: 0; engine-smoke rows: 1,021; evidence-budget files: 70; harness-smoke runs: 32; harness-smoke scenarios: 7; harness-smoke seeded schedules: 25; harness-smoke runs with a violation: 0; mutants-quick searches: 8; mutants-quick mutants run: 4; mutants-quick mutants not run: 0 |
| `make engine-required SOAK_SECONDS=3600` | pass | 43 s | none | 22.2, 23.4, 25.9 | `5e6df8d2a336` | engine-required rows: 1,021 |
| `make test-slow SOAK_SECONDS=3600` | pass | 14 min 27 s | none | 23.1, 22.2, 23.8 | `5e6df8d2a336` | test-slow passed: 22; test-slow failed: 0; test-slow skipped: 0 |
| `make test-engine SOAK_SECONDS=3600` | pass | 8 min 54 s | none | 11.1, 12.7, 17.8 | `5e6df8d2a336` | test-engine passed: 32; test-engine failed: 0; test-engine skipped: 0 |
| `make mutants-full SOAK_SECONDS=3600` | pass, mutants-full mutants not run: 1 | 17 min 49 s | none | 7.79, 9.58, 14.2 | `5e6df8d2a336` | mutants-full searches: 540; mutants-full mutants run: 27; mutants-full mutants not run: 1 |
| `make engines` | not run on the current code |  | none |  |  |  |
| `make soak` | not run on the current code |  | none |  |  |  |
| `make bench` | not run on the current code |  | none |  |  |  |
| `make report` | not run on the current code |  | none |  |  |  |
| `make screenshots` | not run on the current code |  | none |  |  |  |
| `make linkcheck` | pass | 1 s | none | 4.66, 5.99, 10.4 | `6538f42e4cbe` | linkcheck links: 105 |
| `make guide-test` | pass, guide-test blocks not run: 8 | 2 min 23 s | none | 4.66, 5.99, 10.4 | `6538f42e4cbe` | guide-test blocks run: 46; guide-test blocks not run: 8 |
| `make full SOAK_SECONDS=3600` | fail, guide-test blocks not run: 8, mutants-full mutants not run: 1 | 169 min 26 s | under 120 min | 22.2, 23.4, 25.9 | `5e6df8d2a336` | date-shift passed: 3; date-shift failed: 0; date-shift skipped: 0; test-engine passed: 32; test-engine failed: 0; test-engine skipped: 0; test-py passed: 2,307; test-py failed: 0; test-py skipped: 0; test-slow passed: 22; test-slow failed: 0; test-slow skipped: 0; Python coverage %: 95.56; web tests passed: 713; web tests failed: 0; web tests skipped: 0; web statements %: 97.63; web branches %: 91.9; web lines %: 98.07; files compared: 406; duplicated lines %: 0.15; e2e passed: 340; e2e failed: 0; e2e flaky: 0; e2e skipped: 0; screenshots passed: 32; screenshots failed: 0; screenshots flaky: 0; screenshots skipped: 0; water passed: 46; water failed: 0; water flaky: 0; water skipped: 0; bench results: 9; bench engine rows run: 6; bench engine rows not run: 0; engine-required rows: 1,021; engine-smoke rows: 1,021; engines-model runs: 7; engines-model scenarios: 7; engines-model seeded schedules: 0; engines-model runs with a violation: 0; engines cells run: 28; engines cells not run: 0; evidence-budget files: 74; guide-test blocks run: 46; guide-test blocks not run: 8; harness-smoke runs: 32; harness-smoke scenarios: 7; harness-smoke seeded schedules: 25; harness-smoke runs with a violation: 0; linkcheck links: 102; mutants-full searches: 540; mutants-full mutants run: 27; mutants-full mutants not run: 1; mutants-quick searches: 8; mutants-quick mutants run: 4; mutants-quick mutants not run: 0; report documents: 5; report documents missing: 0; soak new steps: 42,443 |

Code the reported gates ran on: `src` tree `ef2b474f5d8f3c089cd9a25ce33536ea41004c06`, `web/src` tree `9129867ab5b922bdb10f9d00e9a9efcbbe74c9a8`, `harness` tree `38cbdc1f3e799232d626d9f75f8f722da3a7bcb7`.

<!-- stamps: {"gates": ["lint", "typecheck", "test-fast", "test-web", "dup", "check-fast", "test-py", "date-shift", "harness-smoke", "mutants-quick", "engine-smoke", "e2e", "evidence-budget", "check", "engine-required", "test-slow", "test-engine", "mutants-full", "engines", "soak", "bench", "report", "screenshots", "linkcheck", "guide-test", "full"], "stamps": {"lint": {"result": "pass", "commit": "9b81cd12c2186caff6e084b17ae3712bd28dddc9", "duration_s": 29.6, "load_average": [3.8, 6.13, 11.25], "overrides": "", "skipped": [], "numbers": {}, "unreadable": []}, "typecheck": {"result": "pass", "commit": "9b81cd12c2186caff6e084b17ae3712bd28dddc9", "duration_s": 7.2, "load_average": [3.8, 6.13, 11.25], "overrides": "", "skipped": [], "numbers": {}, "unreadable": []}, "test-fast": {"result": "pass", "commit": "9b81cd12c2186caff6e084b17ae3712bd28dddc9", "duration_s": 54.1, "load_average": [4.11, 5.99, 11.04], "overrides": "", "skipped": [], "numbers": {"test-fast passed": 1998, "test-fast failed": 0, "test-fast skipped": 0}, "unreadable": []}, "test-web": {"result": "pass", "commit": "9b81cd12c2186caff6e084b17ae3712bd28dddc9", "duration_s": 31.5, "load_average": [4.11, 5.99, 11.04], "overrides": "", "skipped": [], "numbers": {"web tests passed": 713, "web tests failed": 0, "web tests skipped": 0, "web statements %": 97.63, "web branches %": 91.9, "web lines %": 98.07}, "unreadable": []}, "dup": {"result": "pass", "commit": "9b81cd12c2186caff6e084b17ae3712bd28dddc9", "duration_s": 1.2, "load_average": [4.11, 5.99, 11.04], "overrides": "", "skipped": [], "numbers": {"files compared": 406, "duplicated lines %": 0.15}, "unreadable": []}, "check-fast": {"result": "pass", "commit": "9b81cd12c2186caff6e084b17ae3712bd28dddc9", "duration_s": 85.0, "load_average": [3.69, 6.15, 11.28], "overrides": "", "skipped": [], "numbers": {"test-fast passed": 1998, "test-fast failed": 0, "test-fast skipped": 0, "web tests passed": 713, "web tests failed": 0, "web tests skipped": 0, "web statements %": 97.63, "web branches %": 91.9, "web lines %": 98.07, "files compared": 406, "duplicated lines %": 0.15}, "unreadable": []}, "test-py": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 445.1, "load_average": [21.12, 22.82, 25.39], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"test-py passed": 2307, "test-py failed": 0, "test-py skipped": 0, "Python coverage %": 95.56}, "unreadable": []}, "date-shift": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 557.0, "load_average": [23.8, 24.3, 25.13], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"date-shift passed": 3, "date-shift failed": 0, "date-shift skipped": 0}, "unreadable": []}, "harness-smoke": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 486.2, "load_average": [23.8, 24.3, 25.13], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"harness-smoke runs": 32, "harness-smoke scenarios": 7, "harness-smoke seeded schedules": 25, "harness-smoke runs with a violation": 0}, "unreadable": []}, "mutants-quick": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 152.4, "load_average": [30.77, 28.84, 27.1], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"mutants-quick searches": 8, "mutants-quick mutants run": 4, "mutants-quick mutants not run": 0}, "unreadable": []}, "engine-smoke": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 30.4, "load_average": [27.76, 28.52, 27.26], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"engine-smoke rows": 1021}, "unreadable": []}, "e2e": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 1144.3, "load_average": [25.15, 27.77, 27.05], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"e2e passed": 340, "e2e failed": 0, "e2e flaky": 0, "e2e skipped": 0, "water passed": 46, "water failed": 0, "water flaky": 0, "water skipped": 0}, "unreadable": []}, "evidence-budget": {"result": "pass", "commit": "6538f42e4cbe6a700e650e20fedc014ea09c6367", "duration_s": 1.4, "load_average": [4.63, 6.0, 10.46], "overrides": "", "skipped": [], "numbers": {"evidence-budget files": 74}, "unreadable": []}, "check": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 2346.6, "load_average": [23.54, 23.67, 25.86], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"date-shift passed": 3, "date-shift failed": 0, "date-shift skipped": 0, "test-py passed": 2307, "test-py failed": 0, "test-py skipped": 0, "Python coverage %": 95.56, "web tests passed": 713, "web tests failed": 0, "web tests skipped": 0, "web statements %": 97.63, "web branches %": 91.9, "web lines %": 98.07, "files compared": 406, "duplicated lines %": 0.15, "e2e passed": 340, "e2e failed": 0, "e2e flaky": 0, "e2e skipped": 0, "water passed": 46, "water failed": 0, "water flaky": 0, "water skipped": 0, "engine-smoke rows": 1021, "evidence-budget files": 70, "harness-smoke runs": 32, "harness-smoke scenarios": 7, "harness-smoke seeded schedules": 25, "harness-smoke runs with a violation": 0, "mutants-quick searches": 8, "mutants-quick mutants run": 4, "mutants-quick mutants not run": 0}, "unreadable": []}, "engine-required": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 42.7, "load_average": [22.21, 23.43, 25.89], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"engine-required rows": 1021}, "unreadable": []}, "test-slow": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 867.1, "load_average": [23.08, 22.18, 23.78], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"test-slow passed": 22, "test-slow failed": 0, "test-slow skipped": 0}, "unreadable": []}, "test-engine": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 534.2, "load_average": [11.06, 12.65, 17.77], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"test-engine passed": 32, "test-engine failed": 0, "test-engine skipped": 0}, "unreadable": []}, "mutants-full": {"result": "pass", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 1068.7, "load_average": [7.79, 9.58, 14.17], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"mutants-full searches": 540, "mutants-full mutants run": 27, "mutants-full mutants not run": 1}, "unreadable": []}, "linkcheck": {"result": "pass", "commit": "6538f42e4cbe6a700e650e20fedc014ea09c6367", "duration_s": 1.3, "load_average": [4.66, 5.99, 10.43], "overrides": "", "skipped": [], "numbers": {"linkcheck links": 105}, "unreadable": []}, "guide-test": {"result": "pass", "commit": "6538f42e4cbe6a700e650e20fedc014ea09c6367", "duration_s": 143.0, "load_average": [4.66, 5.99, 10.43], "overrides": "", "skipped": [], "numbers": {"guide-test blocks run": 46, "guide-test blocks not run": 8}, "unreadable": []}, "full": {"result": "fail", "commit": "5e6df8d2a336587f266abe099f7ef03b7ca4b2b2", "duration_s": 10166.4, "load_average": [22.21, 23.43, 25.89], "overrides": "SOAK_SECONDS=3600", "skipped": [], "numbers": {"date-shift passed": 3, "date-shift failed": 0, "date-shift skipped": 0, "test-engine passed": 32, "test-engine failed": 0, "test-engine skipped": 0, "test-py passed": 2307, "test-py failed": 0, "test-py skipped": 0, "test-slow passed": 22, "test-slow failed": 0, "test-slow skipped": 0, "Python coverage %": 95.56, "web tests passed": 713, "web tests failed": 0, "web tests skipped": 0, "web statements %": 97.63, "web branches %": 91.9, "web lines %": 98.07, "files compared": 406, "duplicated lines %": 0.15, "e2e passed": 340, "e2e failed": 0, "e2e flaky": 0, "e2e skipped": 0, "screenshots passed": 32, "screenshots failed": 0, "screenshots flaky": 0, "screenshots skipped": 0, "water passed": 46, "water failed": 0, "water flaky": 0, "water skipped": 0, "bench results": 9, "bench engine rows run": 6, "bench engine rows not run": 0, "engine-required rows": 1021, "engine-smoke rows": 1021, "engines-model runs": 7, "engines-model scenarios": 7, "engines-model seeded schedules": 0, "engines-model runs with a violation": 0, "engines cells run": 28, "engines cells not run": 0, "evidence-budget files": 74, "guide-test blocks run": 46, "guide-test blocks not run": 8, "harness-smoke runs": 32, "harness-smoke scenarios": 7, "harness-smoke seeded schedules": 25, "harness-smoke runs with a violation": 0, "linkcheck links": 102, "mutants-full searches": 540, "mutants-full mutants run": 27, "mutants-full mutants not run": 1, "mutants-quick searches": 8, "mutants-quick mutants run": 4, "mutants-quick mutants not run": 0, "report documents": 5, "report documents missing": 0, "soak new steps": 42443}, "unreadable": []}}, "trees": {"src": "ef2b474f5d8f3c089cd9a25ce33536ea41004c06", "web/src": "9129867ab5b922bdb10f9d00e9a9efcbbe74c9a8", "harness": "38cbdc1f3e799232d626d9f75f8f722da3a7bcb7"}} -->
<!-- /generated:gates -->

Eight gates run after the matrix inside `make full`: `engines`, `soak`, `bench`, `report`,
`evidence-budget`, `screenshots`, `linkcheck` and `guide-test`. By then new evidence has changed the
tree, so the table does not take their stamps from that run (ADR 0124). A row says "not run" unless
the gate ran again on a clean tree. All eight ran on 2026-12-23 on the code named above, and passed:
`engines` in 16 min 11 s, `soak` in 60 min 30 s, `bench` in 8 min 11 s, `report` in 3 s,
`evidence-budget` in 1 s, `screenshots` in 36 s, `linkcheck` in 2 s and `guide-test` in 2 min 46 s.
Their counts are in the row of `make full`.

Coverage floors: 80 percent for Python and for the web app, 90 for `core`, `iceberg` and
`engine`. The limit for duplicated lines is 3 percent. `make lint` runs the import-linter
contracts, the text, disclosure, private-import and determinism checks, the function-length
check (40 lines), the argument limit (5), complexity (10), vulture at 80 percent confidence and
the generated-types check.

The Python tests are most of the gate time: they run the committer, the engine and the
harness against real Parquet and Avro files. They run in tiers and in parallel (ADR 0131).

Not every commit on `main` was gated with the full suite, and a commit between two gated states may
not pass it alone.

## Preflight and spikes

Tool versions and how each was installed: `docs/ENVIRONMENT.md`. `uv run tidewater doctor`
prints the versions in use and the result of every compatibility probe; every probe of
`src/tidewater/iceberg/compat.py` reports ok.

| Spike | Result | ADR |
|---|---|---|
| S1 committer through SqlCatalog and through the Lakekeeper REST catalog, read back by PyIceberg and DuckDB | works for format v2 through both catalogs; v3 manifests cannot be written at the pinned version. Private PyIceberg APIs are listed in the ADR and wrapped in `compat.py` | 0001, 0005, 0013 |
| S2 DuckDB UPDATE, DELETE and MERGE INTO through Lakekeeper and versitygw | works on DuckDB 2.0.1: position deletes on v2, deletion vectors on v3; per-commit latency is in the ADR. DuckDB writers stayed P0 | 0003 |
| S3 which engines install and which catalogs each supports | Zamboni 0.8.1, PyIceberg 0.12.0 and iceberg-go 0.8.0 installed; Spark 4.0.5 installed later as an optional reader and baseline | 0004, 0045, 0133 |

## How the work was split

Six workstreams, each in its own worktree with its own paths, run in three waves because
their dependencies form a chain (ADR 0007). The lead alone owned `src/tidewater/core/`,
`src/tidewater/report/schema.json`, `pyproject.toml`, `uv.lock`, `web/package.json`, the lock
files, the `Makefile` and `CONTRIBUTING.md`.

| Workstream | Wave | Owned paths | Implements | Gate it ran |
|---|---|---|---|---|
| W1 store and Iceberg core | 1 | `src/tidewater/store/`, `src/tidewater/iceberg/`, their tests | `ObjectStore`, `Clock`, `Catalog`, `TableState`, the committer | Python gate |
| W6 web app | 1 | `web/` except `package.json` and the lock file | reads the report schema | web gate |
| W2 engine | 2 | `src/tidewater/engine/`, its tests | `MaintenanceEngine` (reference engine), plan and outcome | Python gate |
| W4 meter, stack, adapters | 2 | `src/tidewater/meter/`, `src/tidewater/stack/`, `src/tidewater/adapters/`, their tests | `Meter`, `MaintenanceEngine` for third-party engines, `Writer`, `Reader` | Python gate and engine-tier tests |
| W3 harness | 3 | `src/tidewater/harness/`, `harness/mutants/`, its tests | invariants I1 to I9, scenarios, mutants, soak | Python gate and engine-tier tests |
| W5 benchmarks and report | 3 | `bench/`, `src/tidewater/report/` except `schema.json`, their tests | evidence documents, bundle, generated tables | Python gate |

The Python gate is ruff format and lint, mypy strict, import-linter, the text check and
pytest with the 80 percent coverage floor. The web gate is ESLint, the TypeScript build,
vitest with the 80 percent floor and the build. After the waves: four code reviews and a fix
pass (ADRs 0070 to 0079), a third harness phase driven by the test-quality review, and UI
review rounds from screenshots.

The finish pass came after that: the determinism work (ADRs 0090 to 0093, 0097), four
read-only audits (`docs/reviews/final-latency.md`, `final-reuse.md`, `final-solid.md`,
`final-hooks-tests.md`), five fix passes grouped by the same owned paths plus one
cross-cutting pass (ADRs 0009, 0095, 0096, 0098, 0100 to 0105, 0110, 0111, 0120 to 0123, 0129),
the theme (ADRs 0080 to 0082, `docs/design/THEME.md`) and two review rounds against the
fixed rubric `docs/design/REVIEW_RUBRIC.md`.

## The three claims

<!-- generated:summary -->
| Metric | Value | Unit | Source |
|---|---|---|---|
| Seeds explored | 663 | seeds | `evidence/soak.json` |
| Scenarios run | 7 | scenarios | `evidence/matrix.json` |
| Engines tested | 4 | engines | `evidence/matrix.json` |
| Injected mistakes caught | 25 of 27 | mutants | `evidence/mutants.json` |
| Rewrite time over the measured floor | 2.31 | x floor | `evidence/benchmarks.json` |
<!-- /generated:summary -->

- Conformance matrix: `README.md` and `docs/FINDINGS.md`.
- Injected bugs: the table in `docs/HARNESS.md` has every mutant, with the reason for each one that
  did not run or was detected in no search. The counts are below.
- Cost: `docs/COST_MODEL.md` and `docs/BENCHMARKS.md`.

Counts of the injected bugs:

<!-- generated:mutant-counts -->
28 are defined and 27 ran (not B13). Of these, 25 were detected in at least one search by an invariant they were expected to violate, and 2 in none. The lowest rate above zero is 2 of 20. The unmodified engine violated an invariant in 0 of 20 control searches.
<!-- /generated:mutant-counts -->

## Missed targets

Benchmarks (five runs each, median; the generated list is also in `docs/BENCHMARKS.md`):

<!-- generated:benchmark-missed-targets -->
- `rewrite.no_deletes` (Rewrite time per group, no deletes (decode, delete application and encode run in one streaming loop and are one stage)): measured 2.31x the floor; the target is at most 1.30. Missed.
- `memory.rewrite_over_baseline` (Rewrite peak RSS minus baseline peak RSS, in units of the target file size (32 MiB)): measured 4.18 x target file size; the target is at most 3. Missed.
<!-- /generated:benchmark-missed-targets -->

Other targets:

| Target | Measured | Notes |
|---|---|---|
| `check-fast` under 2 min | see the gates table | |
| `check` under 12 min | missed, see the gates table | ADR 0131 names the parts and the reason. No seed, read or step was cut to reach it |
| Soak of 1,000,000 steps or 6 hours with no violation | not met as a published result. The published soak is below this table | Three long runs were made and none is published: past measurements, the first recorded in the commit of 2026-12-14 and the others in 2026-12-15, for which no evidence file exists (the code they ran on was not recorded). (1) A six hour run on five workers: the host stopped it for lack of memory at about the six hour mark. The soak wrote its result only at the end then, so nothing of it exists. (2) A full six hour run on three workers: 167,881 steps, 2,624 seeds, 5 seeds with an I4 violation. All five were one false positive of the harness's own I4 rule, which counted files of a snapshot a running compaction had already committed as work in flight (ADR 0032, update). The reference engine had done nothing wrong. Fixed, with the minimized 16-step schedule in the fast gate and the five seeds as slow tests. (3) The rerun from the start on the fixed code: the host stopped it for lack of memory after about 2 h 45 min, at 66,115 steps and 1,032 seeds with no violation. Another project's build was using the memory. Its progress files are kept under `out/`. A soak no longer goes on from them: they do not say on which code they ran and how long they took, so the run has to start again with another `--out`. It was not started again without the owner's word |
| Model tier explores thousands of seeds per minute | not met; the steps per second of the published soak are below this table | Each step runs real file and catalog operations and is judged by two readers. The target was not approached |
| Mutant quick subset B01, B03, B06, B12 with 3 searches each | B01, B04, B09, B14 with two pinned seeds each | B06 and B12 alone were masked by the deletion proof when the subset was chosen, and a quick subset must fail when detection breaks. See `docs/reviews/tests.md` |
| At least two UI review rounds with no high or medium finding left | met. Before the theme, round 10 has none. For the themed UI, round 2 against the fixed rubric has none | `docs/reviews/ui-round-1.md` to `ui-round-10.md`, `theme-round-1.md`, `theme-round-2.md`. Neither theme round could read the small text of the tallest 390 px captures |
| Time-lapse frame time, 95th percentile, at most 33 ms at 1366x768 with 4x CPU throttling | met: 16.8 ms on the landing page and on the sample evidence, 16.7 ms on the published evidence (median 16.7 ms) | Measured on 2026-12-23 by itself after the final run, load average 5.6 at the start and 5.9 at the end. On 2026-12-15 it was 33.4 ms |
| Benchmarks with nothing else running on the machine | not met | Other work of the owner was running on the build machine during the published runs. `docs/BENCHMARKS.md` has the load average at the start of each suite. `docs/PUBLISHING.md` step 5 |

<!-- generated:soak -->
The published soak (`evidence/soak.json`): 42,443 steps on 663 seeds in 3,626 s, 11.7 steps per second, 0 violations.
<!-- /generated:soak -->

UI budgets are measured by `make e2e`, which prints one `budget:` line for each. In the final run, on
2026-12-23: JavaScript 97.4 KB for the explorer and 106.0 KB for the landing page of 110 KB gzip; fonts
57.7 KB of 70 KB; the published scenario 1.4 KB of 150 KB brotli; first frame 430 ms in the explorer
and 533 ms on the landing page of 1000 ms; processor time of a frame 1.82 ms and 1.86 ms of 3 ms.

## Request counts and latency changes of the finish pass

Counts are exact and do not depend on the machine. Times were taken under load and are five
runs, median (minimum to maximum). They are past measurements of the finish pass, recorded in
the commit of 2026-12-15, and are not taken again by a gate.

| Case | Before | After |
|---|---|---|
| Compaction of 32 groups in 32 manifests, GETs | 3201 | 286 |
| One group on a table of 88 manifests, manifest GETs in the commit phase | 88 | 1 |
| Input data file of 3.4 MB or 10.9 MB | 3 GETs and 1 HEAD | 1 GET |
| Delete file, GETs per file and group | 2 | 1 |
| Expiry plan on 32 snapshots, manifest GETs | 80 | 32 |
| Expire 16 of 32 snapshots, manifest GETs in cleanup | 48 | 32 |
| Orphan cleanup with 100 other tables in the catalog, `load_table` calls | 205 | 104 |
| Cleanup after 8 failed groups, manifest list GETs | 64 | 8 |
| Harness reference scan of 192 data files and 72 delete files, HEADs | 2064 | 264 |
| Harness, catalog `load_table` calls per step | 6.67 (6.22 to 8.56) | 4.38 (4.08 to 5.14) |
| PyIceberg adapter, process launches for discover and 4 requests | 5 | 1 |
| PyIceberg adapter, time for the same | 17.65 s (16.11 to 20.95) | 3.23 s (2.30 to 4.20) |
| Web app, evidence requests on load, and requests that miss | 8, 1 missed | 7, 0 missed |
| Plan over 2000 files, CPU time, ratio of medians to the decode floor | 2.02 | 1.43 |

The published plan ratio and the other benchmark results are in `docs/BENCHMARKS.md`.
`tests/engine/test_request_budget.py` holds the engine's counts.

## A warning in the soak log, classified

Past measurement, recorded in the commit of 2026-12-15; no evidence file holds the log of that run.
The six hour soak logged "could not delete unreferenced metadata file" 38 times (31 with a
transient and 7 with a permanent store error). It comes from the committer, which deletes
the manifests of an attempt the catalog definitely rejected, or of a build that a store
failure interrupted, and treats that delete as best effort. Classification: expected under
an injected fault, not a leak. `tests/engine/test_unreferenced_metadata_left_behind.py` and
`tests/harness/test_left_metadata.py` show for both call sites and both error kinds that the
files left behind are referenced by no snapshot, violate no invariant while they exist, are
kept by an orphan cleanup inside the grace window and are removed, exactly those files, by
one after it. Not done: the 38 files of the soak itself were not followed to their removal,
because the log does not name the seeds. A schedule that ends before an orphan cleanup past
the grace window still holds such a file at its end.

## Not under the harness

Code on the production path that neither tier of the harness exercises. Unit tests cover
these; the harness does not.

- `tidewater plan`, `explain` and `apply` through a plan file. The harness calls the engine
  through the `MaintenanceEngine` protocol, not through the command line.
- The audit log and `tidewater doctor --verify-audit`.
- Format v3 reading (deletion vectors, row lineage columns) beyond what the scenarios' v2
  tables need, and every refusal path for v3.
- `S3Store` against anything but the local gateway.
- For third-party engines: everything the model tier has and the engine tier has not (lost and
  late commits, store faults, clock skew, overlapping tables, misleading paths, a crash
  between two steps).
- Everything listed under "What the harness does not cover" in `docs/HARNESS.md`.

## Tables an earlier build wrote

Builds from before 2026-12-22 declared
that manifest field as a list of long. Iceberg's Java library, and so Spark, cannot read such a
manifest once it holds an equality delete file. **Affected** is a format v2 table with equality
deletes of another writer, if a compaction or a dangling delete removal of such a build took some
delete files out of a delete manifest and left an equality delete file in it. The table was readable
before that run and is not after it. No row is lost: Tidewater, DuckDB and PyIceberg decode the
manifest correctly (PyIceberg does not scan tables with equality deletes at all). **To recognise it:**
Spark fails with `ClassCastException: Long cannot be cast to Integer`, and the Avro schema in the
header of the delete manifest has `"items": "long"` at `"element-id": 136`. **Repair:** upgrading alone
repairs nothing, because a manifest from which nothing is removed is carried unchanged. With the
present build,

    tidewater plan TABLE --ops compact,dangling --set delete_ratio_threshold=0 -o plan.json
    tidewater apply plan.json --yes

rewrites every data file a delete file applies to and drops the delete files, which costs the rewrite
of those data files. It repairs the current state of `main` only. Older snapshots stay unreadable for
Spark until they expire, and nothing here repairs a tag or another branch. No operation rewrites
manifests alone. Manifests without equality deletes carry the wrong type too; Spark reads them.
A stricter reader may refuse them (reported for iceberg-cpp, not tested here), and they are corrected
only when an operation happens to rewrite them (ADR 0133).

## The live site

<https://tidewater.ashyato4.workers.dev/>, since 2026-12-23, on Cloudflare. On that day a script opened the six pages
at two sizes in two themes, the seven scenarios, all 28 squares of the matrix and the old addresses in
Chromium, and loaded each a second time. No page had an error in the console or a failed request, and
none asked another host for anything. A frame around the site is refused. The site does not follow
`main` by itself: `docs/PUBLISHING.md` has the commands that deploy it again.

## Never run

- The GitHub Actions workflows `.github/workflows/gate.yml` and `nightly-conformance.yml` on
  GitHub. They are linted, and the head of each file says which steps were run locally.
  The actions in them are pinned by version tag, not by commit hash.
- Any cloud object store. Cloudflare R2 runs exist only behind environment variables and
  were not attempted.
- Spark in the engine tier: not as an engine, and not as a reader there. It reads the model tier and
  is a baseline of the published benchmark (ADR 0133).
- PyIceberg's integration tests for the prepared upstream patch (they need Docker). See
  `docs/UPSTREAM.md`.
- Engines at any version other than the one in `docs/FINDINGS.md`.

## Matrix cells that are not a pass

`docs/FINDINGS.md` has the context. "Report pending" means that the details are withheld.

<!-- generated:matrix-exceptions -->
| Scenario | Engine | Tier | Status | Reason |
|---|---|---|---|---|
| merge-pressure | zamboni | engine | not_exercised | the subject of the scenario did not occur: not seen: a dangling-delete removal committed a snapshot (dangling:committed); no invariant violated in 48 steps; maintenance runs ended: 1 committed, 2 nothing-to-do, 1 unsupported (not offered: compact) |
| ambiguous-commit | zamboni | engine | finding | report pending |
| race-the-merge | iceberg-go | engine | not_exercised | the subject of the scenario did not occur: not seen: a compaction that had work ended after a writer committed during it (compact:raced); no invariant violated in 23 steps; maintenance runs ended: 2 committed, 1 failed, 1 nothing-to-do |

Cells that pass: tidewater 7 of 7, zamboni 5 of 7, pyiceberg 7 of 7, iceberg-go 6 of 7.
<!-- /generated:matrix-exceptions -->

## Known inaccuracy in the published documents

When one maintenance run commits more than once (compaction commits one snapshot per
partition group), its step in a scenario or playback document carries the file counts and
the snapshot of the last commit only. The file lists of each frame are complete, and the web
app narrates a frame from the difference between two frames, so what it shows is right; a
reader of the JSON who adds up `added_data_files` over the steps gets too little.

## Review findings left open

Each review under `docs/reviews/` ends with a table of resolutions. Left open:

| Review | Finding | Why |
|---|---|---|
| security | L4 error text can carry catalog URIs | Reasons of third-party tools are published as recorded, with the home directory cut (`harness/publictext.py`). Catalog URIs of the local stack remain |
| security | L5 sandbox details | The sandbox is a subprocess with a scrubbed environment, not a kernel boundary. The threat model says so |
| spec | L1 path-scoped position deletes are checked against the partition | The spec text is followed; the Java implementation differs on malformed tables. ADR 0011 |
| spec | L4 an ancestor of a tag that is on no branch expires regardless of age | A retention decision left as it is. ADR 0023 |
| quality | L6 monotonic time read directly for durations | The determinism guard allows `perf_counter_ns` for durations only. L1 (adapter duplication) and L2 (test fixtures written twice) of that review are fixed by the finish pass |
| tests | M3 the proof's reachability check is detected by no search | Stated in `docs/HARNESS.md` and ADR 0035 |
| UI | The low findings of `docs/reviews/ui-round-10.md` that the theme did not touch, and L-1 to L-7 of `docs/reviews/theme-round-2.md` | Listed with a reason each in `docs/design/THEME.md`, "Open review items". None is high or medium |
| final-latency | M8 object-store requests are issued one after another | Concurrent requests would break the fixed request order the model tier depends on. Measured cost in ADR 0104 |
| final-latency | L3 a compacted file keeps one row group per input batch | Changing it changes the bytes and sizes of compacted files in every scenario document |
| final-latency | L6 all top-level documents load at startup; L7 a pointer move measures the canvas | Partly fixed: two rounds of loading, layout kept between draws. The strip on every view cites those documents, and a cached canvas box can go stale when a banner appears (ADR 0082) |
| final-solid | M1 `World` has about fifty methods | The copied handler bodies and the private reads are gone and a test holds the extension points. The full split moves every line a conformance result passes through, in both tiers, and the engine tier has no byte-level guard. ADR 0095 |
| final-solid | M6 published documents are `dict[str, Any]` in the harness and the benchmarks | `report/types.py` is generated from the schema and used by the report builder. The document builders of the harness and the benchmarks do not use it yet |
| final-reuse | L6 three schema fields are free strings | Enumerating them changes the report schema, which the finish pass kept unchanged |
| harness | The moved-path DuckDB query sits in `harness/readers.py`, beside the adapter's own query | Found while fixing the directory leak. About ten lines to move into the adapter's reader |
| H4 | The harness's `World` class is not split, the option groups of ADR 0096 are not reviewed, and `bench/` keeps a second copy of the four-object test stack | Cut by the owner on 2026-12-22 to finish in time. It changes structure only and no result |
| harness | A held engine-tier run leaves its gate when the engine's client gives the parked request up, which happens on a slow machine | ADR 0129. The cell is reported as not run, with the maintainer and how its run ended. A longer request timeout for Zamboni helped a parked delete and not a parked upload, and it changes the client under test |
| final-solid | L3 remainder: `outcome`, `via`, `relation` and `variant` are still strings in `harness/ops.py`, `harness/world.py` and `harness/worldops.py` | Tier, cell status and lane are enums now. The outcome of a step is either an `OutcomeKind` value or one of the harness's own words (`ok`, `skipped`, `crashed`) and is published as written; one enum for both changes the type of every step handler for no change of a document |
| final-solid | L3: the engine tier decides "lists snapshots" by the engine's name | A declared capability is a new member of the `MaintenanceEngine` protocol that every adapter has to implement; one engine has it |
| final-reuse | L2: the invariant titles are written in `web/src/format/invariants.ts` and in `docs/HARNESS.md` | The unused Python table is deleted. The TypeScript table is keyed by the generated id type, so a missing id fails the build; the wording of the two can still differ |
| final-reuse | M3 remainder: `bench/model.py` and `tests/support/env.py` both build the store, catalog and committer stack | ADR 0122: the two environments share the day layout and nothing else; the four lines stay |
| final-reuse | L1 remainder: every table of `meter/price_tables.toml` repeats the class of each operation | A price table is a record of one provider's page and is read as a whole; the default mapping is used only where no table is given |

## Tests that fail now and then

Two tests in `tests/stack/test_proxy.py`, the tests of the recording S3 proxy, are intermittent. On
2026-12-23 the fast tests ran six times on the same code, between 02:55 and 06:37 UTC. The fourth run
failed in the first test below and the fifth in the second. The other four passed. Neither test is
repaired, so `make check-fast` can fail in one of them without a fault in the change under test.

| Test | What failed | Repeated afterwards | Cause |
|---|---|---|---|
| `test_requests_are_recorded_by_client_label` | The list of recorded requests held a HEAD where the test expects the GET sent before it | Passed 25 of 25 times alone, and in 24 of 24 runs of the file, four at a time | Known. The proxy records a request after it has answered it, so a client can send the next request, on another connection, before the first is on record. A script that delays the first record by 0.2 s gives the wrong order, with the same requests and bytes. Other tests of the file that check an order, such as `test_set_operation_relabels_a_client`, can fail the same way; none was seen to |
| `test_unreachable_upstream_is_not_metered` | The proxy should answer 502 when nothing listens behind it. The client got no answer in 20 s | Passed in 24 of 24 runs of the file, four at a time | Unknown. It is not shown whether the test or the proxy is at fault |

Could either affect a published result?

- **The order of the records: no.** The matrix and the benchmarks wait until every request under way is
  on record. Then they count requests, add up bytes and look up deleted files by name, and none of that
  depends on the order. `make engine-smoke` does replay the records in order, so a wrong order could
  fail a good run there. It passed.
- **The missing answer: it could, and this is not ruled out.** If the proxy can lose an answer, a step
  could fail, a measurement could be too slow, and a cell could end as not exercised or not run. A
  reader that fails twice is reported as a violation. Lost rows would not look present, because a read
  without an answer returns no rows. A forbidden delete could be missed: that check uses the
  proxy's records, and a delete that the store never answered is not on record.
- **What the published evidence shows.** Without the time the harness adds itself, no two steps in the
  27 playbacks are more than 7 s apart. The five run times of each engine in the benchmarks differ by
  less than 3 s. No failed maintenance step in a playback names a request to the S3 proxy that timed
  out.
- **What it cannot show.** One cell has no playback. A query time is a median of three, which hides one
  slow execution. A read that fails is tried once more and the first failure is not recorded, because
  reads through this proxy timed out now and then on a loaded machine (ADR 0036). Whether that has the
  same cause is not known.

## Left for the owner

`docs/PUBLISHING.md`: publish the reported finding when its details may be public, take the benchmarks
again on a quiet machine, check the upstream items on the day, run the workflows once by hand.
