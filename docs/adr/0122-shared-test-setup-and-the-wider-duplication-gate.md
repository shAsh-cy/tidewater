# 0122: Shared test setup lives in tests/support, and the duplication gate covers the tests

Status: accepted

## Context

docs/reviews/final-reuse.md M3: test setup was copied between packages, and `tests/`,
`bench/` and `tools/` were outside the duplication gate, so the copies could only grow.
Earlier fix passes removed most of them: one `Env`, one `ScriptedCatalog`, one
`SimulatedCrash`. What was left when this pass started:

- The shared pieces lived in the package that happened to need them first. The engine tests
  imported the table setup from `tests/iceberg/support.py` and `tests/iceberg/v3_support.py`;
  the Iceberg tests imported the meter double from `tests/store/recording.py`.
  `tests/engine/support.py` re-exported 13 names of other modules through `__all__`.
- The partition spec "day of the timestamp column" was written three times: in the harness
  workloads, in `bench/model.py` and in the test support, with the same field ids and the
  same name. `day_target` was written twice.
- jscpd at the gate's thresholds (60 tokens, 6 lines) over `src`, `web/src`, `tests`,
  `bench` and `tools`: 0.21 percent of lines before this change.

## Decision

- `tests/support/` holds what the tests of more than one package use: `tables.py` (schema,
  rows, the two independent readers), `env.py` (the warehouse of a test), `catalogs.py`
  (`ScriptedCatalog`), `meters.py` (`RecordingMeter`), `faults.py` (`ScriptedFaults`) and
  `v3.py` (format v3 fixtures). A test imports a shared name from there, not through
  another package's support module. `tests/engine/support.py` keeps what is about the
  engine (`Env` with the engine context, `FailNth`, `step_through`, `finish`) and exports
  nothing else.
- `src/tidewater/iceberg/days.py` holds `DAY_SPEC`, `DAY_FIELD_NAME`, `day_target` and
  `day_ordinal`. The harness workloads, the benchmark model and the tests read the layout
  from it.
- The `dup` target of the Makefile runs jscpd over `src`, `web/src`, `tests`, `bench` and
  `tools` with the same configuration and the same limit of 3 percent. Measured at the end of
  the pass that made this change: 0.21 percent of lines (12 clones of at least 6 lines: 3 in
  `src`, 9 in `tests`).

## Rejected alternatives

- One environment class shared by the tests and `bench/model.py`. The two build the same
  stack of four objects but differ in what they are for: the benchmark environment writes
  generated rows through DuckDB and prices its plans; the test environment writes literal
  rows and keeps every request. A shared base would be a class with two unrelated halves.
  The four lines that build the stack stay in both.
- `bench` importing from `tests`. The benchmarks produce published evidence and must run
  from an installed package without the tests.
- A lower jscpd threshold for the tests. At 30 tokens and 4 lines `tests` and `bench` are
  at 1.95 percent; most of what is left are call sequences of five lines in neighbouring
  tests, which a fixture would hide without saying more.

## Consequences

- A new double that two packages need goes into `tests/support/`; the gate fails when a
  copy of 6 lines appears instead.
- The day layout is part of the package, so a change of the partition field name is one
  edit, and it changes the model-tier evidence.
