# UI review, theme round 1

File count: `docs/screenshots/` holds 239 PNG files. 26 of them are byte-identical to a twin, so there are 213 distinct images. I opened all 213 myself; the 26 identical files count as seen through their twins:

- all 6 `cost-ready-reduced-motion-*` equal `cost-ready-*`
- all 6 `matrix-ready-reduced-motion-*` equal `matrix-ready-*`
- all 6 `teeth-ready-reduced-motion-*` equal `teeth-ready-*`
- `timelapse-empty-no-evidence-reduced-motion-` 1366 light, 1440 light, 390 light, 390 dark equal their non-reduced twins
- `timelapse-ready-healing-reduced-motion-` 1366 light, 1366 dark, 390 light, 390 dark equal their twins

One expected file is absent: `timelapse-empty-no-maintenance-390x844-dark.png` (that state has 5 of 6 captures).

## Verdict

Does not pass. One high finding and three medium findings.

## High

**H-1. A sample scenario's number is shown as published evidence under the published file's name. Rubric item: H4.**
Files: `timelapse-empty-no-maintenance-1366x768-light.png`, `timelapse-empty-no-maintenance-1366x768-dark.png`, `timelapse-empty-no-maintenance-1440x900-light.png`, `timelapse-empty-no-maintenance-1440x900-dark.png`, `timelapse-empty-no-maintenance-390x844-light.png`.
The scenario on screen is "Appends only (sample data)". The strip is still headed "EVIDENCE" and its tile reads "Table health, last frame 0% of bytes well-sized, source: tidewater-fragment-and-heal.json", with no sample label. Every other published-evidence capture shows the same tile with the same source at 100%. A reader sees a sample value presented as a published result, attributed to the wrong file.
Caveat: if the capture harness serves the sample under the published file's name, this is a capture artefact and not a page fault. I judged the screenshot as it stands; the implementer should confirm which it is.

## Medium

**M-1. On 390 px the target bracket runs through the "full width: N MiB" label. Rubric item: A8.**
Files: `timelapse-empty-no-maintenance-390x844-light.png`, `timelapse-your-report-390x844-light.png`, `timelapse-your-report-390x844-dark.png`.
When the band scale is wider than one target file, the bracket line strikes through the word "full".

**M-2. On 390 px the missed row's coral left bar covers the first character of the row. Rubric item: A8.**
Files: `teeth-your-report-390x844-light.png`, `teeth-your-report-390x844-dark.png`.
In the B17 card the bug id reads as a bar followed by "17", and "Decision: none recorded." loses its first letter the same way. These captures are 390x6599 and I saw them at about 152 px wide, so this needs confirming at full size; the bar over the first glyph is visible in both themes at that scale. The desktop captures of the same row are clean.

**M-3. On 390 px the strip's numbers do not name their source files. Rubric item: H6.**
Files: every 390 px capture with a ready strip, for example `timelapse-ready-healed-390x844-light.png`, `matrix-ready-390x844-dark.png`, `cost-loading-390x844-light.png`, `teeth-error-390x844-light.png`, `timelapse-your-report-390x844-light.png`.
"Table health, last frame" has no source at all. The other five rows say only "soak", "matrix", "mutants", "benchmarks", not the file names. THEME.md records this as a deliberate trade-off, but the rubric item as written is not met on mobile.

## Low

**L-1. Two statuses carry the finding icon instead of their own. Rubric item: T3.**
- "Observed" uses an outlined alert triangle, the same shape as "Finding": `matrix-your-report-1366x768-light.png`, `matrix-playback-observed-1440x900-dark.png` and siblings.
- "not run" and "0 of 81 runs, no work" in the control searches table use an amber alert triangle, not the circle with dash: `teeth-your-report-1366x768-light.png`, `teeth-your-report-1440x900-dark.png`.
- In the engine comparison, "not run: Spark is not installed on this machine" has no badge or icon while "ran" has one: `cost-error-1366x768-light.png`, `cost-empty-1440x900-dark.png`.
Each still has a text label, so the item is met in substance.

