# Retrospective

What was wrong in the plan or in early code, and what changed. Decisions are in `docs/adr/`;
this file is the list of things that did not go as intended.

## The plan against the specification and the tools

| Plan said | What was found | What changed |
|---|---|---|
| Rewrite v2 and v3 tables | PyIceberg 0.12.0 cannot write v3 manifests | v3 compaction and dangling delete removal are refused; invariant I6 and mutant B13 are not applicable. ADR 0005 |
| Position deletes apply across partitions when they name a path | The spec scopes a position delete to its partition and spec | The spec wins. ADR 0011. The Java implementation looks deletes up by path alone; the difference only shows on malformed tables |
| Deletion vectors and position deletes both apply | A deletion vector replaces position delete files for its data file | The spec wins. ADR 0011 |
| Determinism: same seed, same bytes | PyIceberg names `metadata.json` with `uuid4` and stamps snapshots with the wall clock | First: determinism was checked on names and verdicts only. That left two leaks, described under "Determinism, found late". Now: the SQL catalog and PyIceberg's snapshot producer take time and ids from the injected clock and id source (ADRs 0090 to 0093), model-tier locations name a fixed root (ADR 0097), and stored bytes are compared across dates and directories |
| Six workstreams in parallel | Their dependencies are a chain | Three waves. ADR 0007 |
| TypeScript latest | `typescript-eslint` does not support TypeScript 7 | TypeScript 6.0.3. ADR 0006 |
| Spark as a fourth engine | Not installed on the build machine at first | Installed later as an optional third reader in the model tier and as a benchmark baseline (ADR 0133). It found that our manifests declared `equality_ids` with a wrong type |
| `make check-fast` in two minutes | The Python tests alone take many times that on the build machine | It took 39 min 3 s in the commit of 2026-12-15. The tests now run in tiers and in parallel (ADR 0131), and `make status` puts the time of the last run into the gates table of `docs/STATUS.md` |
| Soak of a million steps or six hours | Model-tier throughput is in single steps per second, and the build machine is shared | The published soak is a ten minute run, recorded in the commit of 2026-12-15. Three long runs were made: the first was stopped by the host near its end and had written nothing; the second completed, and its five violations were one false positive of the harness's I4 rule, since fixed; the third, on the fixed code, was stopped by the host for lack of memory after about 2 h 45 min. Progress is now written per seed, with the code and the time, and a rerun on the same code resumes from it. See `docs/STATUS.md` |

## Defects that independent review found and the harness had not

The reference engine was built, tested to above 90 percent coverage and run under the harness
before four reviewers who had not written it read it. They found, with running experiments:

1. After an ambiguous commit, a different error on the next attempt was treated as a definite
   failure and the replacement files were deleted while the first commit could still land.
2. Snapshot expiry committed with only a table identity requirement. A tag created, or `main`
   moved, between load and commit was dropped with the snapshot and its files were deleted.
3. A rollback of `main` between two compaction groups let the second group drop a delete file
   the restored files needed: a deleted row came back.
4. Expiry on a table whose location overlaps another table's deleted the other table's files;
   the overlap check existed only in orphan cleanup.
5. On the local store a trailing-slash spelling of a live file passed the deletion proof as
   unreachable and the live file was removed.
6. The expiry option `older_than_ms` was an age in the reference engine and a timestamp in the
   harness and the adapters. Every harness expiry step against the reference engine did
   nothing and passed.

All six are fixed with regression tests (`docs/reviews/security.md`, `spec.md`, `quality.md`
list each finding with the date of its fix). The more important lesson is why the harness missed them.
`docs/reviews/tests.md` answers that: it could not express the conditions. It had no rollback
and no ref movement, one table, only well-formed paths, an ambiguous commit that had always
landed, and it took the expected content of the head from the table's own parent pointers, so
a lost or resurrected commit on `main` was invisible. `docs/HARNESS.md` lists what was added
and what is still not covered.

## Seams between workstreams

Workstreams of the same wave did not see each other's code. Review found the same concept
defined twice with different meanings:

- the expiry age option (item 6 above);
- two cost vocabularies, with an adapter between them that dropped the delete count, so the
  expiry cost prediction was far below the measurement. The lead's first fix added the missing
  term to the model and had no effect, because the planner never passed the count;
- prediction error computed with opposite sign and a different denominator in Python and in
  the web app;
- two reader implementations with different error contracts;
- three parsers for `file:` locations that disagreed.

A shared glossary of option keys and units in `core`, written before the second wave, would
have prevented the first three.

## Measurements that turned out to mean less than they appeared to

- The first mutant table counted any violation as a detection and its gate could not fail on
  a missed detection.
- Three mutants (B05, B06, B12) were not detected because the engine's own deletion proof
  stopped the wrong delete before it reached storage. That is a property of the engine, and it
  also means the harness was not testing the proof.
- In the first engine-tier matrix several `pass` cells had exercised nothing: orphan cleanup
  had work in no cell, some armed faults never fired, and one engine's expiry was never
  reached because an age of zero was converted to a cutoff and rounded back up to one day.
- Six findings against PyIceberg were one observation about Tidewater's own overwrite recipe.

Each of these is described with its resolution in `docs/reviews/tests.md`.

## The UI

Three review rounds from screenshots alone were needed, and each round's fixes introduced
regressions the next reviewer caught (`docs/reviews/ui-round-1.md` to `ui-round-3.md`). The
first render against real evidence showed an empty hero, because the harness and the page
disagreed on a file name, and a table far too small against its target file size to show
anything. Building the page against sample fixtures first was the right order; rendering real
evidence should have been part of the first round.

## Process

