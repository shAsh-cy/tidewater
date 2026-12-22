# 0131: The tests run in tiers, in parallel and in memory

Status: accepted

## Context

`make check-fast` took 28 min 11 s and 831 s of CPU time on the commit of 2026-12-22, against a target of
2 minutes. The Python tests were 23 min 52 s of it, in one process. Nobody waits for such a gate.

Where the time went, measured with `--durations`, cProfile and the CPU time of each test:

- Two tests of the soak command ran whole seeds of 60 steps: 237 s of wall time, 143 s of CPU.
- The other tests of `tests/harness` that run worlds took about 195 s of CPU.
- SQLite waits for the disk at every commit of a test catalog. The 38 tests of
  `tests/engine/test_compaction.py` took 60 s with their files on disk and 32 s in memory.
- Every read through DuckDB in the engine and Iceberg tests loaded the extension again, 0.4 s of
  CPU each.
- Lint took 58 s of CPU, 35 of them ESLint with types, whether or not a web file had changed.

The machine is shared: its load average was 15 to 29 on 6 cores during the measurements, so CPU
time is given beside wall time.

## Decision

- Every test has one tier: `fast`, `model`, `engine` or `slow`. A test that names none gets its
  tier from `tests/conftest.py`: `model` when it uses the DuckDB reader of the harness fixtures, on which
  every world in a test depends, and `fast` otherwise. Two tiers on one test stop the run.
- `check-fast` runs `fast` (gate `test-fast`). `check` runs `fast` and `model` with coverage (gate
  `test-py`), under the same thresholds as before. `full` adds `slow` and `engine`. `date_shift` is not a
  tier: it marks the three slow tests that `check` runs as a gate of their own.
- Pytest runs on four workers of pytest-xdist, which take tests from each other when idle.
- The files of a run are in a directory of its own below `/dev/shm`, unless `TMPDIR` is set. The
  next run removes those of runs that have ended. The engine tier keeps its files on disk.
- `tests/conftest.py` records the CPU time of each test in the junit file, and
  `tools/check_test_times.py` fails the gate when one takes more than its tier allows. The limit is
  CPU time, because the wall time of a test follows the load of the machine.
- The parts of a gate that take nothing from each other run side by side: lint and types, then the
  tests and the duplication check. The later group does not start when the earlier one failed. A
  part counts only the files its own tools wrote (ADR 0124).
- `lint` and `typecheck` keep a cache of ESLint, Prettier, tsc and mypy, unless `CACHE=no`. `check` runs them
  with `CACHE=no`, so what is merged rests on no cache, and the stamp of each part says how it ran.
- `tidewater check --workers` shares the scenarios and seeds of a check between processes, with the
  output and the documents of one process. `harness-smoke` uses three, beside the two long tests of
  `date-shift`.
- The PyIceberg reader of the harness works out the schema of a file layout once, and gets each file as
  an Arrow buffer. It still reads every file on every scan (ADR 0034).
- Files that `npm run gen` makes are replaced by a rename. Each browser run has its own site,
  results directory and port.

## What moved from check-fast to check

These tests still run in `check`, which ran them before as part of `check-fast`.

| Tests | Number | Reason |
|---|---|---|
| `tests/harness`: the tests that use `make_world`, `run` or `duckdb_reader`, `TestCheck`, `TestSoak`, one of `TestMachine`, `test_one_mutant_is_found_and_the_control_is_clean` | 159 | they run worlds of the harness |
| `tests/cli/test_harness_commands.py`: the two soak commands, the check of a scenario, the check with the state machine | 4 | a command end to end over worlds |
| `tests/bench/test_suites.py`: the quick suites, one suite through the command line | 2 | benchmarks end to end |
| `tests/stack/test_stack.py`: the tests that start a stack of stand-in services | 13 | each starts processes |
| `tests/adapters/test_engines.py`: the tests that start a driver | 5 | processes and waits of up to 9 s |
| `tests/adapters/test_config_duck_sandbox.py::test_timeout_kills_the_whole_process_group` | 1 | starts processes and waits for a time limit |
| `tests/tools`: the four tests that a check finds nothing in the repository | 4 | `lint` runs the same four checks in the same gate |

