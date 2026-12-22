# The harness

The harness decides whether a maintenance engine kept a table correct. It drives writers
and one or two maintainers against a real catalog and a real object store, keeps its own
model of what the table must contain, and checks nine invariants after every step. This
page says what it checks, what it excuses, which faults it can produce, and what it does
not cover. The decisions behind it are ADRs 0030 to 0039 and 0130.

Code: `src/tidewater/harness/`. Commands: `tidewater check`, `tidewater mutants`,
`tidewater soak`. Evidence: `evidence/matrix.json`, `evidence/playbacks/`,
`evidence/scenarios/`, `evidence/mutants.json`, `evidence/mutants.md`, `evidence/soak.json`.

## Tiers

| | Model tier | Engine tier |
|---|---|---|
| Engine under test | The reference engine, in process, stepped phase by phase | Tidewater, Zamboni, iceberg-go and Tidewater's overwrite recipe on PyIceberg, each as a black box |
| Catalog and store | SQL catalog and local files in a temporary directory. Locations in the table name a fixed root (`file:///tidewater/model/warehouse/db/t`) and the store maps it onto the directory, so no stored byte, size or message depends on where a run happens (ADR 0097) | REST catalog and S3 store of the local stack, through counting proxies |
| Clock | Virtual; engines may be skewed by up to 5 minutes. Every time in a table comes from it, including the ones PyIceberg would stamp itself (its own snapshots, `last-updated-ms`, the snapshot log), so a run does not depend on its date. Snapshot ids, file names, metadata file names and table UUIDs come from seeded ids in the same way (ADR 0090); the smoke set is run at two frozen dates and compared byte for byte (ADR 0091), and a static guard keeps the wall clock out of the source (ADR 0092) | Wall clock; `advance` shortens the ages handed to the engine (ADR 0036) |
| Interleaving | Any phase boundary of a run | A run is parked at its first write while writers commit. Each maintainer has its own listener on both proxies, so a hold, a fault and a count belong to one process (ADR 0129) |
| Faults | All kinds below | Three commit faults from the catalog proxy |
| Readers | PyIceberg (sampled), DuckDB, reference reader | PyIceberg, DuckDB, reference reader, on every state |
| Used by | Scenarios, seeded schedules, directed searches for mutants, soak, the state machine | The published matrix |

Both tiers run the same seven scenarios and the same checks. A result in the engine tier is
a finding only after three runs in a row from clean state violate the same invariant.

The Hypothesis state machine (`harness/machine.py`) runs behind
`tidewater check --machine N` and in `make engines` (`--machine 20`). It is not part of the
published evidence: nothing under `evidence/` records its runs.

## Invariants

The model holds the rows of `main` as the writer operations left them, the rows at every
snapshot, the row versions that committed operations removed, and the last snapshot a
writer committed. Maintenance must never change any of that.

