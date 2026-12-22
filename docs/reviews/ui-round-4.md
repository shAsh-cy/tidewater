# Independent UI review, round 4

## Verdict

I opened all 186 screenshots and judged them only from the images, plus `docs/reviews/ui-round-3.md`. The design holds up well on real data in most places: the hero fits at 1366x768, the new "Observed" and "Not exercised" statuses do not look like passes in the matrix, every state is designed, and all five round 3 high and medium findings are resolved or nearly so. Real data has introduced one criterion violation: a mobile playback is 439 px wide in a 390 px viewport because one unbroken word pushes the page sideways. There are also several medium problems that come from real content: raw tool output and repository paths in playback, notes and decisions; a run-on finding header; a crushed "Injected mistake" column on the real 28-row table; and a pass-styled pill inside a "Not exercised" detail. Contrast was judged by eye, not measured. Does not pass.

Method limits: I could not crop or zoom. Captures taller than about 2,600 px were shown downscaled, so the long mobile pages (`cost-ready-390x844-*` at 7,923 px, `teeth-ready-390x844-*` at 10,138 px, `matrix-playback-*-390x844-*` at 5,800 to 6,800 px) and `teeth-ready-1366x768-*` / `-1440x900-*` were judged for structure, with text read from their desktop or sample twins where possible. Pixel positions are estimates.

## High

**H1. The page scrolls horizontally at 390 in the finding playback.**
- Files: `matrix-playback-finding-390x844-light.png`, `matrix-playback-finding-390x844-dark.png`.
- Both captures are 439 px wide; every other 390 capture is exactly 390.
- The narration line and a row of "All steps" contain one long unbroken word. It runs past the right edge of its box and widens the whole page by 49 px.
- Change: break long tokens in narration, step list and reason text (wrap anywhere), and constrain those containers to the viewport width. This is a real-data regression against the "no horizontal scroll at 390x844" criterion.

## Medium

**M1. Raw tool output is shown as user-facing text.**
- Files: all `matrix-playback-finding-*`, `matrix-playback-not-exercised-*`, `matrix-playback-pass-*`, `matrix-ready-*`, `teeth-ready-*`, `cost-ready-*`.
- Not-exercised playback steps 22, 42 and 46: "exit 0; stdout: 'db.t: 27 delete file(s), 0 dangling' stderr: ''", with a literal "\n" in step 42. Step 44 shows "[blocker] equality-deletes: ... (DataScan._plan_files_local) ...".
- Pass playback step 8: "ValidationConflictError: snapshot 7221880599055059205 added position-deletes s3://tw-cell/wh/...".
- Engine note under the matrix and the Decision column on Injected bugs cite repository paths and internal keys: "(docs/adr/0043)", "(docs/adr/0035)", "tests/engine/test_proof.py", "not_exercised", "(expire:removed-snapshot)".
- Cost benchmark machine line: "... ext4 on /dev/sdd (mounted at /), 908 GiB free, Linux 6.6.87.2-microsoft-standard-WSL2".
- Change: lead with a one-line plain summary per step (operation, outcome, error class in words) and put the raw text behind a "raw output" disclosure in a mono block. Strip stdout/stderr framing and escape sequences. Replace paths with a named reference or a link. Trim the machine line to CPU, cores, memory, filesystem.

**M2. The finding playback header is hard to read.**
- Files: `matrix-playback-finding-*` (all six).
- The Result pill and the Reason below it are hard to read together (how is [withheld, report pending]).
- The Reason is one bold semicolon-joined run-on that repeats the per-fault table directly below it. The quotation is [withheld, report pending].
- The not-exercised Reason has the same shape and shows the raw key "dangling:committed".
- Change: one short sentence for the reason. Leave the per-fault breakdown to the table. Translate fault keys to words.

**M3. A pass-styled pill appears inside a "Not exercised" cell detail.**
- Files: `matrix-playback-not-exercised-*` (all six).
- Under a "Not exercised" result sits the same green check pill, "No invariant was violated in this run", that the pass playback uses. The criteria say not exercised may not look like a pass; in the matrix cell it does not, but in the detail this pill does.
- Change: neutral styling (no green, no check) and wording such as "No invariant was checked against the behaviour this scenario targets; none fired".

