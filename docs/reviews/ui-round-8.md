# UI review, round 8

## Verdict

All 198 screenshots opened and were judged. The build is close: every state is designed in both themes and at all three viewports, the hero fits at 1366x768, the new matrix statuses cannot be mistaken for a pass, and all three round 7 medium findings show as resolved. One new medium finding remains. On the cost view at 1366x768, with the published data, the per-operation table and its caption are cut off at the right edge of the card, so the last column header and its values are not readable. The sample data does not trigger it, and it appears to come from the round 7 change that put "2.85 full reads" in that column. There are no high findings. Because of M1 the build does not pass.

Method limits: I could not crop. The tallest captures were downscaled by the viewer (mobile matrix playbacks at 5155 to 6040 px, mobile cost at 8043 px, mobile Injected bugs at 9674 and 9818 px), so on those I judged structure, wrapping and clipping but could not read small text. Contrast was judged by eye, not measured.

## High

None.

## Medium

**M1. Per-operation cost table and its caption are clipped at 1366x768 with real data (regression).**
Files: `cost-ready-1366x768-light.png`, `cost-ready-1366x768-dark.png`.
- What is wrong:
  - The last column header "Payback, as measured" is cut to "Payback, / measur".
  - Its values are cut to "2.85 full rea", "1.56 full rea" and a lone "n" where "n/a" should be.
  - The caption above the table is cut mid-sentence on all three lines ("a lower bound and not a", "An error of 10% or more is set i").
  - There is no scrollbar, fade or hint that the card scrolls sideways.
- Where it does not happen: `cost-ready-1440x900-*` fits, and so does `cost-your-report-1366x768-*` with the sample value "41 full reads".
- Why it is a regression: round 7 L24 asked for the payback figure in this column. The longer value, together with the long real operation names, now exceeds the card at 1366.
- What to change:
  - Move the caption out of the scrolling region so it wraps to the card width.
  - Make the table fit at 1366: allow numeric cells to wrap, shorten the header to "Payback", or drop the per-row "predicted" and "measured" words into a sub-header.
  - If the table must scroll, show a visible affordance and a "scroll for more columns" note, as the playback lanes already do.

## Low

Time-lapse
- **L1.** `timelapse-empty-no-maintenance-*`: "Maintenance requests so far" reads "none yet" in a scenario where no maintenance ever runs. Say "none, no maintenance runs in this scenario".
- **L2.** `timelapse-your-report-*-dark`, `timelapse-ready-*-dark`: in the legend the two largest highlighted size classes are both near white and the muted swatches are near-identical greys. Dense hatching on muted bands is loud for "quiet" data. Widen the steps between swatches and lower the hatch contrast on muted bands.
- **L3.** All `*-loading-*-dark` files: the skeleton bars are barely distinguishable from the card. Raise their contrast.
- **L4.** `timelapse-*-390x844-*`:
  - The narration box is three lines tall for one line of text.
  - "Frame N of M" hangs under a short slider.
  - The "ts_day=" prefix and the "full width" scale label are dropped.
  - Play controls fall below 844 px in the sample states.
  - The legend says "point at it in the picture" on a touch device; say "tap".
- **L5.** `timelapse-ready-*`: the sparkline has no y ticks; only the peak is labelled. Add a zero baseline label.
- **L6.** `timelapse-your-report-rejected-*`: the card says other tabs still show published evidence, but this view shows only the error. Keep the published hero under the card, or say so in the text.
- **L7.** `timelapse-error-*`, `timelapse-your-report-rejected-*`, `cost-error-*`: reasons carry validator phrasing ("must have required property 'title'", "Expected property name or '}' in JSON at position 2 (line 1 column 3)", "at /coefficients: must have required property 'per_file_open_ms'"). They are framed with the file name and advice, so this is acceptable, but a plain lead sentence before the raw reason would help.

Evidence strip
- **L8.** All views: "2.02 x floor" gives no sign that the 1.3 x target was missed, while the cost view marks it "missed". Add "target 1.3 x, missed" as a sub-line.
- **L9.** `*-390x844-*`: "6 undetected by decision" is dropped from the mobile strip, so "21 of 27 bugs" reads as six misses. Keep the sub-line.
- **L10.** `matrix-empty-390x844-*`, `matrix-error-390x844-*`, `teeth-empty-390x844-*`, `teeth-error-390x844-*`: the "unavailable" row wraps raggedly (the label breaks to two lines and the reason is right-aligned over two lines). Put the reason on its own full-width line.
- **L11.** `matrix-loading-*`, `cost-loading-*`, `teeth-loading-*`: the strip already shows final numbers while the body says loading. In `teeth-loading-*` it shows "21 of 27 bugs" without the "6 undetected by decision" line that the ready state has. Show the same strip content in both states, or a placeholder.
- **L12.** `*-390x844-*`: the strip source links ("soak", "matrix") are small touch targets, roughly 14 px tall. Pad them to at least 24 px.