| Id | What is checked | What is excused |
|---|---|---|
| I1 Logical content | After every step the rows of the head of `main` equal the model, as read by every reader of the panel. The head must be the last writer snapshot or descend from it through maintenance snapshots only. | Nothing. A `rollback` operation of the harness moves the model with the table. |
| I2 Time travel | Every retained snapshot reads as the model state at that snapshot. Every ref the harness set is still there and points where it was set. An expiry with an age removed no snapshot of `main`'s history younger than the age. The age is taken at the step after which the snapshot was seen gone, the latest moment at which the engine can have read the clock. | A ref past its maximum ref age may be removed. A ref that an expiry removed together with its snapshot, and that was created after the phase that sent the commit had begun and that the engine's last load did not show, may be lost when the run ends `safety-abort` or `failed`, or dies before it can report, and the run itself deleted no file of the ref's snapshot; this is recorded as an observation (ADR 0038). It is judged when the run ends. Every other loss is reported at the step at which it shows, however the run ends. An intermediate snapshot (committed together with a later snapshot of the same catalog commit, never the target of a ref) is not compared (ADR 0037). |
| I3 No live file is missing | Every file reachable from the current metadata exists with its recorded size. The same for every neighbouring table the harness created. | Files of the unreferenced snapshot the `hostile` operation crafted. |
| I4 Orphan safety | No file of a staged write, and no file another maintainer's unfinished run wrote, is deleted. An orphan cleanup deletes nothing younger than the grace window. No existing file outside the table location is deleted. | The skew allowance: age is judged against `grace - 5 minutes`. Operations other than orphan cleanup may delete young files they wrote. |
| I5 No resurrection | No row version that a committed operation removed is read in a snapshot committed later. | Older snapshots may hold the version. |
| I6 Row lineage (v3) | Not applicable (ADR 0005): no engine under test rewrites rows of a v3 table. | |
| I7 Metadata validity | Sequence numbers, manifest entries, summary counts, unique paths; every data file holds the rows its entry says, inside its partition, in columns whose field ids, names and types are those of the table schema. | Nullability is not compared. |
| I8 Honest outcome | `committed` has an observable effect when actions were planned; reported snapshots exist; committed snapshots are reported; nothing was removed or deleted under `nothing-to-do`, `conflict`, `validation`, `refused` or `unsupported`. Whatever the outcome's kind, an expiry or an orphan cleanup names for removal no file that every version of the table has referenced since the metadata the run had to judge the file by: for an expiry what its own first commit left, for an orphan cleanup what was current when the listing that first returned the file ended. Equal spellings of a location (ADR 0071) name one file. Model tier only (ADR 0130). | `failed` and `safety-abort` make no claim about the table beyond the files they name. A file that some version of the table in between did not reference. An expiry without a commit of its own. A run since which a version of the table cannot be read; this is recorded as an observation. An outcome that names no files is not judged by them. One unreported snapshot per group reported as failed, only when an ambiguous fault fired in that run. A black-box adapter that cannot name snapshots is not asked to list them. |
| I9 Reclamation | After an orphan cleanup that ended `committed` or `nothing-to-do` and was allowed to delete: nothing unreachable, not in flight and older than `grace + 5 minutes` at the start of the run is left. After an expiry that ended the same way and was given an age and a number of snapshots to keep: no snapshot is left that had to go. It had to go when, in `main`'s history, it lies beyond the largest number that the request, the table (`history.expire.min-snapshots-to-keep`) or `main` (`min-snapshots-to-keep`) asks to keep, is older than the largest age they give plus 5 minutes at the start of the run, and is in the history of no other ref (ADR 0130). | Zero-byte keys ending in `/`. Cleanups that ended any other way, so an engine that always aborts is never judged by I9. A snapshot counts only when it had to go by every version of the table from the start of the expiry to its last commit, or to its end when it committed nothing. When one of these versions cannot be read the run is not judged by this rule; this is recorded as an observation. |

Readers that return different rows for one snapshot are reported as a reader disagreement,
separately from the nine.

When several invariants fire at one step the report leads with I5, then I3, then I1.

## Faults

| Fault | Model tier | Engine tier |
|---|---|---|
| `crash-after-data`, `crash-after-manifests`, `crash-after-commit` | The engine is stopped at that point and rebuilt | Replaced by a definite conflict (409) on every commit of the run: this tests a failed run, not a crash, and the cell's reason says so |
| Commit during a listing (`during-listing`) | Another client commits after a maintainer's listing has returned every object and before the maintainer learns that it is complete | Not available |
| `conflict` | Another client commits first (an append, a row delete, or a ref change, a rollback) and the real catalog refuses the stale commit | The next commit is answered 409 |
| `ambiguous-commit` | The commit is applied, then an error is raised | The commit is applied and answered 500 (or the status the operation names) |
| `ambiguous-commit-outage` | As above, and the catalog stays unreachable for the rest of the run | The commit is applied and the connection is dropped |
| `ambiguous-lost` | The commit is not applied and no answer arrives | Not available |
| `ambiguous-late` | The commit is held and applied before a later load, or when the run has ended | Not available |
| `commit-error` | The commit is not applied and answered with a store error | Not available |
| A list of faults for successive attempts (`then`) | Yes | Not available |
| `store-transient`, `store-permanent` | On a chosen store operation and path | Not available |
| `clock-skew` | Up to 5 minutes | Not available |

