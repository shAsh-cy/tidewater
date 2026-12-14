# 0096: A long list of optional parameters is one typed dictionary

Status: accepted

## Context

docs/reviews/final-solid.md M4 counts functions with more than five parameters. In the
harness the worst were constructors of operations and of published documents: `ops.arm`
took 13 (with a `noqa`), `documents.cell` and `documents.soak_document` 8, `ops.append` 6.
They are called from several hundred places in scenarios, directed searches and tests, by
keyword, and the keywords are what makes a scripted schedule readable:
`ops.arm(FaultKind.CONFLICT, then=[...], late_loads=2)`.

## Decision

Where the surplus parameters are optional and belong together, they become one
`TypedDict`, taken as `**options: Unpack[TheDict]`:

- `ops.FaultOptions` for `arm`, `ops.AppendOptions` for `append`;
- `documents.ScenarioFields`, `CellDetails` and `SoakTotals`;
- `timeline.StepFacts`, `minimize.MinimizeLimits`.

Call sites do not change, mypy checks every keyword and its type as before, and the
dictionary is the one place where the parameters are named and described.

Elsewhere the parameters moved to where they belong: `faults` is a field of
`CheckOptions`; the invariant I5 takes a `CommittedAt(snapshot_id, step)`; a soak seed
takes the site it works in; `HarnessWriter` no longer takes a meter it never used for
anything but a null one; `run_engine_script` takes the world it drives.

No function in `src/tidewater/harness/` takes more than five parameters, none is longer
than 40 lines, and the `noqa` on `arm` and the one on `build_machine` are gone. The state
machine's rules are a module-level class; `build_machine` makes a subclass that carries
the setup of one run.

## Consequences

- A typed dictionary gives no default values. The defaults are written where the
  dictionary is read (`options.get("count", 1)`), next to the use.
- The gate's `max-args` is still 8 for the repository. It can be lowered to 5 for the
  harness paths as they stand.
