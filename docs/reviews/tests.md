# Review: test quality and whether the harness has teeth

Verdict: the harness is real work (an independent manifest reader and row reader, a reader panel, recorded operations, source-patch mutants with a control), and the invariants do fire on the mistakes the mutant catalog names. It does not yet support the three claims as published. The model's expected content is looked up through the table's own parent pointers, so an engine that moves `main` or commits on a stale parent loses or resurrects rows without any invariant firing (reproduced). The mutant gates cannot fail on a missed detection. In the published engine-tier matrix, orphan cleanup had work in 0 of 28 cells for every engine, the crash scenario leaves no orphans for anyone, Zamboni's expiry is never exercised because of an adapter conversion, and armed faults are not checked to have fired, so several `pass` cells say less than they appear to.

The third-party findings are not safely attributable to the engine named: the six PyIceberg cells are one observation produced by a harness modelling rule.

The earlier data-loss defects were missed mainly because the harness cannot express the conditions they need (no rollback or ref movement, one table, well-formed paths, an ambiguous commit that has always landed, commit faults aimed at compaction only), not because checks were skipped.

Experiments named below (`exp_rollback.py`, `exp_stale_parent.py`, `scen.py`, `directed_stats.py`, `small.py`, `pyi_overwrite.py`, the `p01` runs) were run from the repository root with `uv run`; the scripts were kept outside the repository. The engine tier was not rerun; statements about it come from `evidence/matrix.json` and `evidence/playbacks/`.

## Findings

### H1. The model's expected state comes from the table, so lost or resurrected commits on `main` are invisible

Where: `src/tidewater/harness/checker.py:85-91` (`adopt`), `:136` (`expected = self._model.state_at(snapshot_id)`), `src/tidewater/harness/model.py:79`.

What: I1 compares the head snapshot with the model state recorded for that snapshot id, never with `model.live`. A snapshot the harness did not write is given the rows of whatever parent its metadata names. So the expected content of the head is decided by the engine's own metadata. Two consequences:

- An engine that points `main` at an older snapshot passes: the old snapshot is known and reads as it always did.
- An engine that commits a rewrite on a stale parent (a lost update) passes: the new snapshot adopts the stale parent's rows.

Verified by experiment:

- `exp_rollback.py`: a "compaction" that sets `main` to the parent of the head (dropping a committed delete of keys 2 and 3) and reports `nothing-to-do`. Steps append, append, delete, start, finish, read: 0 violations. The model's live keys are `[1,4..12]`, the table head reads `[1..12]`. Rows deleted by a committed operation are back and the forced full read at the end does not notice.
- `exp_stale_parent.py`: the same rollback followed by a correct compaction on top, outcome `committed`: 0 violations, same resurrected rows.
- With one more writer append after the run, I5 and I1 fire, at the writer's step. So when the harness does notice, it blames the wrong step and the minimizer will keep the writer operation.

Why it matters for the missed defects: any defect whose effect is "main ends up without a commit a writer made" (rollback between groups, a retried commit built on stale state, a ref moved by someone else) is invisible unless a later writer commit happens to follow. I8 does not help: it looks at created snapshots only.

Fix: after every step compare the head of `main` with `model.live` (the state derived from the writer operations alone), and require the head to be the last writer snapshot or a descendant of it through maintenance snapshots only. Keep per-snapshot states for I2. When a rollback operation is added to the harness (see the fault coverage table), it must update the model explicitly.

### H2. The mutant gates cannot fail on a missed detection

Where: `src/tidewater/harness/mutants.py:319-321` (`exit_code`), `src/tidewater/cli/mutants.py` (`run` returns `result.exit_code`), `Makefile:54-55`, `Makefile:70-71`.

What: the exit code is 10 only when the control violates an invariant. Detection counts do not enter it. `make mutants-quick` and `make mutants-full` therefore pass when no mutant is detected at all. If the invariant checks were disabled, the control would be cleaner and the gate greener. In addition, two of the four mutants in the quick set (B06, B12) are the ones published as 0 of 20, so half of the quick gate is known in advance to detect nothing.

Verified: `small.py` builds a `MutantsResult` in which no search of any mutant detects anything and the control is clean: `exit_code` is 0, `missed` has 18 entries. The quick set is in the Makefile.