- Benchmarks ran while other work loaded the machine. Numbers taken under load are marked as
  such in `docs/BENCHMARKS.md`.
- Several gate runs covered only the final tree of a multi-commit branch. The history is
  linear and the tip of each merge passed the gate; not every intermediate commit was gated
  with the full suite.

## Determinism, found late

Two things in the model tier depended on where and when a run happened. Neither was found by
a test written for the purpose; both were found by accident.

- **The wall clock.** The harness's own writer committed some snapshots through PyIceberg's
  snapshot producer, which stamps them with real time. The model tier's clock starts at a
  fixed virtual instant. While real time was within a few days of that instant nothing
  showed. From about 2026-12-09 the crafted snapshot of the "misleading paths" motif counted
  as younger than the expiry cutoff, the expiry kept it, and one unit test began to fail. The
  soak, the only published run with appends through PyIceberg, had the same leak: its
  age-based expiry had less to remove.
- **The directory.** Table locations contained the run's temporary directory, so the sizes of
  metadata and manifests, and one reason string, changed with the length of a random path.
  Two runs of the same tree gave scenario documents that differed by a few bytes in their
  totals.

What changed: every time, id and name that PyIceberg produces on the harness's behalf is
injected through `iceberg/compat.py`; model-tier locations are `file:///tidewater/model/...`
whatever the real directory; a static guard (`tools/check_determinism.py`) fails the gate on
a wall clock, a random source, a temporary directory or a process id in the model-tier
packages outside an allow-list with reasons; and three tests marked `date_shift` run the
smoke set at two frozen dates and in two directories of different path length and compare
published JSON and stored objects. The fixed root exposed a third problem at once:
PyIceberg caches manifest-list rows per process by path alone, so two worlds of one seed
read each other's rows until the cache was cleared before each read.

One thing is still not injected: the 16-byte sync marker of Avro files that PyIceberg's own
producer writes comes from `os.urandom`. It is never read as data. The byte comparison
blanks exactly those bytes (ADR 0090).

### The mutant table before and after

The table was measured again on the fixed code with 20 searches per mutant. Every row is
the same as in the table published before the fix: the same count of detecting searches, the
same median steps, the same invariants. The reason is the date of the earlier measurement,
2026-12-06, when real time was still inside the window in which the leak changed nothing.
Measured a week later, the old code would have lost the five detections of B21+S01, which
rest on the misleading-paths motif. So the published numbers were right and could not have
been reproduced later; now they can be, on any date.

## The finish pass

- **Four audits after the build found three high findings.** Two were request counts: a
  compaction of 32 groups issued 3201 GETs where 286 suffice, and a commit that removed
  files fetched every manifest of the table. The benchmarks had not shown either, because
  the rewrite suite used one group and one manifest and the plan and orphan suites pinned
  the catalog. Exact request-budget tests now hold the counts. The third was the failing
  wall-clock test above.
- **A fix made a ratio worse before it made it better.** The first planning fix made the
  plan faster and the floor faster still, so the ratio to the floor rose. The ratio only
  fell under its target when the per-file conversion stopped decoding metrics it did not
  read.
- **A harness fix produced a false violation in a third-party engine.** Fewer table loads
  per step made the harness launch the second of two overlapping maintainers sooner. A
  parallel upload of the first then landed on the second's hold, the second ran unheld, and
  its snapshot was attributed to the first. The cell showed an I8 violation in 2 of 3 runs.
  The three-in-a-row rule kept it from being published as a finding, and reading the proxy
  log showed the engine's output had been correct. A second of silence kept the runs apart at
  first (ADR 0098). Now each maintainer has a proxy listener of its own (ADR 0129).
- **Merging without the gate broke main once.** One fix pass was merged on the strength of
  its own gate run, taken before another branch landed. A test file of that other branch no
  longer imported. It was repaired two merges later.
- **UI review converged once it had a fixed rubric.** Ten rounds without one each found
  something new. Two rounds against `docs/design/REVIEW_RUBRIC.md` ended with no high or
  medium finding. The one high finding of the first of them was a fault of the screenshot
  harness, which served a sample scenario under a published file's name.

## The engine smoke could have passed without running

`tools/engine_smoke.py` ends with status 0 when the service stack is not installed and prints
a line that starts with `skipped:`. `make check` read only the status, so a gate on a machine
without the stack would have been reported as a pass, with the engine smoke in the list of
what passed. Only `make full` looked for the line. The fault was found on 2026-12-21 by the
test of the gate stamps, not by anybody reading a gate result.

Every engine smoke result in the documents was then checked for a hidden skip. None was one,
so no result had to be corrected:

- `docs/STATUS.md` made two claims: the `make check` of 2026-12-06 and the one of 2026-12-15.
  The recorded output of the first has the line `engine smoke: ok`. That line was not kept
  for the second. What was kept has a retry message between the quick mutants and the browser
  tests that only PyIceberg prints, on a commit conflict; the mutant runner captures the
  output of its searches, so the smoke is the only step there that can have printed it.
- The smoke skips for one reason, a missing binary. All of them were installed on 2026-12-04
  before 20:42 UTC and have not changed since. The first smoke ran after that, and the status
  before it said "not run".
- The published engine matrix is from real runs. The console output of the run that wrote it
  is recorded: status 0, 24 pass, 1 finding, 3 not exercised, the same as
  `evidence/matrix.json`. No cell is `not_run`, which is what a missing stack gives. Each
  published playback shows the engine under test acting on the table.

What was wrong was the gate, and the habit of copying "pass" without the output beside it.
The stamp of a gate now has a result of its own for a skip (ADR 0124).