Matrix
- **L13.** `matrix-ready-1366x768-*`, `matrix-ready-1440x900-*`: the zamboni column is about twice as wide as the others. At 1366 the table and notes run past the fold (page 1165 px). Equalise the column widths.
- **L14.** `matrix-your-report-1366x768-*`: the header "tidewater 0.0.0-sample *" wraps.
- **L15.** `matrix-ready-*` engine notes:
  - "this row does not judge PyIceberg's maintenance" although pyiceberg is a column, not a row.
  - "never headed a ref" is jargon.
  - "First seen in fragment-and-heal" is a sentence fragment.
  - Version forms differ ("iceberg-go v0.8.0" against "tidewater 0.1.0").
  - The notes wrap at a narrow fixed width.
- **L16.** `matrix-playback-finding-*`:
  - Internal ids sit under fault names without explanation.
  - A snapshot number beside a step is unexplained.
  - The detail opens about 1070 px down, below the table and notes, so a click on a cell shows nothing new above the fold. Scroll to it, or place it directly under the table.
- **L17.** `matrix-playback-not-exercised-*`: narration strings are raw ("zamboni dangling, nothing to do", "zamboni compact, unsupported"). Write sentences. The page is 3459 px on desktop and 6040 px on mobile.
- **L18.** `matrix-playback-not-recorded-*`: the link reads "Close playback" where there is no playback. Use "Close detail".

Cost
- **L19.** `cost-ready-1366x768-*`:
  - "missed (at most 1.3 x the floor)" wraps inside its pill.
  - "iceberg-go" breaks as "iceberg-" / "go".
  - "Compaction of every partition through the counting S3 proxy" wraps to five lines in a narrow column.
- **L20.** `cost-ready-*`:
  - Query time precision is mixed ("89.18 ms to 39.93 ms" against "111 ms to 35.95 ms").
  - The price source is a raw monospace URL.
  - "model tier", "engine tier" and "counting S3 proxy" are unexplained.
  - "Rows per file at target 4,342,445 rows" is ambiguous.
  - The raw CPU string "AMD Ryzen 7 7840HS w/ Radeon 780M Graphics" is shown as is.
- **L21.** `cost-your-report-*`: the price line reads "checked on sample."
- **L22.** `cost-ready-390x844-*`: the page is 8043 px tall, and labels such as "Request dollars (R2 prices)" wrap. Collapse the benchmarks and engines sections by default on mobile.

Injected bugs
- **L23.** `teeth-ready-390x844-*`, `teeth-ready-decision-open-390x844-*`: 28 cards make a page of 9674 to 9818 px with no way to jump or filter. Control searches and the soak run sit at the very bottom. Collapse detected rows by default, or add an in-page index.
- **L24.** `teeth-ready-*`, row B14: the single "other violation" segment in the per-search strip is one small brown square among green ones in the light theme and is easy to miss. The amber in the dark theme is clearer. Use a lighter or outlined amber in light.
- **L25.** `teeth-ready-decision-open-*`: the opened "Full decision" repeats the "Why:" sentence word for word before adding one more sentence. Show only the remainder, or replace the summary when open.
- **L26.** `teeth-ready-*`: "Fired in detecting searches" lists invariants in mixed order ("I7, I1, I5", "I3, I1, I2", "I2, I1"). Sort them, or say the order is by frequency.
- **L27.** `teeth-ready-*`, `teeth-your-report-*`:
  - "at least 1 / search" wraps in every row.
  - In the sample, "0 of 20 / searches" also wraps, at both 1366 and 1440.
  - Use nowrap on these cells and take the width from the Injected mistake column.
- **L28.** `teeth-your-report-*`: the B14 "Other violations" detail is a bare "I1" with no words. The miss row's "Decision: none recorded." is plain grey text and could state that this is a miss with no excuse on record.
- **L29.** `teeth-*` soak tiles: "Steps 1,410", "Seeds 22" and "Violations 0" rely on the label as the unit, while the neighbouring tiles carry units ("10 min 7 s", "2.32 steps per second"). Acceptable, but inconsistent.

## What works well

- The hero is fully visible at 1366x768 in all three published ready states: bands, narration, controls and legend sit above about 600 px.
- Matrix statuses are distinct by shape, colour and text in both themes. "Observed" (amber outline) and "Not exercised" (labelled "Not a pass") cannot be read as a pass. Legend counts sum to the 28 cells.
- Finding playback: the violating step has a highlighted column, a red marker, a callout that names the invariant and the step and a "violation" pill. The per-fault table has a caption and a legend entry for the armed-fault diamond.
- Observed playback has an "Affected rows" table with clear columns.
- Injected bugs table:
  - "Detected" and "Other violations" are separate columns, and other violations are never added to detections.
  - The summary line states misses, undetected by decision, not applicable and other violations separately.
  - The row order is stated in the caption.
  - The invariant key and the definitions sit under the table.