`test_full_engine_comparison_once` moved from `slow` to `engine`: it starts the stack. `test-slow`
no longer runs the `date_shift` tests, which `full` runs through `check`.

## Can a cached run pass when it should not?

Each fault was put into a tree the caches knew as clean.

| Change | ESLint | Prettier | tsc | mypy | ruff, import-linter |
|---|---|---|---|---|---|
| an installed package changed, the lock file not | **passed** | not tried | found | found | not tried |
| a rule or an option changed | found | found | not tried | found | not tried |
| a file that another imports is gone | found | not tried | found | found | not tried |
| a fault, the clean state, the same fault again, as when branches are switched | found | not tried | found | found | not tried |
| a fault in a file with its old time | found | not tried | found | found if its size differs, else **passed** | ruff **passed** |

The cache of ESLint now belongs to the list of installed packages too, which npm writes at every
install; a package edited by hand under `node_modules` is still not seen. Ruff and import-linter
no longer use a cache: they take under a second without. mypy has no setting that goes by content
alone, so that gap stays in `check-fast`, and `check` does not have it.

Python's bytecode is such a cache too: a source with the size and the second of the one before is not
compiled again. `check` therefore gives its parts a new bytecode directory, below that of the run. Reading
in all tests of `test-py` on four workers takes 10 s of CPU more with it, and 18 s of wall time (median
of three, load 18 to 21); the later parts use what the first ones compiled. `check-fast` keeps the
bytecode of earlier runs, and so do the parts of `full` that are not in `check`.

## Steps that write what others read

Two steps may run side by side only if neither writes what the other reads. These are all the pairs
in the gates.

| Written | Read | Order |
|---|---|---|
| `npm run gen`: `web/src/generated`, `web/public/evidence` | ESLint, `tsc`, Vitest, the build of the site, the search for withheld details | a prerequisite of `lint`, `typecheck` and `test-web`. `check-fast` and `check` run it before all of their parts, which then write nothing, because a file that has its content already is left alone. The build runs it itself |
| the build of the site and of the page of the water | the browser tests, the search of each site | one after the other in `e2e` and `screenshots` |
| the reports of pytest: times, coverage | `check_test_times.py`, `check_coverage.py` | in the same gate, after the tests |
| the answer of `engine_smoke.py` | the check for `skipped:` in `engine-required` | in the same pipe, then after it |
| the counts and stamps of the parts | the wrapper of the gate made of them (ADR 0124) | when the gate has ended |
| `uv run`: the environment, when `pyproject.toml` changed | every Python step | the wrapper is started by `uv run` before any part |
| `mutants-full`, `engines`, `bench`, `soak`, `report`: `evidence/`; `bench` and `report` also README and docs | `evidence-budget`, the searches for withheld details and for paths of this machine, `screenshots`, `linkcheck` | `full` runs one after the other, and takes the first three again after `report`: those of `check` saw the evidence from before |

`lint` and `typecheck` used to run side by side while `lint` generated: `tsc` could pass on the types
of an older schema. Nothing else that runs side by side is such a pair: `harness-smoke`, `date-shift`,
`mutants-quick`, `test-py`, `test-web` and `dup` write only below the directory of their run and in
temporary directories, and jscpd does not read `src/generated`.

## What the two soak tests no longer cover

`test_soak_runs_and_publishes` and `test_soak_with_two_workers_uses_separate_processes` ran seeds 1 and
10,000,001 of a soak with 60 steps, and now run seeds with 10. That the command asks for 60 is
now an assertion. Schedules of 60 steps with faults run in `harness-smoke`, 25 of them,
through the same scheduler, engines and readers. What no other part of `check` runs is a schedule of
60 steps in which PyIceberg makes a tenth of the appends: `date-shift` has one of 30 steps with
four tenths. `make soak`, in `full`, runs the real length.