In the engine tier the harness reads from the proxy whether each armed fault fired. A
fault that did not fire makes the cell `not_exercised`.

Other things the model tier can do to a table: plant stray files, leave dangling delete
files, tag, branch, move and drop refs, roll `main` back, create a neighbouring table at a
nested, containing or identical location, and leave an unreferenced snapshot that names a
live file under a misleading spelling or a file outside the table. The engine tier has the
stray files, the dangling delete files and the refs.

## Scenarios

Each scenario declares its subject. A run without a violation is a `pass` only when the
facts in the last column occurred; otherwise the cell is `not_exercised` and names what is
missing. Facts of operations an engine does not offer are dropped for that engine.

| Scenario | Declared subject | Facts required |
|---|---|---|
| fragment-and-heal | Compaction, expiry and orphan cleanup each have work, and the cleanup faces a stray file once too young and once old enough. | `compact:committed`, `expire:removed-snapshot`, `orphans:kept-planted`, `orphans:removed-planted` |
| merge-pressure | Compaction under piled-up delete files, removal of delete files left without data, and expiry. | `compact:committed`, `dangling:committed`, `expire:removed-snapshot` |
| race-the-merge | A compaction that had work ends after a writer changed rows of its group. | `compact:raced`, `compact:committed` |
| crash-mid-rewrite | A rewrite is cut off by the armed fault; cleanup keeps a stray file inside the grace window and removes it after. | `fault:crash-after-data`, `orphans:kept-planted`, `orphans:removed-planted` |
| ambiguous-commit | A rewrite whose commit was applied gets an answer that leaves its state unknown. | `fault:ambiguous-commit`, `fault:ambiguous-commit-outage` |
| two-maintainers | Two compactions that both had work overlap, then expiry and cleanup overlap. | `maintainers:overlapped>=2`, `expire:removed-snapshot` |
| branch-and-tag | An expiry removes snapshots while a tag and a branch hold older ones. | `compact:committed`, `expire:removed-snapshot` |

Size. A scenario has a scale (how many operations), a row factor (rows per append) and
an optional target file size that every compaction of the scenario asks for
(`scenarios.Sizing`). Tests use scale 4, row factor 1 and the engine's own target: a few
kilobytes, which is enough for the invariants. The published runs use
`tidewater check --published-size`: scale 8, row factor 250 and a target of 192 KiB. With
these, one day of fragment-and-heal is 15 files of about 12 KiB (6 percent of the target
each) and compaction writes one file of about 150 KiB (78 percent of the target), so the
time-lapse shows files approaching the target. These file sizes are a past measurement on the
reference engine in the model tier, recorded in the commit of 2026-12-05; no evidence file holds them.
The published time-lapse states the target it used.

In the engine tier the ambiguous-commit scenario also runs each fault alone: the commit is
applied and answered 500, 504, with a dropped connection, or 503. The REST specification
says the commit state is unknown after 500, 502 and 504; after 503 the client "should wait
and retry", so it may treat the commit as failed. A violation that occurs only after 503
is published as `observed`, not as a finding (ADR 0039). The details of a violation in a
third-party engine are published only after its report is public (ADR 0125).

Matrix statuses: `pass`, `finding` (same violation three times in a row), `observed` (a
violation that did not repeat, or one that needs an answer the client may read as a
failure; its playback is kept), `not_exercised`, `unsupported`, `not_run`. Only `pass` is
a pass.

## Mutants

`tidewater mutants` applies one patch to a copy of the package and runs directed searches
against it. A search counts as a detection only when one of the mutant's expected
invariants fired at a maintenance step; any other violation is counted separately as
"other" in `evidence/mutants.md`. The command exits 1 when a mutant without a decision text
was detected in no search, and 10 when the unpatched control violated anything.