- Control searches is clear and makes its point: "121 of 177 runs" had work, so a clean result is not idle.
- Cost view: units appear on every figure, the "Two payback figures, two bases" box explains 2.85 against 1.04 full reads, and the payback chart has a title, axis labels, a legend and a labelled payback point.
- Every state is designed. Empty states say what to run. Error states give the reason, the file and whether a retry helps. "Your report" has an amber banner, a "YOUR REPORT" strip, a back button and "(sample data)" in titles.
- No emojis, no marketing words, no stack traces and no absolute paths by default.
- No page-level horizontal scroll or clipping at 390x844. Lanes scroll in their own box with a note.

## Screenshots I could not open

None. All 198 opened.

## Round 7 high and medium findings

Round 7 had no high findings.

| Round 7 finding | Status | What the images show |
|---|---|---|
| M1: "Table so far" showed 0 requests after 16 commits | Resolved | The panel is titled "Maintenance requests so far" and shows "none yet" at frame 16, 22 and 125 requests at frame 17, and 24 and 344 at frame 19. A note says writer requests are not metered. Residual: L1. |
| M2: decision text for rows undetected by decision never on screen | Resolved | Each such row shows "Why:" with the first sentence and a "Full decision" disclosure. `teeth-ready-decision-open-*` shows it open at all three viewports. Residual: L25. |
| M3: not-exercised playback did not point to the explaining steps | Resolved | It opens on "Step 23 of 48" with "explains the status" pills on steps 23 and 43. Mobile folds the clock steps behind a note. Residual: L17. |

Regression: the round 7 low finding L24 fix (payback shown as "2.85 full reads" in the per-operation table) is visible, but it causes M1 above at 1366x768 with real data.

## Resolution

The commit of 2026-12-07 for every row. Checked in unit and browser tests and in fresh captures of the cost
view at 1366x768 and 1440x900, light and dark, with the published evidence and the sample bundle.

| Finding | Status | What changed |
| --- | --- | --- |
| M1 | Fixed | The caption of every table is a paragraph above the table, outside the box that scrolls sideways, so it wraps to the card. The computed minimum is on two lines ("12 Class A" over "172 Class B"), which makes the table fit: before the change the table was 1357 px wide in a 1332 px card at 1366 px. The header and the values of the payback column are whole in the captures. |
| M1, the test | Added | `web/e2e/overflow.spec.ts` opens every view and state of the screenshot set (33 states, now listed in `web/e2e/states.ts`) at 1366x768 and 1440x900 and fails when any element clips or scrolls its content sideways, or the page does. The only exception is an element marked `data-scroll-region` whose container shows a `data-scroll-note`; the playback lanes are the one such region. It runs in the browser gate, 66 tests. |
| What the test found | Fixed | Before the fix it failed on cost-ready at 1366x768 (the table above) and on all seven matrix states at both sizes: the visually hidden caption of the matrix table kept its padding, so it was a 24 px box holding 509 px of text. That caption was never visible; its padding is now zero. After the fixes all 66 pass. The existing page-width tests then caught a fault of the new caption structure at 768 and 1024 px (the card no longer shrank below its table, page 285 and 29 px too wide); the card has a zero minimum width again. |
| L1 | Fixed | A scenario without maintenance reads "none" and the note begins "No maintenance runs in this scenario." |
| L9 | Not fixed, measured | With "6 by decision" in the one-line row of the phone strip the label wraps and the first data of the cost view moves to y 819; the first-screen test needs y + 40 at most 844 and measured 859. The clause stays on wide screens only. |
| L18 | Fixed | "Close detail" when the cell has no playback. |
| L25 | Fixed | The disclosure reads "The rest of the decision" and holds only the text after the first sentence. |
| L26 | Fixed | Invariant ids are listed in the order of the key ("I1, I5, I7"). |
| L27 | Fixed | "at least 1 search" and "0 of 20 searches" do not wrap. |
| L2, L3, L24 | Not fixed | Colour and contrast; they need measured contrast for every token pair. |
| L4, L5, L6, L7 | Not fixed | Time-lapse layout and copy on a phone, and validator text shown as written. |
| L8 | Not fixed | summary.json carries the value without the target result; needs a field in the schema. |
| L10, L11, L12 | Not fixed | Strip details on a phone and while one file loads; not one-line changes. |
| L13, L14, L19 | Not fixed | Column widths and wrapping inside cells. Nothing is clipped: the new test passes on these states. |
| L15, L16, L17, L20, L21 | Not fixed | Text of the report or of the sample, shown as written; the position of the detail is a layout change. |
| L22, L23 | Not fixed | Collapsing sections on a phone is a design change, not a one-line change. |
| L28, L29 | Not fixed | Sample-only wording, and judged acceptable by the review. |

The test does not cover widths between 761 and 1365 px, where a wide table scrolls inside its card
without a note, and it cannot see text that spills out of a box that does not clip and overlaps a
neighbour without widening the page.
