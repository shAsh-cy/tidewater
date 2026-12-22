# Components

Ledger of the third iteration. One row per component: what is tested, who accepted it, and
what stays open. A component is accepted by a validator that neither built nor tested it. At
most three rounds are spent on one component; what is not met after that is listed as open
here and in `docs/STATUS.md`. One exception, set by the owner on 2026-12-21: a high fault in T1
is not waived by that limit. T1 is worked on until none is open, and only the components that
depend on it wait.

| ID | Component | State | Tests by type | Coverage | Verdict | Commit | Open items |
|---|---|---|---|---|---|---|---|
| T1 | Truthful status, gate stamps, disclosure | round 5 built; being validated again | | | | | |
| H1 | Undetected injected bugs | not started | | | | | |
| H2 | Per-table locations and manifest cache | not started | | | | | |
| H3 | One proxy listener per maintainer | not started | | | | | |
| H4 | World class split, option groups | not started | | | | | |
| H5 | Soak memory and step rate | not started | | | | | |
| P1 | Rewrite time and memory | not started | | | | | |
| P2 | Gate times | not started | | | | | |
| S1 | Spark reader and baseline, v3, partition spec, CI | not started | | | | | |
| W1 | Water engine | round 2: six medium and four low faults being fixed | | | | | |
| W2 | Landing page | not started | | | | | |
| W3 | Explorer | not started | | | | | |
| W4 | Guide page and shared shell | not started | | | | | |
| G1 | Beginner guide | not started | | | | | |
