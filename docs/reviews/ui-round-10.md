# UI review, round 10

## Verdict

I opened all 198 screenshots and judged them against the criteria and the round 9 review. I found no high and no medium finding. The one round 9 medium (the Control searches conclusion stated regardless of the data) is visibly fixed: the sentence and the table now follow the rows in both the published data and the sample report. The new matrix statuses "Observed" and "Not exercised" do not look like a pass in either theme, the per-fault table, engine notes, separate "Detected" and "Other violations" columns and the decision text are all present and readable, and every state (loading, ready, empty, error with reason, "your report" with a visible label) is designed in every view. What remains is a list of low findings, most carried over from round 9 and declared not fixed by the builder, plus four new ones. Two limits on this judgement: contrast was judged by eye, not measured, and the tall 390 px captures (4,000 to 9,700 px) are downscaled by the viewer, so I could check their structure, wrapping and absence of horizontal scroll but could not read their small text. Within those limits, the UI passes.

## High

None.

## Medium

None.

## Low

New this round:

- **L1. Mobile matrix intro makes a claim the desktop no longer makes.** Files: all `matrix-*-390x844-*`. The mobile intro reads "One cell per engine and scenario; the harness checks the invariants after every step of a run." Desktop uses the conditional wording ("Where the scenario ran, the harness checked ...; a cell that did not run says why."). The mobile sentence also shows in the empty, error and your-report states, where cells did not run. Change: use the desktop sentence, or a shortened form of it, at 390.
- **L2. Bar scale is unlabelled on mobile.** Files: `timelapse-empty-no-maintenance-390x844-*`, `timelapse-your-report-390x844-*`. The "full width: 257 MiB" style scale label shown on desktop is missing, so band widths have no unit reference. Change: keep the scale label at 390.
- **L3. Writer is named two ways in one step list.** Files: `matrix-playback-pass-*`. The same list uses "duckdb" and "writer w0". Change: use one name, or say once that w0 is the DuckDB writer.
- **L4. Raw JSON parser text as the error reason.** Files: `matrix-error-*`. The reason is "Expected property name or '}' in JSON at position 2 (line 1 column 3)". Change: lead with a plain sentence ("matrix.json is not valid JSON") and put the parser text behind it as detail. Same family as L10.

Carried over from round 9, still visible:

- **L5. Dark legend swatches.** `timelapse-*-dark`: the muted swatches are near-identical greys, and "1/2 to 1.5 times target" and "over 1.5" are hard to tell apart. Change: widen the lightness steps.
- **L6. Dark skeleton bars barely visible.** `timelapse-loading-*-dark`, `cost-loading-*-dark`, `teeth-loading-*-dark`, `matrix-loading-*-dark`. Change: raise the bar lightness.
- **L7. Hero has almost no margin to the fold in two states.** `timelapse-your-report-1366x768-*` (legend ends about y 763, panel about y 765) and `timelapse-empty-no-maintenance-1366x768-*` (about y 760). It fits, but by a few pixels. Change: reclaim 8 to 16 px, for example from the report banner.
- **L8. Hatching on muted bands competes with the highlighted band.** `timelapse-your-report-*` ("Merge pressure" sample). Change: lower the hatch contrast on muted bands.
- **L9. Mobile time-lapse layout.** `timelapse-*-390x844-*`: the narration box is about three lines tall for one line, "Frame N of M" hangs under a short slider, the "ts_day=" prefix is dropped from band labels, play controls sit below the first screen, and the legend says "point at it in the picture" on a touch device. Change: tighten the box, keep the prefix or state the column once, and reword the hint to "tap".
- **L10. Raw validator text as the error reason.** `timelapse-error-*` ("must have required property 'title'"), `cost-error-*` ("... at /coefficients: must have required property 'per_file_open_ms'"). Change: plain sentence first, validator text as detail.
- **L11. Rejected report shows only the rejection card.** `timelapse-your-report-rejected-*`: the text says published evidence is still shown, but nothing else is on the page. Change: show the published view under the card, or change the sentence.
- **L12. Engine pill and narration disagree.** `timelapse-empty-no-maintenance-*`: pill says "engine tidewater, model tier", narration says "DuckDB appended"; a sample scenario sits under the published evidence strip. Change: label who wrote and who maintained separately.
- **L13. Semi-raw narration.** `timelapse-*` ("tidewater compact (cleanup phase) added 2 data files ..."), `matrix-playback-not-exercised-*` ("zamboni dangling, nothing to do", "zamboni compact, unsupported"), `matrix-playback-finding-*` (internal ids unexplained). Change: write these as sentences and explain or drop the internal ids.
- **L14. "2.02 x floor" gives no sign the target was missed.** Evidence strip in every non-sample file. Change: add "target at most 1.3 x, missed" to the tile.
- **L15. Mobile strip.** All `*-390x844-*` with published data: "6 undetected by decision" is omitted and the source links are small targets. In `matrix-empty-390x844-*`, `matrix-error-390x844-*`, `teeth-empty-390x844-*`, `teeth-error-390x844-*` the "unavailable" row wraps raggedly (label on two lines, reason on two right-aligned lines). Change: give the unavailable row its own two-line layout and enlarge the link targets.
- **L16. Strip shows final numbers while the body is loading.** `matrix-loading-*`, `cost-loading-*`, `teeth-loading-*`. `timelapse-loading-*` correctly shows "loading / source not read yet". In `teeth-loading-*` the "6 undetected by decision" line is also dropped. Change: use the time-lapse loading treatment in every view.
- **L17. Matrix column and header fit.** `matrix-ready-1366x768-*`, `matrix-ready-1440x900-*`: the zamboni column is about twice the width of the others because of the Finding pill, and the engine notes fall below the fold. `matrix-your-report-1366x768-*`: "tidewater 0.0.0-sample *" wraps to two lines. `matrix-ready-390x844-*`: the Finding pill wraps to two lines. Version forms differ ("iceberg-go v0.8.0", "tidewater 0.1.0"). Change: cap the pill width, equalise columns, normalise versions.
- **L18. Engine notes wording.** `matrix-ready-*`: "this row does not judge" (it is a column), "never headed a ref", "First seen in fragment-and-heal". Change: plain wording.
- **L19. Playback detail opens far below the cell.** `matrix-playback-*-1366x768-*`, `-1440x900-*`: the detail starts at about y 1090, under the table and notes. Change: scroll to it on open, or place it directly under the table.
- **L20. Cost table wrapping at 1366.** `cost-ready-1366x768-*`, `cost-empty-1366x768-*`, `cost-error-1366x768-*`: "missed (at most 1.3 x the floor)" wraps inside its pill, "iceberg-go" breaks as "iceberg-" / "go", one description wraps to five lines. Nothing is clipped. Fine at 1440. Change: no-break on engine names, shorten the pill text.
- **L21. Raw or unexplained cost text.** `cost-ready-*`: the CPU string "AMD Ryzen 7 7840HS w/ Radeon 780M Graphics, 6 cores, 11.68 GB memory, Linux (WSL2)", a raw URL in monospace, mixed precision ("121 ms" beside "35.95 ms"), "model tier", "engine tier" and "counting S3 proxy" unexplained, "Rows per file at target 4,342,445 rows" ambiguous. Change: one precision rule, a one-line glossary, link text instead of the URL.
- **L22. Very long mobile pages with no jump links.** `cost-ready-390x844-*` (8,043 px), `teeth-ready-390x844-*` (9,694 px), `teeth-ready-decision-open-390x844-*` (9,738 px), `teeth-your-report-390x844-*` (6,571 px). Labels such as "Median (min to max)" and the "missed" pills wrap. Change: add section links at the top, or collapse detected rows by default.
- **L23. "Other violation" segment is hard to see in the light theme.** `teeth-ready-*-light`, `teeth-your-report-*-light` (row B14): the dark amber segment is small and close to the green. Clear in dark. Change: lighter amber or a pattern.
- **L24. Missed row is marked only by its pill.** `teeth-your-report-*` (row B17): red pill with alert icon and "Decision: none recorded.", but the row itself looks like the others. Change: a left border or tint on missed rows.
- **L25. Soak run tiles rely on the label for the unit.** `teeth-ready-*`, `teeth-your-report-*`, `teeth-empty-*`, `teeth-error-*`: "Steps 1,410", "Seeds 22", "Violations 0". Readable, but the only numbers on the page without a unit beside them. Change: "1,410 steps", "22 seeds", "0 violations".
- **L26. "at least 1 search" repeats on every detected row.** `teeth-ready-*`: 21 identical cells. Change: state it once in the caption and show the column only when a row differs.