**M4. The real "Injected bugs" table crushes its main column at desktop widths.**
- Files: `teeth-ready-1366x768-*`, `teeth-ready-1440x900-*`.
- With 28 real rows and long decision texts, "Injected mistake" is about 100 px wide. Descriptions wrap to 6 to 10 lines and the mono slug breaks across 3 to 5 lines (for example "expiry-deletes-shared-files").
- "Fired in detecting searches" and "Expected to fire" wrap to 4 to 6 lines each.
- The Decision column takes about 280 px but holds only "none needed" in 21 of 28 rows.
- The page is 6,321 px tall at 1366. The sample table (`teeth-your-report-*`) does not show this because its texts are short.
- Change: give "Injected mistake" a minimum of about 220 px. Move the decision text to a full-width second line under the rows that have one. Shorten invariant lists to ids with names in a legend. Do not break slugs mid-word.

**M5. The engine note under the matrix is a broken run-on.**
- Files: `matrix-ready-*` and all real-data `matrix-playback-*`.
- The pyiceberg 0.12.0 note is one long sentence with "(docs/adr/0043)" and "7 snapshot(s)", and it ends in a broken clause: "every other snapshot is (first seen in fragment-and-heal)".
- Change: fix the sentence, split it into two or three, drop the path.

**M6. The detection bar under each "Detected" pill has no legend.**
- Files: `teeth-ready-*`, `teeth-your-report-*`.
- The 20-segment strip uses green, grey and (in row B14) amber segments. Nothing on the page says a segment is one search or what amber means.
- Change: add a one-line legend above the table (one segment per search; green detected, grey not detected, amber other violation).

**M7. Mobile time-lapse controls move while stepping.**
- Files: `timelapse-ready-fragmented-390x844-*` against `timelapse-ready-healing-390x844-*` and `timelapse-ready-healed-390x844-*`.
- The narration grows from one line to three, so Play, step buttons and slider shift down by about 48 px (about y 720 against y 770).
- Change: reserve a fixed narration height (three lines) at 390.

**M8. On mobile the matrix legend comes after all the cards.**
- Files: `matrix-ready-390x844-*`, `matrix-your-report-390x844-*`.
- The explanation of the status icons sits about 2,300 px below the first icon. This matters more now that "Observed" and "Not exercised" exist.
- Change: put a compact legend above the first card.

**M9. The step counter disagrees with the step total.**
- Files: all `matrix-playback-*` with a recording.
- "48 steps" sits beside "Step 0 of 47"; "23 steps" beside "Step 0 of 22". The counter is zero-based against a one-based total.
- Change: one convention for both ("Step 1 of 48", or label step 0 as the starting state).

## Low

- **L1. Mobile strip drops units.** `*-390x844-*`: "22", "7", "4", "21 of 27" have no unit; only "2.02 x floor" keeps one. The label carries the noun, so this is borderline against "units on every number".
- **L2. Mobile band labels drop the partition key.** `timelapse-*-390x844-*`: "2025-12-01" instead of "ts_day=2025-12-01". State the key once above the bands.
- **L3. Legend wording at 390.** `timelapse-*-390x844-*`: "point at it in the picture" is still shown on a touch viewport.
- **L4. Tool grammar in narration.** `timelapse-ready-*`, `cost-ready-*`: "2 of 2 group(s) committed", "deleted 1 orphan file(s), 37 bytes", "1 requests".
- **L5. Dark theme greys.** The four muted legend swatches are hard to tell apart (`timelapse-*-dark`), and the loading skeleton bars are nearly invisible (`*-loading-*-dark`, including `teeth-loading-*-dark`).
- **L6. Sample scenario under the real strip.** `timelapse-empty-no-maintenance-*`: a "(sample data)" scenario is shown under the real published evidence strip without the your-report treatment. The title does say sample data.
- **L7. Sparkline has no y ticks.** `timelapse-ready-*`: "Data files per frame" has only a baseline and the peak in the title.
- **L8. Matrix desktop alignment.** `matrix-ready-1366x768-*`, `-1440x900-*`: the "tidewater 0.1.0" header starts left of its cells' inset; the zamboni column is very wide with the chevron far from the status; legend items run into each other in a wrapped inline flow.
- **L9. Lone asterisk in a header.** `matrix-your-report-1366x768-*`: "tidewater 0.0.0-sample *" wraps and leaves "*" alone on a second line.
- **L10. Matrix does not fit at 1366x768.** `matrix-ready-1366x768-*`: the table ends at about y 840, so the last rows and the notes are below the fold (round 3 L1, not fixed).
- **L11. Payback label is struck through.** `cost-ready-*`, `cost-your-report-*`: "paid back after 15 min, at $0.00012" sits on the line and grid, so a glyph is crossed. Offset it or give it a background.
- **L12. Misleading median caption.** `cost-ready-*`: "Median absolute prediction error ... Class A 0%" sits beside rows with -50% and -20%. Say "median of five rows".
- **L13. Number formatting on Cost.** `cost-ready-*`: "0.5 s (0.41 to 0.56)" and "0.21 s (0.18 to 0.3)" mix decimals; "2373" appears beside "2,382".
- **L14. Benchmark table wrapping.** `cost-ready-1366x768-*`: target pills wrap to two lines inside a capsule ("missed (at most 1.3 x the floor)"); the Operation cell wraps to 6 lines.
- **L15. Cost layout gaps.** `cost-ready-*`: the intro paragraph is capped at about 690 px while other text runs full width, and there is an empty gap between the payback headline and the data files row.
- **L16. Strip hides a missed target.** All views: the strip shows "2.02 x floor" with no hint that the benchmark missed its 1.3 x target.
- **L17. Long mobile pages.** `cost-ready-390x844-*` is 7,923 px and `teeth-ready-390x844-*` is 10,138 px with 28 cards. Consider collapsing passing rows by default or adding in-page jump links.
- **L18. "All values" control on mobile bug cards.** `teeth-*-390x844-*`: each card hides medians and invariants behind a control drawn as a checkbox. A disclosure (chevron, "Show all values") would read correctly.
- **L19. Mobile playback.** `matrix-playback-*-390x844-*`: 48-step lanes show about 12 steps and scroll sideways inside the panel (stated in text, acceptable); the panel opens about 2,900 px below the tapped card.
- **L20. Long texts in the finding playback.** `matrix-playback-finding-*`: they wrap in mono at 390. The rest of this item is [withheld, report pending].
- **L21. Control searches labels.** `teeth-ready-*`: operation names are raw ids ("compact", "dangling", "expire", "orphans"). In the sample (`teeth-your-report-*`), orphans shows "0 of 81" under a sentence that says the searches were not idle.
- **L22. Inconsistent code styling.** `teeth-empty-no-evidence-*`: "Run make report to write evidence/soak.json" is plain text in the soak line, while the panel above uses mono for the same command.

