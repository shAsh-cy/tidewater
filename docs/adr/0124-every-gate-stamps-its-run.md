# 0124: Every gate stamps its run

Status: accepted

## Context

`docs/STATUS.md` said by hand that `make check` had passed on the final code, with a time and
counts copied from its output. Nothing connected the sentence to a run, and nothing failed when
the code changed after it.

## Decision

- `make <gate>` runs the recipe of `<gate>.run` through `tools/run_gate.py`. The wrapper writes
  `out/gates/<gate>.json`: the commit, the git tree ids of `src`, `web/src` and `harness`,
  whether the tree was clean, the start time, the load average, the duration, the overridden make
  variables, the result and the counts. `check-fast`, `check` and `full` are gates made of gates, and each part has its own
  stamp.
- The stamp says `interrupted` from the start of a run to its end, and the Makefile removes the
  old stamp before the wrapper starts. A run that fails or is killed leaves no older pass.
- The result is `pass`, `fail`, `skipped` or `interrupted`. An exit status of 0 is not enough for
  `pass`: a tool that found nothing to do ends with 0 as well. `WORK` in `tools/run_gate.py` names
  for each gate the counts that show it ran something of what it exists to run. When one of them
  is zero or missing the result is `skipped`. A gate made of gates needs one part that passed.
  The wrapper runs no gate without a statement there. "What each gate must have run" below is the
  same list with the reasons.
- What a passed gate left out is named beside its result in the table: its skipped parts, and
  every count whose name ends with "skipped", "not run" or "missing". The Spark row of the
  benchmarks is one, by design.
- The exit status is always that of the command, so `make check` passes without the stack.
- `make -i` ends with 0 whatever failed. The flag is recorded with the overrides, and such a run
  keeps the result `interrupted`, so the table does not report it.
- The outermost gate makes a directory `out/runs/<id>/` and passes it on as `RUN_DIR`. The tools
  write their counts there, so two runs side by side do not read each other's. Each run holds a
  lock in its directory, which its command inherits. The next run removes all but the newest
  ten directories, and none whose lock is held.
- A stamp has the id of its run. A run writes its result only while the stamp still has its id,
  so of two runs of one gate the one that started last owns the stamp.
- Variables given to make, on the command line or for the sizes of a gate in the environment, are
  in the stamp. The table shows such a run as `make soak SOAK_SECONDS=5`, never as the plain gate.
- Two commits have the same code when the three tree ids are equal. An id is a function of the
  content, so the comparison works in a shallow clone and after the history was rewritten.
- `clean` is false when the tree had any uncommitted change at the start, or when the code,
  `tests/`, `tools/`, `bench/`, `web/`, the Makefile, `pyproject.toml` or `uv.lock` changed during
  the run, by an edit or by a commit.
- Counts are read from the files the tools write: junit, coverage, vitest, jscpd, Playwright, and
  for the commands of this repository a flat JSON file that `--summary` names. A file counts for the gate that
  writes it and for every gate made of gates during whose run it was written, so those need no list
  of their own. The parts of a gate run side by side (ADR 0131). A file that cannot be read is named in the stamp.
- `make status` fills the gate table of `docs/STATUS.md`. It reports a gate only when its run
  finished on a clean tree with the code of the current commit; any other gate is "not run on
  the current code". The region also holds the tree ids, so
  `tests/tools/test_gates.py::test_status_reports_no_gate_that_ran_on_other_code` can judge the
  file in a clone that has no `out/`. It ends with the reported stamps in a comment, and the same
  test makes the table from them again, so an edit of the table by hand fails.

## What each gate must have run

How each gate could end with 0 without its work, and the count that shows the work.

| Gate | How it could end with 0 without its work | What it must show |
|---|---|---|
| `lint` | It cannot: the wrapper stops at a commit without `src`, `web/src` and `harness`, so its tools have files | nothing |
| `typecheck` | It cannot, for the same reason; mypy and `tsc` fail when they find no file | nothing |
| `test-fast`, `test-py` | every selected test skipped (pytest fails when it selects none) | tests passed |
| `test-web` | every test skipped or to do | tests passed |
| `dup` | jscpd matches no file | files compared |
| `check-fast`, `check`, `full` | every part skipped | one part passed |
| `date-shift` | every test skipped | tests passed |
| `harness-smoke` | no scenario and no seed ran | runs |
| `mutants-quick`, `mutants-full` | no search ran, or every mutant is not applicable | searches of mutants |
| `engine-smoke` | the stack is not installed | rows the smoke read |
| `engine-required` | It cannot: a skip fails it | rows the smoke read |
| `e2e` | every browser test skipped (Playwright fails when it matches none) | tests passed |
| `evidence-budget` | `evidence/` is empty or missing | files measured |
| `test-slow` | every test skipped | tests passed |
| `test-engine` | the stack is not installed: every test skipped | tests passed |
| `engines` | the stack is not installed: every cell of the engine tier `not_run` | runs of the model tier, and cells of the engine tier that ran |
| `soak` | no seed finished | steps that are new in this run |
| `bench` | no suite gave a result, or every row of the engine comparison is `not_run` | results, and engine rows that ran |
| `report` | no evidence document exists | documents read |
| `screenshots` | every test skipped; a test that passes has written its file | tests passed |
| `linkcheck` | the documents hold no link | links checked |
| `guide-test` | the guide holds no command | blocks run |

`linkcheck` had been in that state: the documents name each other between backticks and hold no
markdown link to a file. It now checks those names too.

`tidewater soak` publishes only a run with a new step. It adds to earlier progress only where one
figure holds for both: each line of a progress file has a digest of the Python files of the package,
the number of workers, the start of its part of the soak and the time from there to the end of the
seed. The published seconds are the sum over the parts of the time to the last seed that any worker
finished, so a part that was killed counts up to that seed, in steps and in time. Progress of other
code, of another number of workers, or from before these fields is refused with a message, and `--out`
starts a new soak. The digest does not cover the versions of the dependencies. The gate `soak` keeps
its progress in the directory of its run and so always starts from nothing. A long soak that has to
survive a stop is started with `tidewater soak --out`.

`tests/tools/test_gates.py::test_a_gate_that_ran_nothing_of_what_it_exists_to_run_is_not_a_pass`
runs over the gates of the Makefile, and a gate without a statement fails it.

## Rejected alternatives

- Failing a gate that ran nothing: `make check` has to work on a machine without the stack.
- Reading "skipped" from the printed output of each tool. That was the first version. It covered
  one gate and missed `test-engine`.

- Comparing commit ids: every commit to the docs would make each gate stale, the one that
  publishes the table included.
- Committing the stamps: a second copy of what the table says.
- Reading the counts from the printed output: the wording belongs to the tools and changes.

## Consequences

- A change of `src`, `web/src` or `harness` fails the test while the table reports a gate. The
  fix is `make status`, which takes the gates out of the table until they have run again.
- A change of `tests/`, `tools/`, the lock files or the Makefile alone does not make a gate stale.
- Inside `make full` the gates after `engines` start on a tree in which `evidence/` has changed.
  Their own stamps are not clean and they are not reported. The stamp of `full` is.
- `make status` in a clone without stamps empties the table.
- The wrapper adds one Python start and a few git calls to each gate, about 0.2 s.
