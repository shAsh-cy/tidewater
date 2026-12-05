| Mutant | Mistake | Expected | Detected | Fired | Median steps | Median seconds |
| --- | --- | --- | --- | --- | --- | --- |
| B01 | Skip validation of new position deletes against the rewrite group | I5 | 14 of 20 | I5 | 16 | 5.067 |
| B02 | Commit replacement files with a new sequence number instead of the starting one | I5 | 9 of 20 | I5 | 22 | 6.94 |
| B03 | Orphan cleanup ignores the grace window | I3, I4 | 13 of 20 | I4 | 47 | 13.54 |
| B04 | Reachable set computed from main only | I2, I3 | 18 of 20 | I3 | 58.5 | 16.173 |
| B05 | Expiry deletes a file still referenced through a manifest shared with a retained snapshot | I2, I3 | 0 of 20 | none |  |  |
| B06 | Orphan cleanup computes the reachable set before listing | I3 | 0 of 20 | none |  |  |
| B07 | Equality-delete applicability uses <= instead of < | I1 | 18 of 20 | I1 | 38.5 | 13.635 |
| B08 | Off-by-one when applying positions (1-based) | I1 | 19 of 20 | I5 | 31 | 19.964 |
| B09 | Last record batch of a bin dropped on flush | I1 | 20 of 20 | I1 | 12 | 5.748 |
| B10 | Rows written under the wrong partition value | I1, I7 | 20 of 20 | I7, I5 | 13 | 3.803 |
| B11 | Retry rebuilds manifests without re-running validation | I5 | 7 of 20 | I5 | 16 | 4 |
| B12 | Files deleted after an ambiguous commit that actually landed | I3 | 0 of 20 | none |  |  |
| B13 | Row lineage columns not preserved (v3) | I6 | not applicable | none |  |  |
| B14 | Snapshot summary counts computed from planned rather than committed files | I7 | 20 of 20 | I7 | 13 | 4.111 |
| B15 | Conflict swallowed and reported as success | I8 | 14 of 20 | I8 | 42 | 14.021 |
| B16 | Dangling-delete pass removes a delete that still applies to a live file | I1, I5 | 11 of 20 | I5 | 33 | 24.145 |
| B05+P01 | B05 together with a deletion proof that ignores reachability | I2, I3 | 20 of 20 | I3 | 28.5 | 25.435 |
| B06+P01 | B06 together with a deletion proof that ignores reachability | I3 | 8 of 20 | I3 | 30.5 | 22.736 |
| B12+P01 | B12 together with a deletion proof that ignores reachability | I3 | 7 of 20 | I3 | 78 | 43.432 |

Control: 20 of 20 searches on the unmutated package ended with no violation. Budget: 90 steps per search.
