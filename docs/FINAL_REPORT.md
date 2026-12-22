# Final report

State of Tidewater at the end of its third iteration. This version was written before the final run
of `make full` in a fresh clone, so it gives no result of that run. `docs/STATUS.md` shows for each gate
whether it was run on the current code.

## 1. The final run

Not done when this version was written.

## 2. What was asked and what came of it

### Not verified

- The two GitHub workflows. They start by hand only and have never run on GitHub.
- The deployment of the site, and any cloud object store.
- The site in Firefox, in Safari and with a screen reader. Only Chromium was used.
- Third-party engines at other versions or with other settings, and tables of more than a few files.

## 3. What changed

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
  connection kept every table description it had read. Each seed now has a connection of its own, and a soak stops by itself when a process
  holds too much (ADR 0140).
- **Spark** is an optional third reader and a baseline for the benchmarks. It found that our manifests
  declared one field with the wrong type, which is repaired.
- **The site.** A landing page with a WebGL2 water, an explorer with real addresses, and a guide.
  It says near its top that Tidewater is a command-line tool and that the site shows recorded results.
- **Live mode.** `tidewater live --scenario <name>` runs a scenario on the reader's machine and opens the
  explorer on that result, marked "Live run on this machine". The page only reads, on 127.0.0.1.
- **A beginner guide** whose commands are run by a gate.

## 4. What was cut, and why

The owner set a limit of eight hours for the end of the work, from 2026-12-22 22:16 UTC to 2026-12-23 06:16 UTC.

| Cut | Reason |
|---|---|
| Splitting the harness's `World` class (H4) | Structure only. It changes no result |
| Faster rewrites with less memory (P1) | Not finished. Both targets stay missed |
| A higher step rate of the soak | Only the growth of memory was repaired |
| `tidewater live --table` | Live mode shows scenarios. `tidewater inspect` gives the health of a table as text |
| The 6-hour soak | It does not fit in the limit. The soak of the final run is set to one hour |
| A root of its own for each model-tier world (H2) | The check rejected it: it could hide a violation. It had shown no gain in speed |

The 6-hour soak, on a machine that does nothing else:

```
make soak SOAK_SECONDS=21600
make report
```

## 5. Findings in other projects

One finding in a third-party engine and one in an open pull request of PyIceberg are pending. Nothing
was filed. Their details are withheld here (ADR 0125). `docs/FINDINGS.md` and `docs/UPSTREAM.md` give
what can be said.

## 6. How the work was checked

Each component had a check that was separate from its construction and started from the code, not
from the explanation of who wrote it. `docs/COMPONENTS.md` has the verdict, the tests and the
open items of each. In the last eight hours each component had one checker and one round of repairs, and only these faults blocked a
merge: possible data loss, a wrong verdict, a false statement, a leak or a broken main path. All
others are listed as open.

## 7. The history of this repository

The history was regrouped before the first push into fewer than a hundred commits by topic, with the dates of
the work in them. The final files were compared and are the same. Older versions of files that held
withheld details, a local path or pictures of old results are left out of the commits before the one
that repaired them, so a commit in the middle of the history may not build or pass its gate.

## 8. Largest risks

1. **The search is small.** A model-tier world runs a few steps per second.
2. **The harness can be wrong.** It produced false violations twice, and its independent testers found
   faults in it in every round. "No violation" means that this harness found none.
3. **Narrow reality.** One machine, a local gateway, small tables, one version of each engine.
4. **Rewrite time and memory** of the reference engine miss their targets.
5. **Never run in public.** Neither the workflows nor the deployment were ever executed.