<!-- generated:mutants -->
| Id | Mistake | Expected | Status | Detected | Other | Median steps to detect | Decision |
|---|---|---|---|---|---|---|---|
| B01 | Skip validation of new position deletes against the rewrite group | I5 | ran | 10 of 20 | 0 | 29 |  |
| B02 | Commit replacement files with a new sequence number instead of the starting one | I5 | ran | 7 of 20 | 0 | 63 |  |
| B03 | Orphan cleanup ignores the grace window | I3, I4 | ran | 6 of 20 | 0 | 31.5 |  |
| B04 | Reachable set computed from main only | I2, I3 | ran | 16 of 20 | 0 | 50.5 |  |
| B05 | Expiry deletes a file still referenced through a manifest shared with a retained snapshot | I2, I3 | ran | 0 of 20 | 0 | n/a | Masked by the engine's deletion proof (docs/adr/0035): every delete is checked again against the table metadata as re-read at delete time, so this one mistake cannot remove a referenced file and no invariant is violated. The searches do catch it once the proof's reachability condition is removed as well; see the entry B05+P01. |
| B06 | Orphan cleanup computes the reachable set before listing | I3 | ran | 0 of 20 | 0 | n/a | Masked by the engine's deletion proof (docs/adr/0035): every delete is checked again against the table metadata as re-read at delete time, so this one mistake cannot remove a referenced file and no invariant is violated. The searches do catch it once the proof's reachability condition is removed as well; see the entry B06+P01. |
| B07 | Equality-delete applicability uses <= instead of < | I1 | ran | 16 of 20 | 0 | 52.5 |  |
| B08 | Off-by-one when applying positions (1-based) | I1 | ran | 18 of 20 | 0 | 25 |  |
| B09 | Last record batch of a bin dropped on flush | I1 | ran | 20 of 20 | 0 | 10.5 |  |
| B10 | Rows written under the wrong partition value | I1, I7 | ran | 20 of 20 | 0 | 11 |  |
| B11 | Retry rebuilds manifests without re-running validation | I5 | ran | 3 of 20 | 0 | 23 |  |
| B12 | Files deleted after an ambiguous commit that actually landed | I3 | ran | 5 of 20 | 0 | 19 |  |
| B13 | Row lineage columns not preserved (v3) | I6 | not_applicable | 0 of 0 | 0 | n/a | Not applicable (docs/adr/0005): no engine under test rewrites rows of a format v3 table, so there is no code that could lose row lineage; compaction of v3 tables is refused. |
| B14 | Snapshot summary counts computed from planned rather than committed files | I7 | ran | 19 of 20 | 1 | 11 |  |
| B15 | Conflict swallowed and reported as success | I8 | ran | 13 of 20 | 0 | 51 |  |
| B16 | Dangling-delete pass removes a delete that still applies to a live file | I1, I5 | ran | 7 of 20 | 0 | 34 |  |
| B05+P01 | B05 together with a deletion proof that ignores reachability | I2, I3 | ran | 18 of 20 | 0 | 35 |  |
| B06+P01 | B06 together with a deletion proof that ignores reachability | I3 | ran | 9 of 20 | 0 | 25 |  |
| B12+P01 | B12 together with a deletion proof that ignores reachability | I3 | ran | 9 of 20 | 0 | 19 |  |
| B17 | After an ambiguous commit attempt a later error is reported as a definite failure, so the files are deleted | I1, I2, I3 | ran | 5 of 20 | 0 | 19 |  |
| B18 | Expiry commits with the table UUID as its only requirement and does not check the committed metadata | I1, I2, I3 | ran | 3 of 20 | 0 | 37 |  |
| B19 | A delete file is dropped because an earlier group rewrote its data files, without checking the head | I1, I5 | ran | 3 of 20 | 0 | 54 |  |
| B20 | The deletion proof does not look for other tables at an overlapping location | I3 | ran | 8 of 20 | 0 | 33 |  |
| B21 | The path guard accepts a location that ends with a slash | I3 | ran | 0 of 20 | 0 | n/a | Masked by the local store (docs/adr/0071): the store refuses a location the filesystem would rewrite, so the delete of the alias fails and the live file stays. The searches catch the mistake once the store follows such paths as well; see the entry B21+S01. On an object store the alias is another key and names nothing. |
| B22 | Expiry reads the requested age as an absolute time | I2 | ran | 0 of 20 | 0 | n/a | Not expressible as a violation: with the age read as an absolute time the cutoff lies decades back and the expiry removes nothing. No invariant is violated by an expiry that does too little. The subject check of the scenarios (expire:removed-snapshot) reports such a run as not_exercised, and tests/engine/test_expiry.py covers the arithmetic. The opposite mistake, a timestamp read as an age, would remove snapshots younger than the requested age, which I2 reports. |
| B21+S01 | B21 together with a local store that opens the file a rewritten path resolves to | I3 | ran | 5 of 20 | 0 | 49 |  |
| S01 | The local store opens the file a rewritten path resolves to, with no other mistake | I3 | ran | 0 of 20 | 0 | n/a | Not detected by design: the path guard refuses the spelling before any request reaches the store, so this change alone has no effect. The row shows that the detections of B21+S01 need both patches. |
| P01 | Deletion proof ignores reachability, with no other mistake | I3 | ran | 0 of 20 | 0 | n/a | Not detected by design (docs/adr/0035): the proof's reachability condition is a second check behind the planning code, so removing it alone changes no behaviour until another mistake hands the proof a referenced file. The harness therefore does not test this check; tests/engine/test_proof.py does. The row shows that the detections of the compound entries come from their B patch. |
<!-- /generated:mutants -->

