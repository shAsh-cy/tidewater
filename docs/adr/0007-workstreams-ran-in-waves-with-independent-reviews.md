# 0007: Workstreams ran in waves, followed by independent reviews and one fix pass

Status: accepted

## Context

- The plan describes six workstreams built in parallel after the contracts in `core` exist:
  store and Iceberg core, engine, harness, meter with stack and adapters, benchmarks with the
  report builder, and the web app.
- Their real dependencies are not parallel. The engine needs the committer. The harness needs
  the engine and the adapters. Benchmarks need the engine, the meter and the stack.
- Building all six against the `core` protocols alone would have meant each one writing its own
  stand-in for the layers below it, and the stand-ins would have had to be removed again.

## Decision

- Wave 1: store and Iceberg core; the web app (against sample fixtures and the report schema).
- Wave 2: engine; meter, stack and adapters.
- Wave 3: harness (in two phases: model tier first, then mutants and the engine tier);
  benchmarks and the report builder.
- Each workstream worked in its own git worktree. The lead rebased each branch onto `main`,
  merged it fast-forward only, and ran the gate after every merge.
- After the code was integrated, four reviewers who had not written the code read it without
  write access: Iceberg spec correctness, security against the threat model, code quality,
  and test quality. A fifth reviewed the UI from screenshots only. Each review is committed
  under `docs/reviews/` with a resolution for every finding.
- All review findings for the engine, the committer, the stores and the adapters were fixed in
  one pass by one engineer, so that overlapping findings in the same functions did not produce
  conflicting edits.

## Rejected alternatives

- All six at once, as the plan describes: rejected for the stand-in cost above.
- Strictly sequential: rejected because the web app and the meter do not depend on the engine.
- One fix branch per review: the security and spec reviews both changed the committer's retry
  loop and the expiry commit; separate branches would have conflicted.

## Consequences

- Seams between workstreams of the same wave were not seen by either side until review. The
  quality review found the same concept defined twice in several places (the expiry age
  option, the cost shapes, the readers, the `file:` location parsers). See `docs/RETRO.md`.
- The harness was written before the reviews. Defects the reviews found that the harness had
  not found are listed in `docs/HARNESS.md` with what was added for each.
