# Final report

State of Tidewater at the end of its third iteration, 2026-12-23. The numbers come from one run of
`make full` in a fresh clone, on 2026-12-22 and 2026-12-23. They are in the generated tables of
`docs/STATUS.md`, `docs/HARNESS.md`, `docs/BENCHMARKS.md` and `docs/COST_MODEL.md`, which are the
documents to trust if this text differs.

## 1. The final run

`make full` ran once, from 23:57 to 02:52 UTC, on one machine with 6 cores. Other work ran beside it:
the load average was between 4 and 33. Every gate in it passed.

**The run itself ended as failed, at its last step.** The search for withheld details found that
`tools/withheld_digests.json` did not cover the record which the new matrix had just made of the
pending finding. The digests were written again. That search and the text check, the two steps that
were left, then passed. Nothing withheld was found. The run was not repeated.

| Gate | Result | Time | Target |
|---|---|---|---|
| `make check-fast`, after the run, load average 3.7 at the start | pass | 1 min 25 s | under 2 min, met |
| `make check`, load average 23.5 at the start | pass | 39 min 7 s | under 12 min, missed |
| `make full`, with a soak of one hour | failed at the last step, see above | 169 min 26 s | under 120 min, missed |

| Part of `make full` | What it ran |
|---|---|
| Python tests | 2,307 passed, coverage 95.56 % |
| Web tests | 713 passed |
| Browser tests | 340 and 46 passed |
| Tests at two dates | 3 passed |
| Slow tests, engine-tier tests | 22 and 32 passed |
| Injected bugs | 540 searches, 27 bugs, 1 does not apply |
| Engine matrix | 28 of 28 cells ran |
| Soak | 42,443 steps, 663 seeds, no violation |
| Benchmarks | 9 results, 6 of 6 engine rows |
| Commands of the guide | 46 run, 8 not run, each with its reason |

## 2. What was asked and what came of it

### Met

- A soak that does not grow. The mean of each of the five workers was 298 to 304 MiB in the first
  quarter of the hour and 298 to 318 MiB in the last. The highest figure was 346 MiB. How it goes on
  after an hour was not measured.
- `make check-fast` in under two minutes, on a machine that is not busy.
- Frame time of the time-lapse: at most 33 ms asked, 16.8 ms measured at the 95th percentile. Measured by
  itself after the run, load average 5.6.
- Every planted bug is found, or has a written reason why it is not. B21 and S01 are the two that are not.
- The engine cell of PyIceberg on `two-maintainers` now tests what the scenario is for.
- Planning time and orphan scan within their targets.
- A landing page, a guide whose commands are tested, and a live mode.

### Not met

- **The soak of 6 hours or 1,000,000 steps.** It ran for one hour.
- **Rewrite time:** 2.31 times the floor, target 1.30.
- **Rewrite memory:** 4.18 times the target file size, target 3.
- **`make check` in 12 minutes** and **`make full` in 120 minutes.**
- **Thousands of seeds a minute.** The soak did 663 seeds in an hour.
- **Benchmarks on a quiet machine.** The load average of each suite is in `docs/BENCHMARKS.md`.
- Two cells of the matrix still do not reach what their scenario tests: Zamboni on `merge-pressure`
  and iceberg-go on `race-the-merge`.

### Not verified

- The two GitHub workflows. They start by hand only and have never run on GitHub.
- Any cloud object store.
- The site in Firefox, in Safari and with a screen reader. Only Chromium was used.
- Third-party engines at other versions or with other settings, and tables of more than a few files.

## 3. Before and after

"Before" is the state of 2026-12-15, before this iteration. "After" is the final run.

| | Before | After |
|---|---|---|
| `make check-fast` | 39 min 3 s, busy machine | 1 min 25 s, quieter machine |
| `make check` | 56 min 17 s | 39 min 7 s |
| Python tests, web tests | 1,596 and 692 | 2,307 and 713 |
| Published soak | 1,024 steps, 16 seeds, 10 minutes | 42,443 steps, 663 seeds, one hour |
| Soak steps per second | 1.59 on one worker | 11.7 on five workers |
| Injected bugs caught | 21 of 27 | 25 of 27 |
| Engine matrix | 24 pass, 1 finding, 3 not exercised | 25 pass, 1 finding, 2 not exercised |
| Rewrite time over its floor | 1.90 (1.15 s) | 2.31 (0.977 s) |
| Rewrite memory over target file size | 3.50 | 4.18 |
| Planning time over its floor | 1.35 | 1.48 |
| Orphan scan over its floor | 0.936 | 1.08 |
| Frame time, 95th percentile | 33.4 ms | 16.8 ms |
| JavaScript of the explorer | 88.6 KB | 97.4 KB |

