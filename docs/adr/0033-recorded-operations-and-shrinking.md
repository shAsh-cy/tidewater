# 0033: Runs are recorded operation lists; Hypothesis stays in one module

Status: accepted

## Context

A failure has to be shrunk and turned into a script that reproduces it with nothing but the
`tidewater` package. Hypothesis is a development dependency in `pyproject.toml`, which this
workstream may not edit.

## Decision

Every driver (scenario, seeded scheduler, state machine) produces `Op` values, small
records with JSON-safe arguments, and applies them through `World.apply`. An operation
names its targets explicitly (keys, run number, engine index), and the world skips an
operation whose target does not exist. Any subsequence of a recorded list is therefore a
valid run.

- `harness/minimize.py` shrinks a failing list with delta debugging (ddmin), replaying
  each candidate in a fresh warehouse, until no single operation can be removed or the
  replay budget is used up.
- `harness/repro.py` writes `out/repro/<id>/` with the operations, the world settings and
  the engine factories as `module:function` names, plus a seven-line script that calls
  `tidewater.harness.repro.main`. Exit code 10 means reproduced.
- `harness/machine.py` is the only module that imports Hypothesis. It is not imported by
  any other harness module. Hypothesis shrinks its examples itself; the operations of the
  smallest failing example are handed back and go through the same reproduction path.
  Settings are fixed: no example database, no deadline, a seed from the caller.

## Rejected alternatives

- Reproduction scripts that replay a Hypothesis blob: they need Hypothesis at the same
  version and are unreadable.
- Importing Hypothesis in `scheduler.py` for generation: it would make `tidewater check`
  depend on a development dependency.

## Consequences

`tidewater check` and replay work without Hypothesis. The state machine needs it; if the
CLI is to offer the machine, Hypothesis has to become a runtime or optional dependency
(request to the lead). Delta debugging replays cost one warehouse each, so the budget is
capped (120 replays by default).

## Update after the test-quality review

The recorded operations now include `move-ref`, `drop-ref`, `rollback`, `plant`,
`drop-files`, `neighbour` and `hostile`, and `arm` carries `then`, `late_loads`, `action`
and `status` (ADRs 0038, 0039). They replay and shrink like the others. The mutant runner
shrinks on the mutant's expected invariant, not on any violation.