## Rejected alternatives

- More workers. Each takes about 400 MB, the machine has 11 GB for everything that runs on it, and
  its cores are busy already. The peak of `check-fast` with four is 2.4 GB.
- Vitest without isolation, or in VM threads. The first lets one test file see the state of
  another; in the second one test failed.
- Turning the garbage collector off during tests. It gained nothing.
- The files of `harness-smoke` in memory. Three seeds took 84 s of CPU against 82 s on disk, and
  170 s of wall time against 190 s, which is within what the load changes.
- A limit on wall time per test. It fails on a busy machine and passes on an idle one.

## Consequences

- `check-fast` takes about 2 minutes with warm caches, and 240 s of CPU instead of 831 s. The time
  follows the load, in five runs each: 1 min 34 s to 1 min 53 s at 22 to 29, and 2 min 4 s to 2 min
  43 s at 28 to 34, with 20 more tests. The first run in a new worktree takes about 4 minutes, because
  lint and types start without a cache.
- `check-fast` no longer measures the coverage of the Python tests. `check` does.
- Open: `check` does not reach its target of 12 minutes on this machine as it is loaded, and no seed,
  read or step is cut to reach it. Its parts, measured one group at a
  time at a load of 19 to 37, add up to about 24 minutes without the browser tests:

  | Group | Wall | CPU |
  |---|---|---|
  | `lint`, `typecheck` without a cache (median of five) | 1 min 58 s | 117 s |
  | `test-py`, beside it `test-web` and `dup` (measured apart: 1 min 1 s and 5 s) | 7 min 16 s | 555 s, 81 s, 2 s |
  | `harness-smoke` beside `date-shift`, then `mutants-quick` | about 14 min | 1,266 s, 111 s |
  | `engine-smoke`, `evidence-budget` | 36 s | 17 s |

  That is 2,150 s of CPU. In 12 minutes it needs three of the six cores the whole time, and the
  worlds got one and a half. What is left is work: `harness-smoke` (about 750 s of CPU),
  `test-py` and `date-shift` (about 480 s). The harness reads every new snapshot with
  three readers, and of 54 s of CPU for a seed the PyIceberg reader took 25, DuckDB 13 and the reference
  reader 8. The change of the PyIceberg reader brought the seed from 54.6 to 49.1 s of CPU (medians of five).
- A race in a test shows more often beside other work. One in `TestGate` of
  `tests/harness/test_engine_parts.py` was there before: it took a thread for ended as soon as a
  request was at the gate, and failed 22 times in 400 calls. It now waits for the end.
- Old caches of ESLint stay in `web/node_modules/.cache/gates` until the next `npm ci`.

## The 50 slowest tests

Wall time before is from `make check-fast` on 2026-12-22, one process, files on disk. That run did
not record CPU time per test; the column is from a run of the same tests on four workers, before
the changes to their setup. The times after are from `make test-py` on this branch, four workers with coverage.