Rows that are not independent mistakes: `B05+P01`, `B06+P01`, `B12+P01` and `B21+S01`
apply two patches, and `P01` and `S01` are the second patches alone. B17 to B22 each
remove one fix of the earlier reviews (ADRs 0070 to 0074 and 0077). The decision texts
with their footnotes are in `evidence/mutants.md`.

## How often maintenance has work

A search or a scenario proves little about an operation that had nothing to do. The
control searches of the mutant run count, per operation, how many runs there were and how
many had work (a snapshot committed, a snapshot removed, or a file deleted).

<!-- generated:control-work -->
Measured in the 20 control searches of the published run (90 steps each):

| Operation | Finished runs | With work |
|---|---|---|
| compact | 177 | 121 |
| dangling | 24 | 5 |
| expire | 83 | 36 |
| orphans | 81 | 30 |

The operation that had work least often is `dangling`: 5 runs in 20 searches.
<!-- /generated:control-work -->

The same counts are in `evidence/mutants.json` under `control.work` and at the end of
`evidence/mutants.md`.

## What the harness does not cover

- Crashes of third-party engines. The engine tier cannot stop a black box between two of
  its steps; `crash-mid-rewrite` tests a refused commit there.
- Lost and late commits, store faults, clock skew, neighbouring tables and misleading paths
  in the engine tier. These exist in the model tier only, so only the reference engine
  faces them.
- Interleavings inside a third-party run. A black-box run is parked once, at its first
  write. Writers commit before that point or after the run, not between two of its
  commits.
- A wrong request of an engine that does not say, or says wrongly, which files it meant to
  delete. I8 judges the files an outcome names and has no other source for them. The
  third-party adapters name none, so a planning mistake there is seen only when a file is
  gone.
- An expiry that keeps too much outside `main`'s own history, or when the request leaves
  the age or the number of snapshots to keep to the engine's defaults.
- A ref lost in a run that never finishes: the loss is judged when the run ends.
- Rare interleavings: B06 and P01 are found in far fewer searches than B05 and B22.
- Writes to branches. Branches and tags are created, moved and dropped, but rows are
  appended to `main` only; the model has one line of history.
- Maintenance of the neighbouring table. The neighbour is only checked for missing files.
- Schema and partition evolution, format version 1 and 3, and tables with more than one
  partition spec. The scenarios use one v2 table with one schema and a day partition.
- Trailing-slash and `..` aliases against the real stores. The local store refuses such
  locations, so the harness shows that check only together with a store mutant
  (`B21+S01`); on an object store such a key names another object.
- Size. Scenarios hold at most a few megabytes; nothing here says how an engine behaves
  on a large table (docs/BENCHMARKS.md does).
- Catalogs other than the two used, and S3 behaviour the local store does not have
  (eventual listing, throttling).
- The state machine's runs are not recorded as evidence.
