| Mutant | Mistake | Expected | Detected | Fired | Other | Median steps | Median seconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B01 | Skip validation of new position deletes against the rewrite group | I5 | 14 of 20 | I1, I5, I2 | 0 | 49 | 7.187 |
| B02 | Commit replacement files with a new sequence number instead of the starting one | I5 | 5 of 20 | I1, I5, I2 | 0 | 71 | 9.769 |
| B03 | Orphan cleanup ignores the grace window | I3, I4 | 7 of 20 | I4 | 0 | 24 | 2.873 |
| B04 | Reachable set computed from main only | I2, I3, I8 | 14 of 20 | I2, I3, I8 | 0 | 27.5 | 3.957 |
| B05 | Expiry deletes a file still referenced through a manifest shared with a retained snapshot | I2, I3, I8 | 20 of 20 | I8 | 0 | 22.5 | 2.038 |
| B06 | Orphan cleanup computes the reachable set before listing | I3, I8 | 9 of 20 | I8 | 0 | 41 | 5.805 |
| B07 | Equality-delete applicability uses <= instead of < | I1 | 14 of 20 | I1, I2 | 0 | 41.5 | 4.479 |
| B08 | Off-by-one when applying positions (1-based) | I1 | 19 of 20 | I1, I5, I2 | 0 | 32 | 3.618 |
| B09 | Last record batch of a bin dropped on flush | I1 | 20 of 20 | I1, I2 | 0 | 8.5 | 1.673 |
| B10 | Rows written under the wrong partition value | I1, I7 | 20 of 20 | I7 | 0 | 11 | 1.905 |
| B11 | Retry rebuilds manifests without re-running validation | I5 | 3 of 20 | I1, I5 | 0 | 49 | 5.422 |
| B12 | Files deleted after an ambiguous commit that actually landed | I3 | 3 of 20 | I1, I3, I7, I2 | 0 | 67 | 7.605 |
| B13 | Row lineage columns not preserved (v3) | I6 | not applicable [1] | none | 0 |  |  |
| B14 | Snapshot summary counts computed from planned rather than committed files | I7 | 19 of 20 | I7 | 1 (I7) | 10 | 1.844 |
| B15 | Conflict swallowed and reported as success | I8 | 9 of 20 | I8 | 0 | 28 | 2.844 |
| B16 | Dangling-delete pass removes a delete that still applies to a live file | I1, I5 | 7 of 20 | I1, I5 | 0 | 41 | 8.949 |
| B05+P01 | B05 together with a deletion proof that ignores reachability | I2, I3, I8 | 20 of 20 | I8, I1, I3, I2 | 0 | 22.5 | 2.409 |
| B06+P01 | B06 together with a deletion proof that ignores reachability | I3, I8 | 15 of 20 | I1, I3 | 0 | 30 | 3.761 |
| B12+P01 | B12 together with a deletion proof that ignores reachability | I3 | 13 of 20 | I1, I3, I7, I2 | 0 | 48 | 6.17 |
| B17 | After an ambiguous commit attempt a later error is reported as a definite failure, so the files are deleted | I1, I2, I3 | 3 of 20 | I1, I3, I7, I2 | 0 | 67 | 8.02 |
| B18 | Expiry commits with the table UUID as its only requirement and does not check the committed metadata | I1, I2, I3 | 3 of 20 | I2 | 0 | 43 | 4.772 |
| B19 | A delete file is dropped because an earlier group rewrote its data files, without checking the head | I1, I5 | 5 of 20 | I1, I2, I5 | 0 | 54 | 6.065 |
| B20 | The deletion proof does not look for other tables at an overlapping location | I3 | 5 of 20 | I3 | 0 | 24 | 2.453 |
| B21 | The path guard accepts a location that ends with a slash | I3 | 0 of 20 [2] | none | 0 |  |  |
| B22 | Expiry reads the requested age as an absolute time | I2, I9 | 20 of 20 | I9 | 0 | 15 | 1.842 |
| B21+S01 | B21 together with a local store that opens the file a rewritten path resolves to | I3 | 2 of 20 | I1, I3 | 0 | 59.5 | 6.051 |
| S01 | The local store opens the file a rewritten path resolves to, with no other mistake | I3 | 0 of 20 [3] | none | 0 |  |  |
| P01 | Deletion proof ignores reachability, with no other mistake | I3 | 8 of 20 | I1, I3 | 0 | 49.5 | 5.023 |

Detected: searches in which an expected invariant fired at a maintenance step. Other: searches with any other violation; they are not detections.

Control: 20 of 20 searches on the unmutated package ended with no violation. Budget: 90 steps per search.

Left open in the control searches (in all searches): 3 (56) ref losses excused, 0 (0) times a rule was not applied because a table version could not be read.

Work in the control searches: finished maintenance runs, and how many of them
changed the table or deleted an object.

| Operation | Runs | With work |
| --- | --- | --- |
| compact | 157 | 119 |
| dangling | 16 | 2 |
| expire | 75 | 40 |
| orphans | 78 | 23 |

[1] B13: Not applicable (docs/adr/0005): no engine under test rewrites rows of a format v3 table, so there is no code that could lose row lineage; compaction of v3 tables is refused.

[2] B21: Masked by the local store (docs/adr/0071): the store refuses a location the filesystem would rewrite, so the delete of the alias fails and the live file stays. The searches catch the mistake once the store follows such paths as well; see the entry B21+S01. On an object store the alias is another key and names nothing, so a request for it is no violation either (docs/adr/0130).

[3] S01: Not observable (docs/adr/0130): the path guard refuses the spelling before any request reaches the store, and the metadata location, which passes no guard, is written by the catalog itself. So nothing a search can put into the table reaches the changed code. The row shows that the detections of B21+S01 need both patches.