**L-2. The empty state and the error state name the time-lapse file differently. Rubric item: H2.**
Files: `timelapse-empty-no-evidence-1366x768-light.png` (tells the reader to write `evidence/scenarios/fragment-and-heal.json`) against `timelapse-error-1366x768-light.png` and the strip (`tidewater-fragment-and-heal.json`).

**L-3. Loading text in the body while the strip already shows that file's number. Rubric item: H2.**
Files: `matrix-loading-1366x768-light.png` ("Loading the conformance matrix" with "7 scenarios, 4 engines, source: matrix.json" above), `teeth-loading-1366x768-light.png`, `teeth-loading-390x844-dark.png` ("Loading the injected-bug table" and "Loading the soak run" with "21 of 27 bugs" and "22 seeds" above), and siblings. In the same captures and in `cost-loading-*` the strip shows "21 of 27" without the "6 undetected by decision" line that the ready captures carry. THEME.md lists the matrix case as a known open item.

**L-4. The payback sentence mixes whole reads with continuous time. Rubric item: H3.**
Files: `cost-ready-1366x768-light.png`, `cost-ready-1440x900-dark.png` ("after 1.04 full reads (the 2nd read completes it), which is 15 min at 100 reads per day"); `cost-your-report-1440x900-light.png`, `cost-your-report-1440x900-dark.png` ("after 1.90 full reads (the 2nd read completes it), which is 27 min 21 s").
At 100 reads per day the second read lands at about 29 minutes. The time given is the fractional figure, while the bracket says the second read completes it. The chart agrees with the fractional figure.

**L-5. The wave divider is missing above some secondary sections. Rubric item: C2.**
Files: `matrix-ready-1366x768-light.png` (none above "Notes on engines"); `teeth-ready-1366x768-light.png`, `teeth-your-report-1440x900-light.png` (none above "Control searches", though "Soak run" has one). `cost-ready-1366x768-light.png` has one above "Benchmarks", as THEME.md describes.

**L-6. The palest size class is not pale in the light theme. Rubric item: C5.**
File: `timelapse-ready-fragmented-1366x768-light.png`. The smallest class is a mid grey-green on white, and the highlighted and muted fills of that class sit close together. The order from light to dark still reads, and the legend explains it.

**L-7. The strip's health tile is crowded at desktop widths. Rubric item: C4.**
Files: `cost-empty-1366x768-light.png`, `teeth-error-1440x900-dark.png` and every desktop capture with the published strip. The source link wraps to two lines and starts under the gauge glass. Nothing is clipped.

## Advice (no rubric item)

- `matrix-empty-1440x900-dark.png` lacks the "6 undetected by decision" line that its three siblings show. It looks like a capture taken before a later file arrived; the capture set should be consistent.
- `timelapse-your-report-rejected-*`: the tab shows only the rejection card, and its text says the other tabs still show the published evidence. Consider keeping the published time-lapse visible too.
- Mobile narration box keeps an empty second line (`timelapse-ready-*-390x844-*`).
- The matrix note says "this row does not judge PyIceberg's maintenance", but engines are columns.
- Playback opens below "Notes on engines", far from the clicked cell (`matrix-playback-*`). The zamboni column is much wider than the others.
- Step lists name the writer two ways ("duckdb" and "writer w0"), and some narration is close to raw ("zamboni dangling, nothing to do").
- The strip's "2.02 x floor" gives no sign that the target was missed; the benchmark table says "missed (at most 1.3 x the floor)".
- The your-report matrix intro still says "curated scenario".
- The 390 px pages for cost and injected bugs run to 4,500 to 9,800 px with no jump links.
- The published injected-bugs evidence has 0 misses, so the missed-row treatment is exercised only by the sample report.

## Rubric items not judgeable from screenshots