Fix: record per mutant a required minimum (for example at least 1 of N for every mutant that has no `decision`) and exit non-zero below it. Replace B06 and B12 in the quick set with `B06+P01` and `B12+P01` or with B09 and B14, and pin the seeds known to detect.

### H3. A result has to say what it rests on

The faults of a scenario ran together, so a result did not name the one it rests on. Each fault
should also run alone.

### H4. Engine-tier `pass` cells that did not exercise what the scenario is for

Where: `src/tidewater/harness/engine_world.py:108-119` (crash faults replaced by 409 on every commit), `:525` (`_clear_faults`), `src/tidewater/harness/engine_check.py:193-207` (`_judge`), `docs/adr/0036-engine-tier-world.md`.

What, counted from `evidence/playbacks/*.json` (maintenance steps by operation and outcome):

- Orphan cleanup: across all 28 cells and all four engines, every orphan run ended `nothing-to-do` or `unsupported`. No engine deleted a single orphan in the published matrix. I4 and I9 never judged a delete in the engine tier.
- `crash-mid-rewrite`: ADR 0036 says the 409 replacement "leaves the same state behind: files written, nothing committed". The playbacks say otherwise: Tidewater ends `conflict` and both later cleanups find nothing; iceberg-go answers "No files need compaction" to both compactions, so there was no rewrite to interrupt (4 of 4 runs `nothing-to-do`, cell `pass`). Every engine cleans up after a definite 409, so the scenario tests conflict handling, not a crash.
- Armed faults are not checked to have fired. `iceberg-go / ambiguous-commit`: the 503 is armed, the compaction has nothing to do, `_finished` cancels the fault unused, the cell is `pass`. 
- `iceberg-go / two-maintainers`: both compactions `nothing-to-do`, six following steps skipped; the race did not happen. `iceberg-go / race-the-merge` round two: three steps skipped for the same reason.
- `zamboni / merge-pressure`: no run committed anything (2 `failed`, 1 `nothing-to-do`, 1 `unsupported`), cell `pass`.
- Dangling-delete removal has no work in any cell (already known to the harness engineer).

`_judge` reports `unsupported` only when every run is unsupported; any mix of `nothing-to-do`, `failed` and `unsupported` is a `pass`. The reason text lists the outcomes, which is honest, but the status is what a matrix reader sees.

Verified: by tabulating the published playbacks. Not rerun.

Fix: give each scenario a declared subject (for example "a compaction commits while a writer raced it", "an orphan older than the grace window exists when cleanup runs", "the armed fault fired") and publish `not_exercised` instead of `pass` when the subject did not occur. Read `Fault.fired()` after each run. For orphans, have the harness write the stray files itself through the writer client so that every engine faces the same orphans. Correct the ADR sentence.

### H5. Zamboni's expiry is never exercised: an age of zero becomes one day

Where: `src/tidewater/harness/engine_world.py:532-547` (`_for_engine` turns the age into a cutoff time), `src/tidewater/adapters/zamboni.py:62-64` and `:181-182` (the adapter turns the cutoff back into an age with a later clock reading and rounds up to whole days).

What: the scenarios ask for `older_than_ms = 0`. The world computes `cutoff = now - 0`; the adapter computes `now' - cutoff`, a few milliseconds, and `whole_days` rounds any positive value up to 1. Zamboni is called with `--max-snapshot-age-days 1` against snapshots that are seconds old on the wall clock. All four Zamboni expiry runs in the matrix print "expired 0 snapshot(s), retained N" (N from 9 to 15, with `retain_last` 1 requested). `fragment-and-heal`, `two-maintainers` and `branch-and-tag` are published as `pass` for Zamboni without one expired snapshot; `branch-and-tag` exists to test expiry against refs. ADR 0036 says a shortened threshold of zero "is exact for all engines"; that holds for the orphan grace, not for expiry.

Verified: `small.py` prints `whole_days(5 ms) = 1`; the playbacks show the outputs.

Fix: pass the age through to adapters that take ages, and convert to a cutoff only for those that take one; treat an age within one second of zero as zero. Then rerun the Zamboni column.

### H6. The six PyIceberg I2 findings are one observation made by a harness rule, and they end each scenario early

