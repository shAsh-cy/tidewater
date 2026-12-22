# Independent UI review, round 6

## Verdict

All 192 screenshots opened and were viewed. The UI is close: the hero fits at 1366x768, every state is designed in both themes and at all three viewports, the new statuses "observed" and "not exercised" do not look like a pass, and no page scrolls sideways at 390x844. I found no high finding and no regression. I did find six medium findings: five are places where real data makes the text and the picture, or two numbers in one sentence, disagree, and the sixth is row order on the Injected bugs table. Of the seven round 5 high and medium findings, five are resolved and two are partly resolved. Because medium findings remain, this round does not pass.

Method limits:
- Contrast was judged by eye, not measured.
- Very tall mobile captures were downscaled by the viewer: `cost-ready-390x844-*` (8002 px), `teeth-ready-390x844-*` (9118 px) and the mobile playbacks (5400 to 6600 px). I judged their structure and clipping on the image and read small text from the desktop twins.

## High

None.

## Medium

**M1. Healing frame narration disagrees with the picture.**
- Files: `timelapse-ready-healing-*` (all viewports and themes).
- Problem: frame 17 of 19 says "tidewater compact (cleanup phase) added 1 data file and removed 15 data files (snapshot 18)". The bands and "Table so far" go from 30 data files to 2, and both partitions carry the changed bar. The frame spans two commits (the previous frame is snapshot 16) but narrates one.
- Change: narrate the whole frame ("added 2 data files and removed 30 data files across 2 commits, snapshots 17 and 18"), or show one frame per snapshot.

**M2. Payback headline states two figures that do not agree.**
- Files: `cost-ready-1366x768-*`, `cost-ready-1440x900-*`, `cost-ready-390x844-*`.
- Problem: the headline reads "2 full reads, which is 15 min at 100 reads per day". At 100 reads per day one read is 14.4 min, so 15 min is about one read. The chart label "paid back after 15 min, at $0.00012" beside "Saved per full read $0.00012" also implies about one read. The count appears rounded up while the time is continuous.
- Change: derive both from the same basis, for example "after 1.04 full reads (the 2nd read completes it), 15 min at 100 reads per day". The sample bundle ("2 full reads, 27 min 21 s") is consistent.

**M3. "Observed" legend promises a playback that the only observed capture lacks.**
- Files: `matrix-your-report-*` (legend), `matrix-playback-observed-*`.
- Problem: the legend says the playback is kept for an observed cell. The observed detail shows "No playback was recorded for this cell". No screenshot shows an observed cell with lanes, so the violating step and affected rows for this new status cannot be judged.
- Change: give the sample observed cell a recorded playback and capture it, or word the legend "the playback is kept when one was recorded".

**M4. Fault injection is attributed to the engine under test.**
- Files: `matrix-playback-finding-*`.
- Problem: a step reads as if the engine under test had armed the fault, and sits in the STORAGE lane. The harness armed the fault, not the engine. This is the finding cell, the one place a reader checks who did what.
- Change: "The harness armed a fault: ...".
- Related: one step shows only the violation marker, and its outcome is only in its text (which step and outcome is [withheld, report pending]). Show both, or add to the marker legend that the violation marker replaces the outcome marker.

**M5. Injected bugs table order on desktop contradicts its caption and the mobile order.**
- Files: `teeth-ready-1366x768-*`, `teeth-ready-1440x900-*`, `teeth-your-report-1366x768-*`, `teeth-your-report-1440x900-*`.
- Problem: the caption says "28 rows, misses first" and the summary says "0 detected in fewer searches than required". The first seven desktop rows are the six "0 of 20 searches, by decision" rows and the not-applicable row, each with an open decision paragraph. The first screen of the view is all zeros with no detected row visible. Mobile uses a different order: misses, detected, by decision, not applicable.
- Change: use the mobile order on desktop too, or keep the desktop order and change the caption to say so. Consider collapsing decision text on desktop as on mobile.

**M6. Missed benchmark target refers to a floor the row does not have.**
- Files: `cost-ready-*` and `cost-empty-*`, benchmark table, row "Rewrite peak RSS minus baseline peak RSS, in units of the target file size (32 MiB)".
- Problem: Median is "4.86 x target file size (4.51 to 5.04)", Floor and Ratio are "n/a", and Target is "missed (at most 3 x the floor)". The reader cannot tell what was missed.
- Change: "missed (at most 3 x target file size; measured 4.86 x)".

## Low

Time-lapse:
- L1. `timelapse-*-dark.png`: the muted legend swatches are nearly identical, and the two largest size classes are both near white when highlighted.
- L2. `*-loading-*-dark.png` (all views): skeleton bars are barely visible against the panel.
- L3. `timelapse-*`: the sparkline "Data files per frame" has no y ticks, only the peak in its title.
- L4. `timelapse-*-390x844-*`: band labels drop "ts_day=", and the legend says "point at it in the picture" on a touch device.
- L5. `timelapse-empty-no-maintenance-390x844-*`, `timelapse-your-report-390x844-*`: play controls fall below 844 px.
- L6. `timelapse-empty-no-maintenance-*`: the scenario is titled "Appends only (sample data)" under the real evidence strip.
- L7. `timelapse-ready-*`: the last frame narration has no snapshot number while the others do.

