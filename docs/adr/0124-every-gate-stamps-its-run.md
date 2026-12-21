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
- The result is `pass`, `fail`, `skipped` or `interrupted`. A gate is `skipped` when its command
  succeeded and the output it keeps as `<gate>.txt` has a line that starts with `skipped:`. The
  stamp of a gate made of gates lists its skipped parts, and the table shows them beside its
  result. The exit status is always that of the command, so `make check` passes without the stack.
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
- Counts are read from the files the tools write (junit, coverage, vitest, jscpd, Playwright, and
  `tidewater check --summary`). A file counts for every gate during whose run it was written, so
  a gate made of gates needs no list of its own. A file that cannot be read is named in the stamp.
- `make status` fills the gate table of `docs/STATUS.md`. It reports a gate only when its run
  finished on a clean tree with the code of the current commit; any other gate is "not run on
  the current code". The region also holds the tree ids, so
  `tests/tools/test_gates.py::test_status_reports_no_gate_that_ran_on_other_code` can judge the
  file in a clone that has no `out/`. It ends with the reported stamps in a comment, and the same
  test makes the table from them again, so an edit of the table by hand fails.

## Rejected alternatives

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