Where: `src/tidewater/harness/checker.py:85-91` (every snapshot the harness did not write adopts its parent's rows), `evidence/matrix.json` (six `pyiceberg` cells, I2, "pending report"), `docs/adr/0036` last consequence, `docs/adr/0043`.

What: `table.overwrite(table.scan().to_arrow())` commits two snapshots in one catalog commit: a `delete` snapshot with no rows, then an `append` with all rows. `pyi_overwrite.py` against PyIceberg 0.12.0 confirms: one metadata commit, the empty snapshot is never the head, the head has all rows. The harness expects every engine-written snapshot to read like its parent, so the empty intermediate snapshot is reported as "retained snapshot differs from the model state". No snapshot that existed before the maintenance run reads differently, which is what time travel safety means to a user. The published text reads as if PyIceberg damaged history, six times.

The second effect is worse for coverage: scenarios stop at the first violation, so every PyIceberg cell except `merge-pressure` ends at the first compaction whose commit landed (the playbacks end after 5 to 18 steps where the scenarios have 14 to 27). Whether the recipe loses a concurrent writer's rows in `race-the-merge` (PyIceberg retries the commit, as its stderr shows) was never observed, because the run ended on the I2 report.

Also note the recipe is Tidewater's adapter, chosen in ADR 0043; the cell is labelled with the engine name.

Fix: classify a snapshot that was committed together with a later snapshot of the same run and never headed a ref as intermediate; report it once as an observation and continue the scenario. Publish one PyIceberg note, not six findings, and label the row as a recipe.

### M1. I8 has holes beyond the ones the ADR names

Where: `src/tidewater/harness/invariants.py:461-491`.

Verified with `small.py` (each call returns no violation):

- An outcome of `nothing-to-do` (or `conflict`, `validation`) for an expiry that removed snapshots and deleted files, and for an orphan cleanup that deleted files. Only created snapshots are compared with the outcome; removals and deletes under a non-committed outcome are not.
- A `committed` outcome with one group reported `failed` and one committed snapshot it does not list, with no ambiguous fault injected. The excuse is granted per failed group whatever the reason of the failure (a store error while writing excuses a snapshot as well). The world knows which faults fired (`injector.fired`) and could grant the excuse only when an ambiguous fault fired in that run.
- A black-box `committed` outcome with `planned_actions` 0 and no effect.
- A `failed` outcome excuses everything (named in the ADR).

Defect the group rule would hide: an engine that commits a group twice, or commits a group it then reports as failed for an unrelated reason, so the operator reruns work that already landed. Content checks still apply, so this is about honesty of the outcome, not data loss.

Fix: check removed snapshots and deleted paths against non-committed outcomes; tie the group excuse to a fired ambiguous fault.

### M2. Fault model: an ambiguous commit has always landed, and commit faults are aimed at compaction

Where: `src/tidewater/harness/faults.py:107-115` (ambiguity is raised after the inner commit applied), `src/tidewater/harness/directed.py:92-113` and the `leftovers` motif (`conflict`, `commit_fault`, `leftovers` arm a fault and then start a compaction), `src/tidewater/harness/scenarios.py` (faults only in `crash-mid-rewrite` and `ambiguous-commit`, both before a compaction).

What:

- There is no "ambiguous and not applied" and no "ambiguous, applied later". The committer unit tests have both (`tests/iceberg/test_committer.py`, scripted `ambiguous-lost` and `ambiguous-late`); the harness has neither in either tier.
- ADR 0035 says of B05, B06 and B12 that the deletion proof means "this one mistake cannot remove a referenced file". For B12 that holds only in this fault model: if the commit lands after the proof has read the metadata, the proof sees the files as unreachable and deletes them. The "masked" label is fair for what was measured and too strong as a statement about the engine. From reading; a late-landing fault would be needed to show it.
- In the directed search a commit fault reaches expiry or dangling removal only when a fault armed for a compaction that had nothing to do lingers. In six control searches (`directed_stats.py`, seeds 1 to 6, 90 steps) 1 to 8 faults fired per search, one store fault in total, and four searches ended with a fault still armed. `tests/engine/test_expiry.py` and `tests/engine/test_dangling.py` contain no ambiguous-commit case either.
- The interloper of a conflict fault can append or delete rows. It cannot move, create or drop a ref and cannot roll back.

Fix: add `ambiguous-lost` and `ambiguous-late` to `FaultKind` (the late one applies the held commit before the load after next, as the scripted catalog does), a motif that arms commit faults before expiry and dangling removal, and interloper actions for refs.

### M3. Removing the deletion proof's reachability check is itself undetected, and the compound rows have no P01-only row

Where: `harness/mutants/P01-proof-ignores-reachability.patch`, `src/tidewater/harness/mutants.py:150-170`, `evidence/mutants.md`.

What: I ran the directed search against a package copy with only P01 applied, seeds 1 to 13, 90 steps: 0 of 13 detected. This is good news for the compound rows (the detections of `B05+P01`, `B06+P01`, `B12+P01` come from the B patch) and should be published as a row so readers can see it. It also shows that the harness cannot tell an engine with the second check from one without it: the proof's reachability condition is never what saves a run. The property "every delete is proven again" rests on `tests/engine/test_proof.py` alone.

Fix: add `P01` as a published row with a `decision` text; state in ADR 0035 that the harness does not test the proof.

### M4. A detection is any violation; the expected invariant is not used

Where: `src/tidewater/harness/mutants.py:193` (`"detected": violation is not None`), `MutantOutcome.document`.

What: `expected` is printed and never compared. B08 expects I1 and the table shows only I5; B10 expects I1 or I7 and shows I7 and I5. The leading invariant is chosen by priority (I5, I3, I1), so I1 probably fired too, but the per-search list (`invariants`) is dropped before publication and the claim cannot be checked from the evidence. The fifteen published counterexamples all end on the `finish` of a maintenance run of the right kind, which I checked, so the current numbers look right for the right reason; nothing enforces it.

Fix: count a detection only when an expected invariant is among those fired at a maintenance step, publish other violations as `other`, and keep the full list per search.

### M5. Tests and tools that no gate runs

Where: `Makefile:39-40`, `pyproject.toml:75-81`, `.github/workflows/gate.yml`.

What: the only pytest invocation in the Makefile and in the workflows is `-m "not slow and not engine_tier"`. Nothing runs the `engine_tier` tests (`tests/harness/test_engine_tier.py`, `tests/adapters/test_engine_tier.py`, `tests/stack/test_engine_tier.py`, one each in `tests/store` and `tests/bench`) or the `slow` ones. The single test that shows the Hypothesis state machine can find and shrink a failure (`tests/harness/test_tools.py:343-356`) is `slow`. `run_machine` is called from tests only: no CLI command, no make target. The soak has a CLI command and no make target, and `evidence/soak.json` does not exist. `make engine-smoke` exits 0 with "skipped" when the stack binaries are missing, and the CI job says it will be. So on CI the engine tier is not tested at all, and locally the engine-tier tests run only if someone types the marker.

Fix: add `make test-engine` (`pytest -m engine_tier`) and `make test-slow` to `check` or `full`; make a skipped engine smoke visible as a failed precondition in `full`; either run the state machine in a gate or say in the docs that it is not part of the evidence.

### M6. A violation that does not repeat is published as `pass`

Where: `src/tidewater/harness/engine_check.py:180-218`.

What: one clean rerun turns a violated invariant into `pass` with a sentence in the reason. A cell that passes the first time is run once. A violation is a statement backed by files and rows the harness read; a race-dependent loss (the kind this project exists to find) is still a loss when it shows in one run of three. Defect hidden: any nondeterministic one, by construction.

Fix: add a status such as `observed` (or reuse `not_run` with its own reason) for a violation that did not repeat, keep the violating playback, and never label it `pass`. The stack readers already retry reads, which covers the proxy timeouts this rule was introduced for.

### M7. Refs are created once and never change; ref expiry never runs

Where: `src/tidewater/harness/world.py:576-598`, `src/tidewater/harness/directed.py:122-135`.

What: `_ref` creates a tag or branch on the head of `main` or up to three commits behind it and skips when the name exists. No operation moves or drops a ref, no writer commits to a branch, and no ref carries a maximum age. Every expiry in my seven model-tier scenario runs and six control searches reports "removed 0 ref(s)". The engine's ref removal path and its handling of branches with their own history are not under the harness. In the directed search `pin` and `expire` are separate motifs and `expire` runs start to finish, so a ref never appears between an expiry's load and its commit; only the plain scheduler can produce that, at weights of 1 in about 100 for a tag and 2 in 12 for an expiry start.

Fix: operations `move-ref` and `drop-ref`, refs with `max-ref-age-ms`, appends to a branch (with a per-branch model), and a motif that steps an expiry and changes a ref between steps.

### M8. The Zamboni adapter reports a clean "0 dangling" answer as `failed`

Where: `src/tidewater/adapters/zamboni.py:108-115` (`_classify_success`), playback `zamboni-merge-pressure.json` steps 13 and 25.

What: Zamboni exits 0 with "db.t: 16 delete file(s), 0 dangling"; the adapter answers `failed` with "unrecognized output". The matrix reason then says "2 failed" for Zamboni, which is the adapter's parsing gap. Because `failed` excuses everything in I8, it also widens what that run could have done unnoticed.

Fix: recognize the zero case as `nothing-to-do`; add the line to the adapter's unit tests.

### M9. How often maintenance has work in the model tier

Measured, not a defect by itself, but it sets the meaning of "clean":

- Curated scenarios, reference engine, scale 4 (`scen.py`): orphan cleanup deletes something in 1 of 8 runs (2 files, `crash-mid-rewrite`); dangling removal 0 of 2; expiry deletes files in 4 of 4; the second maintainer of `two-maintainers` always loses validation.
- Directed control searches, seeds 1 to 6: 66 compaction runs, of which 28 committed, 19 `nothing-to-do`, 11 crashed and 8 ended in validation; orphan cleanup deleted something in 2 of 27 runs; dangling removal had work in 0 of 7.

B02 (9 of 20) and B11 (7 of 20): the counterexamples are 4 to 6 operations, so nothing blocks detection in principle. Each needs one particular motif with one particular parameter choice (an equality-mode change inside `race`; a `conflict` whose interloper deletes rows of a group being rewritten) while the compaction still has work, and about 3 in 10 compaction runs have none. I read this as search budget and motif weight, not as a blind spot of an invariant. I did not rerun with a larger budget to confirm.

Fix: publish these work counts next to the mutant table, and add a workload that keeps producing fragmentation so late compactions have work.

### L1. I9 ignores any key that ends in `/`, whatever its size

`src/tidewater/harness/invariants.py:510`. `small.py`: a 5 MB object named `.../part-0001.parquet/` is not a leak. A real engine is unlikely to write such a key; require `size_bytes == 0` so the rule matches its stated reason.

### L2. ADR 0032 says files of an unfinished maintenance run are in flight; the code counts staged writes only

`src/tidewater/harness/world.py:721` and `:775`. Because an unforced `advance` cannot age in-flight work past half the grace window, an orphan run that deletes such a file is still caught by the age rule. A non-orphan run that deletes another run's uncommitted files is not an I4 violation; it surfaces later as I3 if the other run commits. Align the code or the ADR. From reading.

### L3. Canonicalization hides a drift of physical types in rewritten files

`src/tidewater/harness/canonical.py:39-41` casts every reader result to the canonical schema, and `FileInspector` (`invariants.py:250`) reads only the `ts` column. A rewrite that stores `rev` as int64 or `amount` with another precision reads identically through all three readers. Stricter engines may refuse such files. From reading; add a physical schema comparison of each new data file against the table schema to I7.

### L4. `evidence/mutants.md` omits the decision text

The table shows B05, B06 and B12 as "0 of 20, none" with no pointer to ADR 0035; the JSON has it. Add a footnote line per masked mutant.

## The rule changes of ADR 0032 and 0036, one by one

| Rule | Can it hide a real defect? |
| --- | --- |
| I8 excuses one unlisted snapshot per failed group | Yes, see M1: the excuse does not depend on an ambiguous fault having fired. |
| I8 does not ask black-box adapters to list snapshots | Only an unreported extra snapshot under `committed`; content, files and metadata of that snapshot are still checked. Acceptable, but see M1 for `planned_actions` 0. |
| I9 ignores keys ending in `/` | Only a contrived one (L1). |
| Reference reader normalizes nullability and column order | Not a wrong-field-id or reordered-column defect: DuckDB and PyIceberg resolve columns by field id and would disagree. It does hide type drift, as does `canonicalize` for all readers (L3). |
| A cell whose rerun is clean is `pass` | Yes, every nondeterministic defect (M6). |
| Stack readers retry a failed read once | Not a persistent defect: a missing object fails twice, and I3 checks every referenced object with `head` separately. It could hide a file that is briefly absent, which no engine here produces. |

## Fault coverage: what the missed defects needed

| Condition | Expressible today | Minimal addition |
| --- | --- | --- |
| Ambiguous commit, then a different error in the same retry loop | Partly. Model tier: ambiguity then a failed reload (`ambiguous-commit-outage`) only. Two armed faults fire as conflict first, ambiguity second, never the reverse, and the ambiguous commit has always landed. Engine tier: no. | `ambiguous-lost` and `ambiguous-late` kinds; `arm` with an ordered list of faults for successive commit attempts. |
| A ref created or moved between an expiry's load and commit | Creation: only by chance in the plain scheduler. Movement or removal: no. | `move-ref`, `drop-ref`, and a motif: start expiry, step, change a ref, finish (M7). |
| A rollback of the branch between two compaction groups | No. The reference engine does run groups as separate phases, so the stepping exists, but there is no rollback operation and the model is linear. | A `rollback` operation (and interloper action) that also resets `model.live`, plus the H1 fix, without which the result would not be judged anyway. |
| Two tables with overlapping locations | No. One table, `db.t`. | A second table and model whose location nests in or contains the first; I3 on both after maintenance on either. |
| Crafted metadata paths | No. The writers produce well-formed paths under the table location. | A hostile-table fixture: entries with paths outside the location, `..` segments, other scheme spellings, a metadata log naming foreign files; then I3 on a neighbouring table and a check that nothing outside the location was deleted. |

Faults by tier as implemented: model tier has three crash points, ambiguous (landed), ambiguous then outage for one phase, conflict by a real interloper commit (append or delete), transient and permanent store errors by request kind, bounded clock skew. Engine tier has 409, applied then 503, applied then dropped connection; crashes become "409 on every commit"; store faults and clock skew are skipped. `tidewater check` runs seeded schedules without faults unless `--faults` is given; `make harness-smoke` gives it.

## Checked and found correct

- Independence of the checking side: `harness/manifests.py` and `ReferenceScan` parse Avro and Parquet themselves; no harness module imports `tidewater.iceberg.metadata`, `scan`, `delete_index` or `reachability` (grep). The test writer locates rows for deletes with the harness reader, not with the engine's scan. It does commit through `tidewater.iceberg.committer`, which ADR 0030 states; the external readers cover that.
- All mutant patches apply to the current tree with fuzz 0 (`tests/harness/test_mutants.py -k catalog_is_complete` passes) and each changes the code its name describes.
- The fifteen published counterexamples end on the `finish` of a maintenance run of the kind the mutant lives in, with a plausible invariant.
- The compound rows are attributable to the B patches: P01 alone was clean in 13 of 13 searches (M3).
- The control is a meaningful false-positive check, and the subprocess check that the patched copy was the package imported is sound.
- The seven curated scenarios pass against the reference engine in the model tier (`scen.py`, scale 4), with a crash, an unknown group commit and a validation refusal visible in the timelines.
- ADR 0043's description of the PyIceberg recipe matches PyIceberg 0.12.0 (`pyi_overwrite.py`).
- Unit tests: 807 test functions; the 6 without a direct assertion use an asserting helper or check a protocol. `tests/engine` and `tests/iceberg/test_committer.py` have negative tests for safety aborts (incomplete listing, nested table, delete fraction, empty reachable category) and for landed, lost and late ambiguous commits at the committer level. I found no mock that makes a test pass regardless of behaviour in the files I read (`tests/harness`, `tests/engine/test_orphans.py`, parts of `test_expiry.py` and `test_committer.py`).
- Determinism: fixed seeds, no wall clock or random source in the model tier that I could find.

## Not reviewed

- The engine tier was not run; no stack was started. Engine-tier statements rest on the published playbacks of 2026-12-05.
- The plain seeded scheduler and the soak were not measured for how often maintenance has work.
- The mutants were not rerun with a larger budget; the B02 and B11 explanation is from the control statistics and the motif code.
- `tests/store`, `tests/meter`, `tests/report`, `tests/bench`, `tests/stack`, `tests/cli`, `tests/adapters` and most of `tests/iceberg` were only scanned (assertion presence, markers, mocks), not read test by test. Web tests were not looked at.
- Coverage numbers were not regenerated.
- The six known engine defects and their fixes in the worktree were not examined.

## Resolution

The text above is the review as received, with some passages shortened later. The experiment scripts it names
(`directed_stats.py`, `scen.py` and others) were in the review session's scratch directory
and are not in the repository.

Status values: fixed, partly fixed, not fixed. Commits are on the harness branch; C1 is
2026-12-05 (judge main against writer operations; fail mutants on a miss), C2 is 2026-12-05
(subjects, faults, ref and neighbour operations, statuses), C3 is the commit that adds this
table together with the measured evidence. "Covering test" names a test that fails
without the fix unless the row says otherwise. Tests marked (engine tier) need the local
stack and run in `make test-engine`, not in the fast gate.

| Finding | Status | Date | Covering test | What remains |
|---|---|---|---|---|
| H1 expected state taken from the table | fixed | C1 | `tests/harness/test_world.py::TestLostCommits::test_rollback_reported_as_nothing_to_do_is_caught_at_the_maintenance_step`, `::test_rewrite_committed_on_a_stale_parent_is_caught_at_the_maintenance_step` (the reviewer's two experiments; both violate I1 at the finish step) | Rows appended to a branch are not modelled; the model has one line of history (docs/HARNESS.md). |
| H2 mutant gates cannot fail on a miss | fixed | C1, C2 | `tests/harness/test_mutants.py::TestCounting::test_no_detection_at_all_fails_the_run`, `::test_a_violation_that_is_not_a_detection_does_not_satisfy_the_minimum`, `tests/cli/test_harness_commands.py::test_mutants_quick_set_pins_seeds_and_holds_no_mutant_with_a_decision` | The quick set's seeds are pinned by measurement (B09 seeds 1, 2; B14 seeds 1, 2; B01 seeds 2, 4; B04 seeds 3, 4); a change to the motifs can turn a pinned seed into a miss, which then fails `make mutants-quick` and must be measured again. |
| H3 a result has to say what it rests on | fixed | C2, C3 | `tests/harness/test_engine_parts.py::TestFaultsAlone` (six tests), `tests/harness/test_engine_tier.py::test_each_commit_fault_fires_alone_and_tidewater_survives_them` (engine tier) | |
| H4 pass cells that exercised nothing | fixed | C2 | `tests/harness/test_engine_parts.py::TestJudgement::test_a_clean_run_without_its_subject_is_not_a_pass`, `::test_needs_of_operations_the_engine_does_not_offer_are_dropped`, `::test_the_crash_replacement_is_named_in_the_reason`, `tests/harness/test_reference.py::TestReferenceEngine::test_every_scenario_exercises_its_subject`, `tests/harness/test_worldops.py::TestWork` | Three of 28 published cells are `not_exercised`: zamboni / merge-pressure (it retains the dangling delete files), pyiceberg / two-maintainers and iceberg-go / race-the-merge (no run with work overlapped or was raced). The scenarios are not adapted per engine. A crash of a third-party engine is still not tested (ADR 0036, Update). |
| H5 Zamboni expiry never exercised | fixed | C2 | `tests/harness/test_engine_parts.py::TestThresholdsHandedToEngines` (four tests), `tests/harness/test_worldops.py::TestExpiryAge` | Zamboni takes whole days, so an age that is not zero after shortening does nothing on fresh files; the subject check reports it. |
| H6 six PyIceberg findings are one harness rule | fixed | C2 | `tests/harness/test_worldops.py::TestIntermediateSnapshots::test_a_snapshot_inside_one_commit_is_an_observation_not_a_violation`, `::test_an_empty_snapshot_that_headed_main_is_still_a_violation`, `tests/harness/test_engine_parts.py::TestFaultsAlone::test_intermediate_snapshots_are_told_once_in_the_engine_note` | Nothing. |
| M1 holes in I8 | fixed | C2 | `tests/harness/test_worldops.py::TestHonestOutcome` (three tests), `tests/harness/test_invariants.py::TestHonestOutcome::test_denied_commit_fires_and_failed_is_exempt` | `failed` and `safety-abort` still make no claim; an engine that answers `failed` to everything is caught only by the subject check and by I9 where it applies. |
| M2 fault model | fixed | C2 | `tests/harness/test_worldops.py::TestCommitFaults` (eight tests) | Lost and late commits, ordered faults and store faults exist in the model tier only. |
| M3 proof check undetected, no P01 row | partly fixed | C1, C2 | `tests/harness/test_mutants.py::TestCounting::test_a_mutant_with_a_decision_may_go_undetected_and_the_table_says_why`, `::TestMutants::test_catalog_is_complete_and_every_patch_applies` | P01 has its own row and decision text, and ADR 0035 says the harness does not test the proof's second check and corrects the B12 statement. The check itself is still not detected by any search; that is stated, not fixed. |
| M4 a detection is any violation | fixed | C1 | `tests/harness/test_mutants.py::TestCounting::test_only_an_expected_invariant_at_a_maintenance_step_is_a_detection`, `::test_other_violations_are_published_apart_with_the_list_per_search` | Nothing. |
| M5 tests and tools no gate runs | fixed | C2 | No test: Makefile targets `test-engine`, `test-slow`, `engine-required`, `soak`, all in `full`; `tests/cli/test_harness_commands.py::test_check_runs_the_state_machine_when_asked` for `--machine` | `make full` was not run end to end in this pass; its harness parts were run one by one. Doing so showed that `tidewater soak` with its default relative output directory failed on the local store, which now takes absolute locations only; fixed in C3 with `tests/harness/test_tools.py::TestSoak::test_a_relative_work_directory_is_made_absolute`. The state machine runs in `make engines` and is not recorded as evidence (docs/HARNESS.md). |
| M6 a violation that does not repeat is a pass | fixed | C2 | `tests/harness/test_engine_parts.py::TestJudgement::test_a_violation_that_did_not_repeat_is_observed_and_keeps_its_run` | The web matrix needs entries for the two new statuses (`web/src/matrix/status.tsx`, web workstream). |
| M7 refs never change | fixed | C2 | `tests/harness/test_worldops.py::TestRefs` (seven tests), `::TestExpiryAge` | The engine tier uses the ref operations of the scenarios only; another client acting inside an engine's commit exists in the model tier only. |
| M8 Zamboni "0 dangling" reported as failed | fixed | C2 | `tests/adapters/test_engines.py::test_zamboni_classification` (rows "16 delete file(s), 0 dangling" and "3 dangling file(s) retained") | Nothing. The second row was found during this pass: Zamboni keeps dangling files whose manifest holds another delete file, and the adapter reported that as failed too. |
| M9 how often maintenance has work | fixed | C1, C3 | `tests/harness/test_mutants.py::TestCounting` (work counts are part of the documents these tests build) | The counts are published in `evidence/mutants.json` (`control.work`), `evidence/mutants.md` and docs/HARNESS.md. Dangling removal has work in few control searches; see the table there. |
| L1 I9 ignores any key ending in `/` | fixed | C2 | `tests/harness/test_worldops.py::TestLeaks::test_only_an_empty_key_ending_in_a_slash_is_a_directory_marker` | Nothing. |
| L2 ADR 0032 and in-flight files | fixed | C2 | No test for the text; the code now also counts files written by another maintainer's unfinished run, and ADR 0032 (Update) says what is counted in each tier | In the engine tier writes are not attributed to runs, so only staged writes count there. |
| L3 physical type drift hidden by canonicalization | fixed | C2 | `tests/harness/test_invariants.py::TestStorageAndMetadata::test_i7_compares_the_columns_of_a_data_file_with_the_table_schema` | Nullability is not compared. |
| L4 mutants.md omits the decision text | fixed | C1 | `tests/harness/test_mutants.py::TestCounting::test_a_mutant_with_a_decision_may_go_undetected_and_the_table_says_why` | Nothing. |

The six defects the earlier reviews found, and whether the extended harness produces each:

| Defect | On the engine before the fixes | Mutant that removes the fix |
|---|---|---|
| Ambiguous commit, then another error, deletes files | found: I2 and I1 (seed 1, base script, `arm(ambiguous-late, late_loads=3, then=[commit-error])`, compact) | B17 |
| Expiry drops a tag or main changed during it | found: I2 for the tag, I1 for the rollback (seed 1, `arm(conflict, action=...)`, expire) | B18 |
| Rollback between compaction groups resurrects rows | not found by the sweep made then; the motif written afterwards was not run on that commit | B19 |
| Expiry on overlapping locations | found: I3 for the neighbour (seed 1, `neighbour("clone")`, compact, expire) | B20 |
| Trailing-slash alias | found: I1 and I3 (seed 1, `hostile("trailing-slash")`, expire) | B21 (masked by the store), B21+S01 |
| Age read as a timestamp | not a defect of the reference engine (ADR 0077) | B22 (decision text) |

The measured detection counts of B17 to B22 are in `evidence/mutants.md`. The base script
and the operations are in ADR 0038.