## What works well

- **Hero.** It fits at 1366x768 in every time-lapse state (legend ends about y 590; your-report about y 750). One partition is highlighted, the other is quiet. The scale bracket and "full width" label are present. The legend covers colors, hatching and the changed-partition bar. Side-panel numbers have units.
- **Mobile time-lapse.** The first band is on the first screen, partition names are stable across frames, the legend sits under the controls, and buttons are about 44 px.
- **Matrix statuses.** Finding is the only red boxed cell and names the invariant. "Not exercised" (neutral half circle) and "Observed" (amber outlined) are clearly distinct from the green check Pass. Legend counts add up and say "Not a pass". Every cell has a chevron. Mobile pills wrap inside their boxes.
- **Playback.** Three labelled lanes, a numbered axis and a marker legend. The selected column is highlighted, the violating step has a red marker, a red callout names the invariant and step, and the step list has a "violation" pill. The per-fault table has units and a caption. There is an explicit "No playback was recorded for this cell" state.
- **Cost.** Predicted against measured bars have units and a legend. Price source and check date are stated. The what-if has labelled sliders. The payback chart has titled axes, round ticks and a marked crossing. Mobile order is sliders, result, chart, explanation.
- **Injected bugs.** "Detected" and "Other violations" are separate columns and the caption states that other violations are never added to detections. Undetected-by-decision rows use a neutral pill plus the decision text, and are sorted first. A real miss in the sample (B17) gets a red warning pill and "no decision recorded". The summary line reconciles with the strip (21 of 27 from 28 rows less one not applicable). The Control searches table has units and "N of M". Soak run numbers all have units.
- **States.** Loading is a titled panel with skeleton lines. Empty gives a reason and a next step. No-evidence is its own state. Error gives the reason, the file, and "loading it again will not help". The strip shows "unavailable" with a cause. The rejected report card names the schema version. Your-report has an amber banner, the file name, a "YOUR REPORT" strip and a Back button.
- **Copy and themes.** Copy is plain, with no marketing words or emojis. The two themes are consistent, and I saw no contrast failure by eye.

## Screenshots I could not open

None. All 186 opened.

## Round 3 high and medium findings