## What works well

- **Hero:** fits above the fold at 1366x768 in every time-lapse state; bands, target, frame counter, sparkline and side panel all carry units.
- **Matrix statuses:** distinct by icon, text and colour in both themes; "Observed" and "Not exercised" both say "Not a pass" in the legend, and neither is green.
- **Playback:** the violating step is obvious (highlighted column, "!" marker, red callout naming the invariant and step, affected files or rows listed). Full paths and raw output sit behind disclosures. The observed case explains why it is not a finding. The lane legend explains every shape.
- **Per-fault table:** captioned, with counts of runs.
- **Injected bugs:** "Detected" and "Other violations" are separate columns with "n of 20 searches" in each. Rows undetected by decision show a "Why:" line and a "The rest of the decision" disclosure that opens in place. Caption reads "28 rows (27 ran, 1 not applicable)".
- **Control searches:** published data reads "Every maintenance operation had work to do in some of its runs, so the clean result is not an idle one." with four rows that support it. The sample report names the exceptions and marks them "0 of 81 runs, no work" and "not run" with an alert icon.
- **Cost:** price source and check date, chart axes with units, labelled payback point, and a table that fits at 1366.
- **States:** empty states name the file and the command to run; errors give a reason, the file and what to do; "your report" has a banner, a "YOUR REPORT" strip label and a way back, in every view.
- **Text:** no emojis, no marketing words, no stack traces and no absolute file paths anywhere.
- **Mobile:** no horizontal scroll, clipping or overlap seen at 390 in any view.

## Screenshots that could not be opened

None. All 198 opened.

## Round 9 high and medium findings

Round 9 had no high finding and one medium.

| Round 9 finding | Status | Evidence from the images |
| --- | --- | --- |
| M1. The Control searches conclusion is stated regardless of the data | Resolved | `teeth-your-report-*`: the text now reads "Compaction and snapshot expiry had work to do in some of their runs. Orphan cleanup had no work in any of its 81 runs, so the result of these searches says nothing about it. Dangling-delete removal did not finish a run in these searches, so their result says nothing about it." The table has a "Dangling-delete removal" row with "none" and a "not run" marker, and "Orphan cleanup" shows "0 of 81 runs, no work" with an alert icon. `teeth-ready-*`: all four rows show work (121 of 177, 5 of 24, 36 of 83, 30 of 81 runs) and the sentence matches. |

No regression seen against round 9. Of the round 9 lows the builder said were fixed, all four are visibly fixed: the observed note (`matrix-playback-observed-*`), the sample strings (`cost-your-report-*`), the row-count caption, and the lone "<" at 1366 (`teeth-ready-1366x768-*` now wraps "of <" together).

## Resolution

Round 10 has no high and no medium finding. The low findings above are not fixed. They are
listed in `docs/STATUS.md` as open. The screenshots in `docs/screenshots/` are the set this
round judged. `make screenshots` produced them after the last evidence run.