| Test | Tier | Before, wall s | Before, CPU s | After, wall s | After, CPU s |
|---|---|---|---|---|---|
| `cli/test_harness_commands::test_soak_runs_and_publishes` | model | 127.9 | 55.2 | 9.4 | 5.4 |
| `cli/test_harness_commands::test_soak_with_two_workers_uses_separate_processes` | model | 108.7 | 88.2 | 11.7 | 10.2 |
| `bench/test_suites::test_quick_model_suites_publish_valid_evidence` | model | 25.6 | 6.7 | 17.6 | 7.1 |
| `harness/test_tools::TestMinimize::test_minimize_drops_what_does_not_matter` | model | 23.6 | 4.8 | 12.6 | 5.8 |
| `harness/test_tools::TestSchedulerAndDeterminism::test_scheduler_finds_a_dishonest_engine` | model | 22.7 | 9.2 | 22.3 | 10.9 |
| `harness/test_mutants::TestMutants::test_one_mutant_is_found_and_the_control_is_clean` | model | 20.6 | 13.7 | 19.4 | 13.4 |
| `harness/test_tools::TestSchedulerAndDeterminism::test_same_seed_same_run_in_fresh_directories` | model | 20.5 | 8.4 | 20.5 | 9.7 |
| `harness/test_tools::TestSoak::test_violation_stops_the_soak_and_keeps_the_warehouse` | model | 19.9 | 7.9 | 20.9 | 10.4 |
| `harness/test_tools::TestCheck::test_failing_check_keeps_evidence` | model | 19.8 | 5.7 | 19.5 | 7.0 |
| `harness/test_reference::TestReferenceEngine::test_every_motif_runs_and_the_reference_engine_stays_clean` | model | 17.3 | 6.0 | 22.0 | 8.4 |
| `harness/test_reference::TestReferenceEngine::test_directed_search_is_clean_and_repeats` | model | 16.5 | 5.6 | 15.3 | 7.7 |
| `harness/test_tools::TestSchedulerAndDeterminism::test_different_seeds_give_different_interleavings` | model | 13.3 | 5.1 | 13.1 | 6.1 |
| `cli/test_harness_commands::test_check_runs_the_state_machine_when_asked` | model | 13.0 | 3.6 | 10.0 | 4.6 |
| `harness/test_reference::TestReferenceEngine::test_every_operation_commits_work_in_some_scenario` | model | 12.1 | 4.0 | 12.1 | 5.7 |
| `harness/test_tools::TestSoak::test_bounded_by_steps_and_resumable` | model | 11.7 | 4.1 | 11.6 | 5.1 |
| `harness/test_tools::TestSchedulerAndDeterminism::test_seeded_run_passes_on_the_correct_engine[microbatch]` | model | 11.0 | 4.3 | 10.0 | 5.7 |
| `harness/test_tools::TestSchedulerAndDeterminism::test_seeded_run_passes_on_the_correct_engine[mixed]` | model | 9.8 | 4.0 | 9.9 | 4.9 |
| `harness/test_tools::TestCheck::test_passing_check` | model | 9.7 | 3.6 | 10.0 | 4.5 |
| `harness/test_reference::TestReferenceEngine::test_every_scenario_exercises_its_subject[merge-pressure]` | model | 9.6 | 3.6 | 10.8 | 4.7 |
| `adapters/test_engines::test_a_driver_that_does_not_answer_is_killed_and_the_next_request_starts_another` | model | 9.2 | 0.0 | 9.1 | 0.0 |
| `harness/test_reference::TestReferenceEngine::test_every_scenario_exercises_its_subject[race-the-merge]` | model | 8.7 | 3.0 | 8.9 | 3.8 |
| `harness/test_scenarios::test_crash_and_ambiguity_show_in_the_timeline` | model | 8.1 | 3.0 | 9.8 | 3.8 |
| `harness/test_tools::TestCheck::test_a_clean_scenario_that_missed_its_subject_is_not_a_pass` | model | 7.7 | 3.2 | 8.0 | 3.8 |
| `harness/test_scenarios::test_race_the_merge_is_refused_by_validation` | model | 7.6 | 2.6 | 8.5 | 3.4 |
| `harness/test_scenarios::test_correct_engine_passes[race-the-merge]` | model | 7.4 | 2.7 | 8.8 | 3.5 |
| `harness/test_reference::TestReferenceEngine::test_curated_scenarios_pass[race-the-merge]` | model | 7.2 | 2.1 | 5.6 | 3.1 |
| `harness/test_reference::TestReferenceEngine::test_every_scenario_exercises_its_subject[ambiguous-commit]` | model | 7.1 | 2.1 | 5.9 | 2.7 |
| `engine/test_engine::test_the_same_seed_and_clock_give_the_same_plan_hash_and_file_names` | fast | 6.9 | 1.0 | 3.2 | 1.6 |
| `stack/test_stack::test_stack_survives_a_service_that_ignores_its_stop_signal` | model | 6.7 | 0.8 | 6.7 | 0.8 |
| `adapters/test_engines::test_requests_at_the_same_time_run_side_by_side_and_later_ones_reuse_the_drivers` | model | 6.3 | 0.0 | 6.1 | 0.0 |
| `cli/test_harness_commands::test_check_runs_a_scenario_against_the_reference_engine_and_publishes` | model | 6.2 | 1.8 | 4.5 | 2.2 |
| `harness/test_virtual_time::TestEveryTimeIsVirtual::test_no_stored_object_is_dated_by_the_wall_clock` | model | 6.2 | 1.9 | 4.9 | 2.4 |
| `adapters/test_engines::test_the_version_is_read_once_per_sandbox_and_the_driver_starts_at_the_first_request` | model | 6.1 | 2.9 | 5.6 | 2.9 |
| `harness/test_tools::TestRepro::test_emitted_script_reproduces_the_failure` | model | 6.0 | 2.8 | 6.5 | 3.0 |
| `harness/test_virtual_time::TestEveryTimeIsVirtual::test_each_snapshot_carries_the_virtual_time_of_its_commit` | model | 5.6 | 2.0 | 6.8 | 2.9 |
| `harness/test_tools::TestRepro::test_a_fixed_engine_no_longer_reproduces` | model | 5.6 | 1.8 | 4.3 | 2.1 |
| `harness/test_scenarios::test_correct_engine_passes[merge-pressure]` | model | 5.4 | 2.1 | 7.8 | 3.0 |
| `harness/test_reference::TestReferenceEngine::test_curated_scenarios_pass[ambiguous-commit]` | model | 5.2 | 1.2 | 3.9 | 1.7 |
| `adapters/test_engines::test_pyiceberg_engine_end_to_end_on_a_local_catalog` | model | 5.0 | 2.0 | 4.8 | 2.3 |
| `harness/test_scenarios::test_correct_engine_passes[ambiguous-commit]` | model | 5.0 | 1.7 | 4.9 | 2.1 |
| `bench/test_suites::test_one_suite_through_the_command_line_and_docs_refresh` | model | 4.9 | 0.8 | 3.3 | 1.3 |
| `harness/test_tools::TestSchedulerAndDeterminism::test_seeded_run_passes_on_the_correct_engine[cdc]` | model | 4.8 | 1.6 | 4.0 | 2.0 |
| `harness/test_scenarios::test_correct_engine_passes[branch-and-tag]` | model | 4.7 | 1.4 | 4.1 | 1.8 |
| `harness/test_scenarios::test_wrong_engine_fails_as_expected[race-the-merge-fresh_sequence-I5-also1]` | model | 4.6 | 1.5 | 5.5 | 2.0 |
| `harness/test_reference::TestReferenceEngine::test_curated_scenarios_pass[merge-pressure]` | model | 4.6 | 1.5 | 4.1 | 2.0 |
| `harness/test_reference::TestReferenceEngine::test_curated_scenarios_pass[branch-and-tag]` | model | 4.4 | 1.1 | 3.0 | 1.4 |
| `harness/test_reference::TestReferenceEngine::test_every_scenario_exercises_its_subject[fragment-and-heal]` | model | 4.4 | 1.2 | 3.8 | 1.7 |
| `harness/test_mutants::TestMutants::test_catalog_is_complete_and_every_patch_applies` | fast | 4.2 | 0.8 | 1.6 | 0.8 |
| `engine/test_apply::test_plan_and_apply_round_trip_through_the_plan_file` | fast | 4.2 | 0.9 | 1.9 | 1.2 |
| `harness/test_reference::TestReferenceEngine::test_every_scenario_exercises_its_subject[two-maintainers]` | model | 4.2 | 1.5 | 4.0 | 1.9 |