| Round 3 finding | Status from images | Evidence |
|---|---|---|
| H1 mobile matrix finding cells collide with box, chevron wraps | Resolved | `matrix-ready-390x844-*`, `matrix-your-report-390x844-*`: the pill wraps inside the box and the chevron stays on the first line |
| M1 time-lapse bands have no scale | Resolved | `timelapse-ready-*`: target bracket and "full width" label (bracket only at 390) |
| M2 at 390 no data on the first screen | Partly resolved | Time-lapse, matrix and cost show data on the first screen. On Injected bugs the first card starts about y 730 in `teeth-ready-390x844-*` and about y 825 in `teeth-your-report-390x844-*`, so only its heading is visible |
| M3 mobile partition names cut and changing between frames | Resolved | `timelapse-ready-{fragmented,healing,healed}-390x844-*`: names are identical and uncut; the key is dropped (L2) |
| M4 mobile cost what-if explanation before result | Resolved | `cost-ready-390x844-*`: sliders, result, chart, then explanation |

Regressions and new with real data:
- H1: horizontal page overflow in the mobile finding playback.
- M1: raw tool output and paths.
- M4: the bug table's main column is crushed by real row count and text length.
- Round 3 L1 (matrix past the fold at 1366x768) is still not fixed (L10).

## Resolution

The commit of 2026-12-06 for every row unless stated. Decisions are in
docs/adr/0067-report-text-is-shown-as-prose-with-the-raw-form-behind-it.md. Positions were measured
in the browser tests or read from fresh captures of the published evidence at 1366x768 and 390x844.

| Finding | Status | What changed |
| --- | --- | --- |
| H1 | Fixed | Report text wraps anywhere in the narration, the step list, the reason, the violation, the notes and file paths. A browser test puts a 100-character token into each and asserts a document width of 390 px. |
| M1 | Fixed | A step reads as who did what and how it ended (the example is [withheld, report pending]); tool output sits behind "Raw output of this step" in a wrapping mono block with real line breaks. "(docs/adr/0043)" reads "(ADR 0043)", a test file reads as its unit test, status ids read as words, fact keys in brackets are dropped. The machine line is CPU, cores, memory and "Linux (WSL2)". |
| M2 | Fixed on the page | The Reason shows its first clause; the other clauses fold behind "The rest of the recorded reason". The per-fault table carries the breakdown. What did not occur is shown in words. |
| M3 | Fixed | A not exercised cell reads "No invariant was violated, and the behaviour this scenario tests did not occur." in plain muted text; an observed cell likewise without the green pill. Only a pass keeps the pill. |
| M4 | Fixed | The mistake column is at least 240 px, slugs break at hyphens only, a decision is a full-width line under its row and the Decision column is gone, invariant lists are ids with a key under the table. The page at 1366 px went from 6321 px to 3501 px. |
| M5 | Fixed on the page | The note is shown one sentence per line with the path as "ADR 0043". The broken last clause is harness text, fixed on main. |
| M6 | Fixed | A line above the table: one segment per search, with swatches for detected, other violation and nothing found. |
| M7 | Fixed | At 390 px the narration reserves three lines. |
| M8 | Fixed | A one-line key of the statuses present with their counts sits above the first card; the full legend stays under the cards. The browser test that the first card starts on the first screen passes. |
| M9 | Fixed on 2026-12-06 | Steps are numbered by place: "48 steps" beside "Step 1 of 48". |
| L1 | Not fixed | With units the phone strip grows by 74 px to 213 px and the first data of the cost view starts at y 841 of 844. The label carries the noun. |
| L2 | Not fixed | Not in this pass. |
| L3 | No change | The sentence already depends on hover support; the capture device reports hover. |
| L4 | Fixed | "3 files", "1 file", "1 request" wherever the page shows report text or builds a count. |
| L5 | Not fixed | Not in this pass. |
| L6 | Not fixed | The published scenarios all have maintenance, so this state is shown with the sample, whose title says so. |
| L7, L8, L14, L15, L19, L20 | Not fixed | Not in this pass. |
| L9 | Fixed | A no-break space keeps the asterisk with the version. |
| L10 | Not fixed | The matrix with seven scenarios and their descriptions is taller than 768 px. |
| L11 | Changed | The halo behind the payback label is wider; not checked against every slider position. |
| L12 | Fixed | "Median absolute prediction error over the 5 operations below, as published in the report". |
| L13 | Fixed | The three numbers of a benchmark cell share one precision ("0.50 s (0.41 to 0.56)"); counts in benchmark labels are grouped ("2,373"). |
| L16 | Not fixed | summary.json carries the value without the target result; needs a field in the schema. |
| L17 | Partly | The desktop table is 45 percent shorter. The phone pages are as long as before. |
| L18 | Fixed | The control is a chevron with "Show all values". |
| L21 | Fixed | "Compaction", "Dangling-delete removal", "Snapshot expiry", "Orphan cleanup". |
| L22 | Fixed | The command and the file are set in mono in the soak and benchmark lines. |