Matrix and playbacks:
- L8. `matrix-ready-1366x768-*`: the table and engine notes run past the fold (1149 px). The zamboni column is very wide, with the chevron far from the status.
- L9. `matrix-ready-*` engine notes: "this row does not judge PyIceberg's maintenance" though pyiceberg is a column; the fragment "First seen in fragment-and-heal"; the jargon "never headed a ref"; version labels differ in form ("iceberg-go v0.8.0", "tidewater 0.1.0").
- L10. `matrix-your-report-1366x768-*`: the header "tidewater 0.0.0-sample *" wraps to two lines.
- L11. `matrix-ready-390x844-*`: the key counts above the cards have no unit word ("Finding 1, Not exercised 3, Pass 24"); add "cells".
- L12. `matrix-playback-*`: the detail opens below the table and the engine notes (about y 1070 on desktop, about y 3000 on mobile). Scroll to it or place it directly under the table.
- L13. `matrix-playback-not-exercised-*`: terse step strings remain ("zamboni dangling, nothing to do", "zamboni compact, unsupported"). The reason and the line under it say the same thing twice.
- L14. `matrix-playback-pass-*`: steps 4 to 6 and 14 to 16 are three identical rows, "tidewater compaction paused at its first write (write phase)". "(snapshot 10)" at step 1 and a snapshot number in the finding playback are unexplained.
- L15. `matrix-error-*`: the reason shows the raw parser message "Expected property name or '}' in JSON at position 2 (line 1 column 3)". Acceptable, but lead with the plain sentence.

Evidence strip:
- L16. `matrix-empty-390x844-*`, `matrix-error-390x844-*`, `teeth-empty-390x844-*`, `teeth-error-390x844-*`: "unavailable" and its reason wrap raggedly over two lines, split left and right.
- L17. All mobile strips: "Injected bugs caught 21 of 27 injected bugs" is tight and repeats words.
- L18. All strips: "2.02 x floor" gives no sign that the 1.3 x target was missed.

Cost:
- L19. `cost-ready-1366x768-*`: Operation cells wrap to five or six lines, "iceberg-go" wraps in the Engine column, and target pills wrap to two lines.
- L20. `cost-ready-*`: the price source is a raw monospace URL, not a link. "121 ms to 121 ms" is a range with equal ends.

Injected bugs:
- L21. `teeth-ready-*` row B14: Other violations reads "1 of 20 searches, I7" while Expected to fire is also I7. Say why an expected invariant counts as "other" (for example, "fired outside a maintenance step").
- L22. `teeth-*`: "Detections required: at least 1" and "Runs that had work: 121 of 177" lack unit words ("searches", "runs").
- L23. `teeth-your-report-*`: Control searches shows "Orphan cleanup 0 of 81" unmarked, directly under the sentence that maintenance had work to do.
- L24. `teeth-*-light.png`: strip segments are about 4 px, and the single brown "other violation" segment is hard to tell from green.
- L25. `teeth-ready-390x844-*`: the page is 9118 px long even with values collapsed. Consider collapsing the detected cards to one line each.

## What works well

- The hero fits at 1366x768 in every ready state. One partition is highlighted and the others are quiet. The target bracket and the legend for size colors, hatching and the changed bar are clear.
- Matrix statuses are distinct by shape, color and text. Finding is a red filled pill, Observed an amber outline, Not exercised a neutral half circle and Pass a green check. Counts and "Not a pass" are stated in the legend.
- The finding playback has the lanes labelled, a step axis, the selected column highlighted, a red marker and callout at the violating step and a "violation" pill in the step list.
- The per-fault table has a caption that explains how to read it.
- Every state exists for every view in both themes and three viewports. Errors give the reason, the file, and whether retrying helps. Empty states say what to run.
- "Your report" is unmistakable: an amber banner with the file name, "is not sent anywhere", a "Back to published evidence" button and a "YOUR REPORT" strip.
- At 390 px nothing is clipped and no page scrolls sideways. The lanes scroll inside their own box with a note saying so, the provider pills stack, and the strip keeps its units.
- The Injected bugs table keeps Detected and Other violations in separate columns, has a legend for its strip, and gives a decision text for each row undetected by decision. The Control searches section is clear.
- The payback chart has axis labels, units, a legend and a whole crossing label.
- Copy is plain and factual, with no marketing words and no emojis.

## Screenshots I could not open

None.

## Round 5 high and medium findings

