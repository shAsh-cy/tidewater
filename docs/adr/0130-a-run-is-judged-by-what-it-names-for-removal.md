# 0130: A run is judged by what it names for removal, and by what an expiry keeps

Status: accepted

## Context

Six mutants were published with no detection in 20 searches (ADR 0035): B05 and B06, where
the planner asks for a wrong delete and the deletion proof refuses it; P01, the proof
without its reachability check; B22, an expiry that reads an age as an absolute time and
removes nothing; B21 and S01, the two halves of the trailing-slash defect.

Reading the runs showed that four of these misses belonged to the harness:

- The outcome of an expiry lists the files it dropped from the metadata
  (`Outcome.files_removed`). Under B05 that list holds files the metadata still references.
  Nobody compared the two.
- Every staged commit landed after a cleanup's first phase, so after its listing. No commit
  landed during a listing, the case in which a cleanup must load the metadata again, and
  none landed between the reachability check and the deletes, the case only the proof covers.
- I9 asked whether files were left behind. Nobody asked whether snapshots were.

## Decision

1. I8 judges the files an outcome names for removal (`files_removed` of the outcome and of
   its groups) for expiry and orphan cleanup, whatever the outcome's kind. It reports a file
   that every version of the table has referenced since the metadata the run had to judge the
   file by. For an expiry that is what its own first commit left; an expiry that committed
   nothing is not judged. For an orphan cleanup it is what was current when the listing that
   first returned the file ended. Locations are compared in the normalized form of ADR 0071.
2. A new operation, `during-listing`, lets another client act after a maintainer's listing
   has returned every object and before the maintainer learns that it is complete. The
   journaled store calls back at that point, which is also where the harness records what
   the table references.
3. `staged_race` commits the slow writer's files at one of three points: during the
   listing, after it, or after the reachability check. Its weight rises from 2 to 6. A new
   motif, `carried_manifests`, expires snapshots whose manifests the retained ones share.
4. I9 also covers snapshots. After an expiry that ended `committed` or `nothing-to-do`, and
   whose request gave an age and a number of snapshots to keep, no snapshot remains that had
   to go by every version of the table from the start of the run to its last commit (to its
   end when it committed nothing). A snapshot has to go when it is in `main`'s history and no
   other ref's, and no retention rule keeps it: neither the request, nor the table's
   `history.expire` properties, nor the retention fields of `main`. Where they differ the
   rule that keeps more counts.
5. The group of an orphan cleanup that ended `safety-abort` lists the paths the proof
   refused, as ADR 0022 says it should. Before, only the first was named, in the reason. An
   abort because another table shares the location names the other table and lists no path:
   it refuses the location, and no single file was found wanting.
6. Between two steps the harness knows a run's history from two records. A catalog of the
   maintainer notes every commit that was applied, with the table as the engine had last
   loaded it when it sent the commit. The metadata log gives every version in between,
   whoever made it (`harness/history.py`).
7. The excuse of ADR 0038 for a lost ref is decided by these records and no longer by the
   step at which the ref was created. It holds when the expiry's own commit removed the ref
   with its snapshot, the metadata file that commit replaced had the ref, and the last load
   before the commit did not. The ref must also be younger than the start of the phase that
   sent the commit: an engine that commits from the load of an earlier phase has to load
   again. Such a loss is judged when the run ends: excused after `safety-abort`, `failed` or
   a crash, when the run itself deleted no file of the snapshot. Another maintainer may
   rightly clean them up before that.
8. B05, B06, B22 and P01 lose their decision texts, so the gate requires a detection.

## Why these rules raise no false alarm

- A commit may land after the reachability check and make the proof refuse a file that was
  rightly a candidate. That file was not referenced when the listing ended, so it does not
  count. `tests/harness/test_claims.py` runs a correct cleanup with the commit at each of
  the three points.
- A file may lose its last reference while the cleanup runs, and may even be registered
  again before the run ends. Some version in between does not reference it.
- An engine may list in several parts and load the table between them. For what the earlier
  parts returned that load was new enough; only files of a later part need a later load.