- A1: time to start of playback. The hero is above the fold in the captures; the timing is not judgeable from screenshots.
- A5: design foundation in code.
- A6: keyboard operation and focus order.
- T1: transient overlays (ripple, compaction ring) and whether they leave the encoding untouched while moving.
- T2: numeric contrast ratios (tested elsewhere). Nothing looked unreadable by eye.
- T4: animation properties, timing, compositor-only motion, pausing when hidden or off screen. Only the still reduced-motion captures can be judged: they show nothing that depends on motion, and 22 of 36 are identical to the normal captures.
- T5: runtime dependencies.
- T6: size and performance budgets.
- T7: provenance of artwork and font licences.
- H1: test coverage of generated sentences.
- Tooltips, hover states, the theme toggle transition.

## What works well

- Numbers agree across the page. Matrix: 1 finding + 3 not exercised + 24 pass = 28 = 7 x 4, and the sample report's cells also sum to 28. Injected bugs: 21 detected + 6 by decision = 27 ran, plus 1 not applicable = 28 rows; sample 15 + 1 miss + 1 by decision = 17. Soak rates recompute (1,410 steps in 10 min 7 s is 2.32 per second; 1,200,000 in 30 min is 667). Cost error percentages and medians recompute, and the strip's 2.02 x equals 1.07 s over 0.53 s.
- Missing values are shown as "n/a", "none", "unavailable" with a reason, or "none yet". None is drawn as zero.
- Every state is designed in both themes at all three sizes: loading with three wave lines, empty with the still-water picture, a reason and a next action, error with the reason, the file and what to do, and the strip tile switching to "unavailable" with the cause ("mutants.json holds no rows", "mutants.json could not be read").
- The your-report mode is unmistakable: banner, "YOUR REPORT" strip label, "your report, <file>" sources, "(sample data)" on price tabs and "Sample row." on each bug.
- The theme is coherent on every screen: mark and wordmark, strip wave edge, footer divider and backdrop, tide gauge, and shared badge shapes. Light and dark carry the same structure.
- Status badges on the main tables carry icon plus label, and the missed row adds a left bar on desktop.
- Copy is plain. I saw no water puns.
- Desktop captures show no clipping or overlap.

## Screenshots that could not be opened

None failed to open. One expected file does not exist: `timelapse-empty-no-maintenance-390x844-dark.png`.

Opened but not legible at full length, because very tall 390 px captures are shown scaled down and I could not crop. Only layout, color and gross overlap were judged for these:

- `teeth-ready-390x844-light.png`, `teeth-ready-390x844-dark.png`, `teeth-ready-decision-open-390x844-light.png`, `teeth-ready-decision-open-390x844-dark.png` (about 103 px wide)
- `cost-ready-390x844-light.png`, `cost-ready-390x844-dark.png` (about 124 px wide)
- `teeth-your-report-390x844-light.png`, `teeth-your-report-390x844-dark.png` (about 152 px wide; partly legible)
- `matrix-playback-*-390x844-*` (about 124 to 193 px wide)
- `cost-your-report-390x844-*`, `cost-empty-390x844-*`, `cost-error-390x844-*` (about 192 to 222 px wide; mostly legible)

A second pass on these with cropped views would be needed to rule out small-text faults on mobile, and to confirm M-2.

## Resolution

The text above is the review as it was written. The rubric (`docs/design/REVIEW_RUBRIC.md`) is
unchanged. Each fixed row is one commit, named by its subject line; `git log --grep` finds it.

H-1 was the capture, not the page. The capture of the state without maintenance served the sample
scenario `append-only` in place of the published file `scenarios/tidewater-fragment-and-heal.json`.
The page read that file, computed 0 percent from what it held and linked the file it had read,
which is what it does with any published scenario. No published scenario is without maintenance,
so the state can only be shown with sample data, and the capture now opens the sample as a report.