| Round 5 finding | Status | What the images show |
|---|---|---|
| H1 provider pills cut off on mobile cost | Resolved | Pills stack one per line inside the viewport (`cost-ready-390x844-*`, `cost-your-report-390x844-*`); judged on downscaled images. |
| M1 damaged payback label ("15 mir") | Resolved | "paid back after 15 min, at $0.00012" is whole, on a filled box. |
| M2 tool-style text in playbacks | Partly resolved | Sentences, plain fault names and an ADR footer note are in place. Left over: the actor of the fault step (M4), terse strings (L13), and the ADR numbers are still not links. |
| M3 not-exercised reason awkward and repeated | Resolved | One sentence; a mild echo remains in the line under it (L13). |
| M4 mobile strip bare numbers | Resolved | Units appear on every mobile strip. |
| M5 mobile Injected bugs long, opens on undetected rows | Partly resolved | Mobile order is now misses, detected, by decision, not applicable, with the decision behind a disclosure. The page is still 9118 px (L25), and desktop still opens on by-decision rows (M5 above). |
| M6 finding detail hard to read | Resolved | The table says how to read it, and the seeds count is gone from the detail. |

Regressions: none seen.

## Resolution

The commit of 2026-12-06 for every row; the reasons for M1, M2 and L14 are in
docs/adr/0068-a-frame-is-narrated-from-its-picture-and-payback-is-one-quantity.md. Checked in unit
and browser tests and in fresh captures of the affected states at 1366x768 and 390x844, light and
dark, with the published evidence and the sample bundle.

| Finding | Status | What changed |
| --- | --- | --- |
| M1 | Fixed | A frame is narrated from its picture. Frame 17 reads "tidewater compact (cleanup phase) added 2 data files and removed 30 data files across 2 commits (snapshots 17 and 18)". A unit test on the published scenario checks, for every frame, that added minus removed in the sentence equals the change in the number of files drawn. The cause is in the document: the frame of a compaction run with two commits carries the counts of its last commit only. |
| M2 | Fixed | "after 1.04 full reads (the 2nd read completes it), which is 15 min at 100 reads per day". The time is the exact read count times the interval between reads; a unit test checks this for every setting of the panel on the published coefficients and on the sample. The comparison under the sliders shows the same exact count ("1.04 full reads"). |
| M3 | Fixed, both ways | The legend says "the playback is kept when one was recorded". The sample observed cell (engine-c on race-the-merge) now has a recorded playback, so `matrix-playback-observed` shows lanes, the violating step 7 of 8, the affected rows and files. The not-recorded state stays as `matrix-playback-not-recorded` (engine-c on crash-mid-rewrite). |
| M4 | Fixed | "The harness armed a fault for (engine): ...". Every step kind in the published playbacks was checked for its actor: the fault steps were the only ones where `by` names the target and not the actor. The marker legend says "invariant violated (shown in place of the outcome of that step)". |
| M5 | Fixed | One order at every width: misses, detected, undetected by decision, not applicable. The caption says "28 rows. Order: misses, detected, undetected by decision, not applicable." The decision is behind a "Decision" disclosure on desktop too. The first desktop screen now shows detected rows. |
| M6 | Fixed | "missed (at most 3 x target file size; measured 4.86 x)". The unit is read from the row; a row with a floor still reads "at most 1.3 x the floor". |
| L7 | Fixed | A frame whose step commits nothing says "(no new snapshot)". |
| L11 | Fixed | "Finding 1 cell, Not exercised 3 cells, Pass 24 cells". |
| L14 | Fixed in part | Consecutive steps in one lane that read the same and commit no snapshot are one row: "Steps 4-6 ... (3 identical steps)". The snapshot number beside a step is still unexplained. |
| L17 | Fixed | The strip unit is "bugs": "Injected bugs caught 21 of 27 bugs". |
| L21 | Fixed | Under "1 of 20 searches" the cell reads "I7, expected, but fired outside a maintenance step". |
| L22 | Fixed | "at least 1 search"; "121 of 177 runs". |
| L1, L2, L24 | Not fixed | Colour and contrast changes; they need measured contrast against every token pair and were not in the cheap set. |
| L3, L4, L5, L6 | Not fixed | Time-lapse layout and copy outside the listed set. L6 is the labelled sample, because every published scenario has maintenance. |
| L8, L10, L19 | Not fixed | Column widths and wrapping of the matrix and cost tables at 1366 px. |
| L9, L13, L15 | Not fixed | Text of the report (engine notes, step reasons) and of the JSON parser; the page shows it as written. |
| L12 | Not fixed | Moving the detail above the engine notes changes the reading order of the view; not in the cheap set. |
| L16 | Not fixed | Phone strip wrapping for the unavailable state. |
| L18 | Not fixed | summary.json carries the value without the target result; needs a field in the schema. |
| L20 | Not fixed | The price source link and the range with equal ends. |
| L23, L25 | Not fixed | Marking a control row with no work, and one-line detected cards on a phone. |
