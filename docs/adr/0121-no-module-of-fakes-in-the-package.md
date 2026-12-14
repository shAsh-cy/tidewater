# 0121: The package has no module of fakes

Status: accepted

## Context

`src/tidewater/core/fakes.py` held four classes and described itself as "in-memory
implementations of the core protocols, for tests and deterministic runs".
docs/reviews/final-solid.md L6: production code was built from it, so a reader of the
command line's wiring could not tell a test double from an intended collaborator. A grep
for imports of the module outside `tests/` found all four in use:

- `NullMeter`: `cli/wiring.py` and `cli/stack.py` (a command that is not metered),
  `harness/world.py`, `harness/engine_world.py` and `harness/testwriter.py` (the writers
  and readers of the harness, whose requests are not the engine's), `bench/engines.py`.
- `ManualClock` and `SeededIds`: `harness/world.py` and `bench/model.py`. The model tier
  runs on them on purpose: they are what makes its evidence the same bytes on every machine
  and date (ADR 0091). `iceberg/compat.py` uses both in the probe of the injected catalog
  that `tidewater doctor` reports.
- `InMemoryStore`: the probes of `iceberg/compat.py`, which run in `tidewater doctor`.

None of the four is only a test double.

## Decision

`core/fakes.py` is removed. Each class lives with the things it is one of:

- `tidewater.meter.null.NullMeter`, the null object of the `Meter` protocol.
- `tidewater.core.deterministic.ManualClock` and `SeededIds`. They are pure (a counter and
  a hash), so they stay in `core`, beside the protocols they implement; the system clock
  and the system id source, which do I/O, stay in `store`.
- `tidewater.store.memory.InMemoryStore`, beside `LocalStore` and `S3Store`.

Doubles that only tests use live under `tests/` (ADR 0122).

## Rejected alternatives

- Moving only `NullMeter`, as the review proposed, and keeping `fakes.py` for the rest.
  The module name would still be wrong for three production uses.
- Keeping `fakes.py` as a module that re-exports the four names for tests. Two import paths
  for one class, and nothing would stop production code from using the old one again.
- Putting `NullMeter` in `core/protocols.py`. That module holds protocols and the values
  they exchange, and no implementation.
- A second, test-only clock so that the model tier's clock is "real". There is one
  behaviour: a clock that moves when told.

## Consequences

- An import of `tidewater.core.fakes` fails. The 31 imports in the repository were rewritten.
- `store` now holds an in-memory store that production code reaches only through the
  probes. It has no clock of its own; it takes a `ManualClock`.
