# 0093: Where "now" comes from in the engine, the adapters and the benchmarks

Status: accepted

## Context

After the wall-clock leak in the model tier (ADR 0090) the rest of the code was searched for
behaviour that depends on the date: `src/tidewater/engine/`, `iceberg/`, `adapters/`,
`cli/`, `stack/`, `report/`, `meter/`, `harness/engine_world.py`, `bench/` and `tools/`.

## What was found

No library module outside `store/clock.py` reads the wall clock. `SystemClock` is
constructed only at the edges: the command wiring (`cli/wiring.py`,
`cli/stack.py`, `cli/check.py`, `cli/mutants.py`, `cli/soak.py`, `cli/report.py`), the
engine-tier world and check, `bench/__main__.py`, `bench/engines.py` and
`tools/engine_smoke.py`. Everything below takes the clock it is given:

| Behaviour | Where | "now" |
|---|---|---|
| Expiry by age, by time, default age, ref maximum age | `engine/expiry.py`, `engine/config.py` | `ctx.clock` |
| Grace window of orphan cleanup and of the deletion proof | `engine/orphans.py`, `engine/proof.py` | `ctx.clock`; file times from the store |
| Plan age at apply | `engine/planfile.py`, `engine/apply.py` | `ctx.clock` |
| Audit record time | `engine/compaction.py`, `dangling.py`, `expiry.py`, `deleter.py` | `ctx.clock` |
| Snapshot ages in table health | `engine/inspect.py` | `ctx.clock` |
| Snapshot time at commit, retry budget | `iceberg/committer.py` | the committer's clock |
| A cutoff time turned into an age for Zamboni and iceberg-go | `adapters/options.py`, `zamboni.py`, `iceberg_go.py` | the adapter's clock |
| Ages shortened by the time the harness advanced | `harness/engine_world.py` | the world's real clock |
| Process start timeouts | `stack/process.py` | the stack's clock |
| `generated_at` of published documents | `cli/published.py`, `report/build.py`, `bench/runner.py` | the clock passed in |
| Durations | `meter/meter.py`, benchmarks, soak | `time.perf_counter_ns`, a difference, not a date |

So no code change was needed here. What was missing were tests at another date.

## Decision

- `tests/engine/test_date_shift.py` runs the engine on the real `SystemClock` with the
  system clock frozen in 2001 and in 2041: expiry by age and by time, the default age, a
  ref's maximum age, the grace window, plan age, audit times and health ages.
- `tests/adapters/test_date_shift.py` does the same for the adapters' age arithmetic, the
  commands built for Zamboni and iceberg-go, what the engine-tier world hands each engine,
  and the published timestamps.
- The catalogs of the engine and catalog-layer tests are opened with the test clock.

## What cannot be injected

The third-party engines are separate programs that read their own wall clock, and the
services of the local stack stamp what they write. The engine tier therefore runs in real
time by design (ADR 0036), hands every engine that accepts an age an age, and hands
PyIceberg, which accepts only a time, a time counted back from the world's real clock at
that moment. A run of the engine tier does not depend on the calendar date, but it cannot
be replayed at a frozen one, and its evidence is not byte-reproducible.

The local store reports file times from the file system. With the real clock they agree
with it; a test that freezes the system clock must wrap the store in `VirtualClockStore`,
as the tests above do.
