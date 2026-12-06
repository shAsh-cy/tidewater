| Mutant | Mistake | Expected | Detected | Fired | Other | Median steps | Median seconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B01 | Skip validation of new position deletes against the rewrite group | I5 | 10 of 20 | I1, I5, I2 | 0 | 29 | 3.955 |
| B02 | Commit replacement files with a new sequence number instead of the starting one | I5 | 7 of 20 | I1, I5, I2 | 0 | 63 | 9.562 |
| B03 | Orphan cleanup ignores the grace window | I3, I4 | 6 of 20 | I4 | 0 | 31.5 | 4.739 |
| B04 | Reachable set computed from main only | I2, I3 | 16 of 20 | I2, I3 | 0 | 50.5 | 7.276 |
| B05 | Expiry deletes a file still referenced through a manifest shared with a retained snapshot | I2, I3 | 0 of 20 [1] | none | 0 |  |  |
| B06 | Orphan cleanup computes the reachable set before listing | I3 | 0 of 20 [2] | none | 0 |  |  |
| B07 | Equality-delete applicability uses <= instead of < | I1 | 16 of 20 | I1, I2 | 0 | 52.5 | 8.136 |
| B08 | Off-by-one when applying positions (1-based) | I1 | 18 of 20 | I1, I5, I2 | 0 | 25 | 3.104 |
| B09 | Last record batch of a bin dropped on flush | I1 | 20 of 20 | I1, I2 | 0 | 10.5 | 1.917 |
| B10 | Rows written under the wrong partition value | I1, I7 | 20 of 20 | I7, I1, I5 | 0 | 11 | 1.64 |
| B11 | Retry rebuilds manifests without re-running validation | I5 | 3 of 20 | I1, I5, I2 | 0 | 23 | 2.114 |
| B12 | Files deleted after an ambiguous commit that actually landed | I3 | 5 of 20 | I1, I3, I7 | 0 | 19 | 5.136 |
| B13 | Row lineage columns not preserved (v3) | I6 | not applicable [3] | none | 0 |  |  |
| B14 | Snapshot summary counts computed from planned rather than committed files | I7 | 19 of 20 | I7 | 1 (I7) | 11 | 2.71 |
| B15 | Conflict swallowed and reported as success | I8 | 13 of 20 | I8 | 0 | 51 | 11.551 |
| B16 | Dangling-delete pass removes a delete that still applies to a live file | I1, I5 | 7 of 20 | I1, I5 | 0 | 34 | 5.566 |
| B05+P01 | B05 together with a deletion proof that ignores reachability | I2, I3 | 18 of 20 | I3, I1, I2 | 0 | 35 | 5.243 |
| B06+P01 | B06 together with a deletion proof that ignores reachability | I3 | 9 of 20 | I1, I3 | 0 | 25 | 3.721 |
| B12+P01 | B12 together with a deletion proof that ignores reachability | I3 | 9 of 20 | I1, I3, I7, I2 | 0 | 19 | 5.481 |
| B17 | After an ambiguous commit attempt a later error is reported as a definite failure, so the files are deleted | I1, I2, I3 | 5 of 20 | I1, I3, I7 | 0 | 19 | 4.531 |
| B18 | Expiry commits with the table UUID as its only requirement and does not check the committed metadata | I1, I2, I3 | 3 of 20 | I2, I1 | 0 | 37 | 5.767 |
| B19 | A delete file is dropped because an earlier group rewrote its data files, without checking the head | I1, I5 | 3 of 20 | I1, I5, I2 | 0 | 54 | 12.284 |
| B20 | The deletion proof does not look for other tables at an overlapping location | I3 | 8 of 20 | I3 | 0 | 33 | 4.826 |
| B21 | The path guard accepts a location that ends with a slash | I3 | 0 of 20 [4] | none | 0 |  |  |
| B22 | Expiry reads the requested age as an absolute time | I2 | 0 of 20 [5] | none | 0 |  |  |
| B21+S01 | B21 together with a local store that opens the file a rewritten path resolves to | I3 | 5 of 20 | I1, I3, I2 | 0 | 49 | 6.075 |
| S01 | The local store opens the file a rewritten path resolves to, with no other mistake | I3 | 0 of 20 [6] | none | 0 |  |  |
| P01 | Deletion proof ignores reachability, with no other mistake | I3 | 0 of 20 [7] | none | 0 |  |  |

Detected: searches in which an expected invariant fired at a maintenance step. Other: searches with any other violation; they are not detections.

Control: 20 of 20 searches on the unmutated package ended with no violation. Budget: 90 steps per search.

Work in the control searches: finished maintenance runs, and how many of them
changed the table or deleted an object.

| Operation | Runs | With work |
| --- | --- | --- |
| compact | 177 | 121 |
| dangling | 24 | 5 |
| expire | 83 | 36 |
| orphans | 81 | 30 |

[1] B05: Masked by the engine's deletion proof (docs/adr/0035): every delete is checked again against the table metadata as re-read at delete time, so this one mistake cannot remove a referenced file and no invariant is violated. The searches do catch it once the proof's reachability condition is removed as well; see the entry B05+P01.

[2] B06: Masked by the engine's deletion proof (docs/adr/0035): every delete is checked again against the table metadata as re-read at delete time, so this one mistake cannot remove a referenced file and no invariant is violated. The searches do catch it once the proof's reachability condition is removed as well; see the entry B06+P01.

[3] B13: Not applicable (docs/adr/0005): no engine under test rewrites rows of a format v3 table, so there is no code that could lose row lineage; compaction of v3 tables is refused.

[4] B21: Masked by the local store (docs/adr/0071): the store refuses a location the filesystem would rewrite, so the delete of the alias fails and the live file stays. The searches catch the mistake once the store follows such paths as well; see the entry B21+S01. On an object store the alias is another key and names nothing.

[5] B22: Not expressible as a violation: with the age read as an absolute time the cutoff lies decades back and the expiry removes nothing. No invariant is violated by an expiry that does too little. The subject check of the scenarios (expire:removed-snapshot) reports such a run as not_exercised, and tests/engine/test_expiry.py covers the arithmetic. The opposite mistake, a timestamp read as an age, would remove snapshots younger than the requested age, which I2 reports.

[6] S01: Not detected by design: the path guard refuses the spelling before any request reaches the store, so this change alone has no effect. The row shows that the detections of B21+S01 need both patches.

[7] P01: Not detected by design (docs/adr/0035): the proof's reachability condition is a second check behind the planning code, so removing it alone changes no behaviour until another mistake hands the proof a referenced file. The harness therefore does not test this check; tests/engine/test_proof.py does. The row shows that the detections of the compound entries come from their B patch.