- A rollback, an append, a tag that comes and goes, or a retention setting may keep a
  snapshot at the moment the engine chooses. That moment is one of the versions.
- A commit or a dropped ref of another client is never taken for the run's own.
- A version of the table that cannot be read, or that the metadata log no longer reaches,
  leaves that rule unjudged. The run then carries an observation, and `tidewater mutants`
  prints how often that happened next to the number of excused ref losses. Metadata files
  may be plain or gzip.

A crash is no way to hide a loss. A ref that the last load showed is reported at once,
whatever happens to the run, and an unseen ref is reported when the run deleted a file
of its snapshot. `tests/harness/test_claims_refs.py` holds an engine for each case. What a crash does
hide is whether the engine would have noticed: a process that dies right after its commit
cannot say so.

## B21 and S01 remain undetected

The attempt was to find a request or an outcome that differs in a way every engine must
avoid.

- S01 alone widens what the local store accepts. The engine takes the locations of
  manifests, data files and delete files from metadata, and checks each with `PathGuard`
  before it reads, writes or deletes it; the guard refuses the spelling. Names from a
  listing are spelled by the store. The one location that passes no guard is that of the
  metadata file, which the catalog loads; the catalogs of the harness write it themselves,
  without a trailing slash or a relative segment. So nothing the harness can put into a
  table reaches the code S01 changes. A catalog that hands out a misspelled metadata location
  would.
- B21 alone lets a spelling with a trailing slash through the guard. In an expiry the proof
  then sends HEAD for the alias, the local store refuses, and the run ends `failed` where it
  ended `safety-abort`. In both cases no file is deleted and the metadata is the same, and
  both kinds are honest about a run that stopped before its file cleanup. A rule against the
  HEAD request would be wrong: on an object store the key with the trailing slash is another
  object, and an engine may look it up and delete it.
- B21 also changes which listed objects a cleanup considers: `find_candidates` then accepts an
  old empty key that ends in a slash, the directory marker some S3 clients write. The local
  store never lists one, so the model tier cannot show it. On an object store such a marker
  is unreferenced, and I9 neither asks for its removal nor forbids it.

The requests were checked over the first 20 directed searches when this was written: on
unmodified code no request of a maintainer named a location the filesystem would rewrite.
With B21 the only such requests were HEAD, and the number of deletes was the same.

`B21+S01` shows that the harness sees the damage when both halves are present.

## Rejected alternatives

- Counting `safety-abort` as a detection: rejected in ADR 0035, and still. After the
  reachability check a correct cleanup aborts too.
- Judging by the start and the end of a run only: this was the first form of both rules. It
  reported correct engines for a snapshot in use, or a file unreferenced, only in between.
- Excusing every ref lost in a run that crashed: a run that removes a ref it had seen could
  then hide it by dying.
- Judging named files by the table at the end of the run alone: a correct cleanup that
  loses the race after its check would be reported.
- Judging B06 with the commit after the listing: the metadata at the end of the listing does
  not reference the file yet, so the request cannot be told from one that lost a race.
- Running the new schedules once at the end of every search: a fixed schedule per mutant
  encodes the answer (ADR 0035).

## Consequences

- Every seed of the directed search gives another run than before, because the motif
  weights changed. All published counts have to be measured again.
- `P01` is detected by itself, so detections of `B05+P01` and `B06+P01` are not evidence for
  the B patch alone.
- I8 is an expected invariant of every mutant that can make the planner name a file in use:
  B04, B05, B06, `B05+P01` and `B06+P01`. The runs that also fired I2 or I3 are listed per
  search in `evidence/mutants.json`.
- The records of point 6 exist in the model tier only, so I8 judges named files there and
  nowhere else, and the engine tier has no excuse for a ref lost between a load and a
  commit. The snapshot rule of I9 applies in both. In the engine tier it uses every version
  up to the end of the run, as far as the metadata log reaches and its files can be read;
  otherwise the run is not judged by it, and says so in its observations.
- A lost ref of a run that is still in flight when a script ends is not judged. Every motif
  and scenario ends its runs.