The times of the two columns come from different loads of the machine, so a difference between them is
not a measured effect of the code. The rewrite is faster in seconds and slower against its floor,
because the floor became faster still. Rewrite memory is higher than before, and the reason was not
looked for.

## 4. What changed

- **Status that can be trusted.** Every gate writes a stamp, and the status table is made from the
  stamps. A skipped part is no longer reported as a pass.
- **Withheld findings.** Details of a violation in somebody else's engine stay out of every document,
  picture and page until its report is public.
- **Injected bugs.** Two invariants judge what a run names for removal by what the run had to know.
- **One listener per maintainer.** Engines that overlap are held apart by their own proxy listeners
  and not by a wait of one second. The independent check found two faults in the new proxies. A
  request that was cut off could be counted as sent, and a commit fault could be counted although
  the catalog had not done what it needs. Both are repaired. Runs repeated after the repair gave no
  sign that a published result rested on them. This is indirect: the raw
  traffic of the original runs was not kept.
- **Memory of the soak.** A soak grew until the system ended it, because one database
  connection kept every table description it had read. Each seed now has a
  connection of its own, and a soak stops by itself when a process holds too much (ADR 0140).
- **Spark** is an optional third reader and a baseline for the benchmarks. It found that our manifests
  declared one field with the wrong type, which is repaired.
- **The site.** A landing page with a WebGL2 water, an explorer with real addresses, and a guide.
  It says near its top that Tidewater is a command-line tool and that the site shows recorded results.
- **Live mode.** `tidewater live --scenario <name>` runs a scenario on the reader's machine and opens the
  explorer on that result, marked "Live run on this machine". The page only reads, on 127.0.0.1.
- **A beginner guide** whose commands are run by a gate.

## 5. What was cut, and why

The owner set a limit of eight hours for the end of the work, from 2026-12-22 22:16 UTC to 2026-12-23 06:16 UTC.

| Cut | Reason |
|---|---|
| Splitting the harness's `World` class (H4) | Structure only. It changes no result |
| Faster rewrites with less memory (P1) | Not finished. Both targets stay missed |
| A higher step rate of the soak | Only the growth of memory was repaired |
| `tidewater live --table` | Live mode shows scenarios. `tidewater inspect` gives the health of a table as text |
| The 6-hour soak | It does not fit in the limit. The soak ran for one hour |
| A root of its own for each model-tier world (H2) | The check rejected it: it could hide a violation. It had shown no gain in speed |

The 6-hour soak, on a machine that does nothing else:

```
make soak SOAK_SECONDS=21600
make report
```

## 6. Findings in other projects

One finding in a third-party engine and one in an open pull request of PyIceberg are pending. Nothing
was filed. Their details are withheld here (ADR 0125). `docs/FINDINGS.md` and `docs/UPSTREAM.md` give
what can be said.

## 7. How the work was checked

Each component had a check that was separate from its construction and started from the code, not
from the explanation of who wrote it. `docs/COMPONENTS.md` has the verdict, the tests and the
open items of each. In the last eight hours each component had one checker and
one round of repairs, and only these faults blocked a merge: possible data loss, a wrong verdict, a false statement, a leak or a broken main path. All
others are listed as open.

## 8. The history of this repository

The history was regrouped before the first push into 96 commits by topic, with the dates of the work in them. The
few commits after those publish the final run. The final files were compared and are the same. Older versions of files that held
withheld details, a local path or pictures of old results are left out of the commits before the one
that repaired them, so a commit in the middle of the history may not build or pass its gate.

## 9. Largest risks

1. **The search is small.** A model-tier world runs a few steps per second.
2. **The harness can be wrong.** It produced false violations twice, and its independent testers found
   faults in it in every round. "No violation" means that this harness found none.
3. **Narrow reality.** One machine, a local gateway, small tables, one version of each engine.
4. **Rewrite time and memory** of the reference engine miss their targets.
5. **Workflows never run on GitHub.** The site is deployed since 2026-12-23, after the final run, at
   <https://tidewater.ashyato4.workers.dev/>. `docs/STATUS.md` says how it was checked.