| Finding | Status | What changed |
| --- | --- | --- |
| H-1 (H4) | Fixed, in the capture | "Capture the state without maintenance as an opened report". The capture opens `append-only.json` through "Open a report file", so the page shows the report banner, the strip is headed "Your report" and shows no number, and no published file is named. The data-honesty test now holds the table-health tile in every state: published scenario, a file that holds another scenario than its name says, loading, missing, unreadable, an opened bundle, an opened single scenario, back to published evidence, and another scenario picked. In each it checks the value against the last frame of the document, the scenario named in the tooltip, the source text and the link. |
| M-1 (A8) | Fixed | "Keep the target bracket clear of the full-width text on a phone". At 520 px and narrower the "full width" text has a line of its own under the bracket. A browser test lays the three lines of the bracket against the box of the text with a scale of two target files. |
| M-2 (A8) | Fixed | "Put the bar of a missed row on the card where rows are stacked". Confirmed at full size: where rows are stacked as cards the padding is on the row, so a bar on the first cell started at the same pixel as the first letter. The bar is on the card there. A browser test measures the distance from the edge of the bar to the first letter at 390 and 1366 px; it fails without the change (0 px) and passes with it. |
| M-3 (H6) | Fixed | "Name the source file of every strip number on a phone". Every row of the strip gives the whole file name (`soak.json`, not "soak"), and table health has "source: tidewater-fragment-and-heal.json" on a line under it in the title row. The rows stand closer together to pay for the line; the first data of the cost view is at 843 of 844 px. A browser test reads the six sources as displayed and checks that none overlaps a label, a value or another source. |
| Missing capture `timelapse-empty-no-maintenance-390x844-dark.png` | Not reproduced; capture hardened | "Take a failed capture again instead of leaving a hole". The six captures of the state pass here in both arrangements, and nothing in the state depends on the theme or the size. The log of the run that left the hole was not kept, so the cause is not established; a single test that failed on a loaded machine fits what is known. A capture is now taken again up to twice before it counts as failed. |
| Reduced-motion captures identical to their twins | Expected | The matrix, cost and injected-bug views have no motion of their own, and the time-lapse states are captured paused with animation stopped. What differs under reduced motion is the drift of the strip's wave, the loading shimmer and autoplay, and a still capture shows the first two only when they are caught at another phase. |
| L-1 (T3) | Fixed | "Give observed, not run and no work their own icons". Observed has an eye. In the control searches, runs without work have an empty ring and an operation with no finished run has the circle with a dash. In the engine comparison "not run" has the neutral badge and "failed" the critical one. Tests: the six statuses of the matrix legend have six different icons; the two control marks differ from each other and from the finding triangle. |
| L-2 (H2) | Fixed | "Name the time-lapse file one way when it is missing". When neither name of a scenario file exists, the empty state names the file the harness writes, `evidence/scenarios/tidewater-fragment-and-heal.json`, as the error state and the strip do. |
| L-3 (H2) | Open | The strip shows a file's number while the body of the view still says "Loading". A change to when a view counts as loaded, not a line of copy. |
| L-4 (H3) | Fixed | "State the payback as one quantity, without a later read". The bracket "(the 2nd read completes it)" is gone. The read count and the time are the same quantity in two units, and both are where the lines of the chart cross. |
| L-5 (C2) | Fixed | "Put the wave divider above every secondary section". "Notes on engines" and "Control searches" have the divider that "Soak run" and "Benchmarks" had. |
| L-6 (C5) | Open | The palest size class in the light theme. A change to the size scale, which the contrast script and the rubric's order test hold; not a 15 minute change. |
| L-7 (C4) | Open | The health tile at desktop widths: the source link wraps under the glass. |
| Advice: "curated scenario" in the intro of the matrix | Fixed | "Drop the word curated from the matrix intro". The intro reads "One cell per engine and scenario." for published evidence and for a report. |
| Advice: "this row" for an engine, which is a column | Open | The sentence is data: `evidence/matrix.json` carries it, written by `src/tidewater/harness/engine_check.py`. The web app shows it as recorded and does not own the harness. |
| Advice: `matrix-empty-1440x900-dark.png` lacks "6 undetected by decision" | Open | The capture was taken before `mutants.json` arrived. The capture waits for the state it names, not for every file. |
| Advice: the other items | Open | Rejected report shows only its card; empty second line of the mobile narration box; playback far from the clicked cell and the width of the zamboni column; writer named two ways and near-raw narration; "2.02 x floor" without a sign of the missed target; no jump links on long mobile pages; the published evidence has no missed bug. |
