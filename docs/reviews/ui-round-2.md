# UI review, round 2

## Verdict

I opened all 180 screenshots and judged them against the acceptance criteria. The build is close: the hero fits at 1366x768, every state is designed, the playback makes the violating step obvious, and the copy is plain. One criterion is still violated at 390x844: the label on the payback chart runs off the right edge and is cut mid-sentence (H1). There are also eight medium findings, the most important being a strip that still says "Mutants" on a page that says "Injected bugs", weak focus in the dark time-lapse, and small touch targets in the mobile playback. Contrast was judged by eye only; I could not measure ratios from images. Scroll position after opening a playback cannot be judged from full-page captures. This round does not pass.

## High

**H1. Payback chart label is clipped on mobile.**
- Files: `cost-ready-390x844-light`, `cost-ready-390x844-dark`, `cost-your-report-390x844-light`, `cost-your-report-390x844-dark`.
- Wrong: the on-chart label "paid back after 39 min 13 s, at $0.00028" runs past the right edge of the chart and is cut at "at $". There is no wrap, ellipsis or scroll affordance, and the dollar value is the point of the label.
- Change: anchor the label to the left of the point when it would overflow, or wrap it to two lines, or move the sentence under the chart at narrow widths.

## Medium

**M1. The evidence strip uses different words from the view it summarises, and its labels change when data arrives.**
- Files: every ready, error, empty and your-report screenshot (for example `teeth-ready-1366x768-light`, `teeth-your-report-1440x900-dark`); `timelapse-loading-*` (all 6); `teeth-empty-*` (all 6).
- Wrong: the tile reads "Mutants caught, 14 of 15 mutants" while the tab, heading and table say "Injected bugs". The loading strip in `timelapse-loading-*` uses "Injected bugs caught" and "Rewrite time over the floor", while the loaded strip uses "Mutants caught" and "Compaction time against floor". The empty card says "The file is valid but lists no mutant."
- Change: use one term ("injected bugs") in the strip, the loading tiles and the empty card, and one label per tile in every state.

**M2. Dark theme time-lapse: other partitions are not visually quiet.**
- Files: `timelapse-ready-healing-*-dark`, `timelapse-ready-healed-*-dark`, `timelapse-your-report-*-dark`.
- Wrong: muted partitions with large files render as light grey, nearly as bright as the highlighted light blue band, and the hatching on them is heavy. The muted legend swatches "1/2 to 1.5" and "over 1.5" are hard to tell apart, and the highlighted "over 1.5" swatch is near white. The light theme is fine.
- Change: lower the lightness of the muted fills and the hatch in dark theme so the highlighted band is clearly the brightest thing, and separate the two top muted classes further.

**M3. Mobile time-lapse: the legend is far from the picture, and band labels lose their unit.**
- Files: `timelapse-ready-*-390x844-*`, `timelapse-your-report-390x844-*`, `timelapse-empty-no-maintenance-390x844-*`.
- Wrong: the color and hatch legend sits at the bottom of the page (about y 1470 to 1700), roughly 500 px below the picture and after the totals panel. Band labels show a bare number ("ap-east 37") with no unit and no partition key.
- Change: put the legend directly under the picture or the controls, and label the count ("37 files").

**M4. Cost what-if panel contradicts the operation it describes.**
- Files: `cost-ready-*`, `cost-your-report-*` (all viewports and themes).
- Wrong: the operation is "Compact 288 small files" and the benchmark table says "288 to 22 files", but the what-if panel says "an estimated 159 input files" and "159 before (estimate), 18 after". The panel says it is an estimate, yet a reader sees two different input counts for the same operation.
- Change: use the count the benchmark already states, or say in the panel why the estimate differs from 288.

**M5. Mobile provider tab strip is cut with no affordance.**
- Files: `cost-ready-390x844-*`, `cost-your-report-390x844-*`.
- Wrong: the last provider tab reads "Amazon S3 Stan" at the right edge. Nothing (fade, shadow, arrow) shows that the strip scrolls.
- Change: add an edge fade or shadow as the playback lanes have, or shorten the names.

**M6. Matrix: clickable cells do not look clickable, and non-results compete with findings.**
- Files: `matrix-ready-*`, `matrix-your-report-*`.
- Wrong: the intro says "Choose a cell to open its playback", but Pass cells are plain text with no button affordance. "Not run" and "Unsupported" cells have bordered boxes of about the same weight as the two findings, so the engine-c column is a column of boxes.
- Change: give openable cells a consistent affordance (underline or chevron), and draw "Not run" and "Unsupported" quieter than findings.

**M7. Mobile touch targets are small.** Sizes are estimated from the images.
- Files: `matrix-playback-*-390x844-*`, `timelapse-ready-*-390x844-*`, `teeth-ready-390x844-*`, `cost-ready-390x844-*`.
- Wrong: playback step columns are about 22 to 25 px wide, the previous and next frame buttons about 38x32 px, slider thumbs about 14 px, and the "All values" checkboxes about 13 px.
- Change: raise the buttons and checkbox hit areas to at least 44x44 px. For steps, rely on larger previous and next step buttons, since the columns cannot widen.

**M8. Injected bugs on mobile: the decision the summary points to is hidden, and partial results are not flagged.**
- Files: `teeth-ready-390x844-*`, `teeth-your-report-390x844-*`; desktop `teeth-ready-*`, `teeth-your-report-*`.
- Wrong: the summary says "The decision column says why", but on mobile cards the decision is behind "All values", including for B06 (0 of 20) and B13 (not applicable). On every viewport, B10 fired I1 only while I1 and I7 were expected, with nothing marking the mismatch. B14 caught 17 of 20 yet reads "none needed".
- Change: always show the decision on cards for rows that are not 20 of 20, mark a fired set that differs from the expected set, and give B14 a decision or a different default text.

## Low

- **L1.** Time-lapse bands have no horizontal scale beyond "Area is proportional to bytes" (`timelapse-ready-*`). Add a tick or bracket showing the width of the 128 MiB target.
- **L2.** Legend text says "Point at a file ... or open the file list below" (`timelapse-ready-*`). The list is in the side panel on desktop and above the legend on mobile, and "point at" does not apply to touch.
- **L3.** `timelapse-empty-no-maintenance-1366x768-*` and `-1440x900-*`: an empty gap of about 90 px sits between the controls and the legend.
- **L4.** Payback chart on desktop (`cost-ready-1366x768-*`, `cost-ready-1440x900-*`): the middle gridline runs through the "paid back after" label, x ticks are odd values ("49 min 1 s"), and the y axis has no title of its own.
- **L5.** Cost tables: "Computed minimum requests" is not defined, the +22.2% prediction error on orphan cleanup is not emphasised, and engine table headers still wrap to two lines at 1366 and 1440.
- **L6.** Cost has three nested tab strips styled the same as the main navigation (`cost-ready-*`). Make the inner ones visually secondary.
- **L7.** Playback (`matrix-playback-pass-1366x768-*`, `-1440x900-*`): step labels 10 and 11 appear in a different bluish color from 1 to 9, and "STEP 10" touches "MAINTAINER" in the all-steps list.
- **L8.** Mobile playback (`matrix-playback-finding-390x844-*`): the "violation" pill stretches the full width, and the affected rows table has columns far apart.
- **L9.** `matrix-your-report-1366x768-*`: the banner pushes the last matrix row to about y 811, below the 768 px fold.
- **L10.** `matrix-empty-*` and `teeth-empty-*`: the cards say the file lists nothing but give no next step. The matrix intro still says "Choose a cell" with no cells.
- **L11.** `cost-empty-no-evidence-*`: the Benchmarks section is silently absent.
- **L12.** The Soak run section appears in `teeth-error-*` and `teeth-empty-*` but vanishes in `teeth-loading-*`, so the page jumps when loading ends.
- **L13.** Loading panels are a single line with no skeleton (`*-loading-*`).
- **L14.** "Try again" is offered on schema-version errors (`teeth-error-*`, `matrix-error-*`), where retrying cannot help.
- **L15.** Dark theme: the unchecked "All values" checkbox looks filled grey (`teeth-ready-390x844-dark`, `cost-ready-390x844-dark`).
- **L16.** The B14 partial-detection pill uses the same ban icon as "Unsupported" in the matrix (`teeth-ready-*`).
- **L17.** Injected bugs: the two misses (B06, B14) are not surfaced first or summarised in a 16-row table.
- **L18.** Mobile matrix cards drop the engine versions, and strip tiles misalign when one wraps (`matrix-error-390x844-*`, `teeth-error-390x844-*`).
- **L19.** `matrix-playback-not-recorded-1440x900-light` was captured with one cell in hover state, so it differs from its siblings.

## What works well

- The hero fits at 1366x768: `timelapse-ready-*` legends end at about y 713, your-report at about 745 and no-maintenance at about 722, with only the footer below the fold.
- No page-level horizontal scroll appears at 390x844, and the playback lanes fit with the step axis visible for 10 and 11 steps.
- The time-lapse legend has highlighted and muted rows plus hatching, and the changed-partition bar agrees with the narration.
- The violating step is obvious: red marker, highlighted column, red callout, "violation" pill and an affected rows table.
- Finding cells are decoded ("Finding: I5 (no resurrection)") and the tier is stated once above the matrix.
- Error states give the reason, the file name and a button. Empty no-evidence states name the command to run.
- The strip shows "unavailable" with the reason when its file failed or is empty.
- Your-report mode is unmistakable: amber banner with the file name, "YOUR REPORT" strip title, "your report, <file>" on each tile, and "Back to published evidence". The rejected-report card says nothing was loaded.
- The payback chart on desktop has ticks, gridlines, an axis title, a labelled crossing point and a legend, and the two payback bases are explained.
- The Injected bugs summary explains 14 of 15 against 16 rows, and the desktop table is readable in both themes.
- Text is plain and factual throughout, with no emojis or marketing words. Units are on nearly every number.

## Screenshots I could not open

None. All 180 opened. Tall mobile captures (2700 px and up) were read as cropped segments so the text was legible.

## Round 1 status, judged from the images

| Id | Round 1 finding | Status | What the images show |
| --- | --- | --- | --- |
| H1 | Playback lanes clipped at 390 | Resolved | Lanes fit, with step numbers in the columns. Columns are narrow (M7). |
| H2 | Muted band colors match no legend swatch | Resolved | A muted legend row is present. Dark muted swatches are hard to separate (M2). |
| H3 | No-maintenance state broken | Resolved | One-line notice, capped bands, selector reads the right scenario, view ends above the fold. |
| M1 | Strip shows numbers from a failed or empty file | Resolved | "unavailable" with reason in error and empty states. |
| M2 | Strip not labelled in your-report | Resolved | "YOUR REPORT" title and per-tile source. |
| M3 | Narration and highlight disagree | Resolved | Changed-partition bar and legend entry present. |
| M4 | Mobile controls far below canvas | Resolved | Controls sit under the picture. The legend is now far below (M3). |
| M5 | Contrast failures | Partly resolved | Light theme looks fine by eye. Dark muted fills and swatches remain doubtful (M2). Ratios not measurable from images. |
| M6 | Playback below the fold, lanes one third width | Partly resolved | Lanes span the panel. The scroll and focus move cannot be seen in full-page captures; the panel starts at about y 767 at 1366. |
| M7 | Matrix has no focus | Partly resolved | Findings decoded, tier stated once, rows fit at 1366. Non-result boxes still compete (M6), and your-report pushes a row below the fold (L9). |
| M8 | Payback figures inconsistent | Partly resolved | The two bases are explained. 159 against 288 input files is a new visible inconsistency (M4). |
| M9 | Payback chart under-labelled | Partly resolved | Resolved on desktop. The new label is clipped at 390 (H1). |
| M10 | Mobile tables are long card stacks | Partly resolved | Shorter, but pages are still 4200 to 4800 px, and the fold hides the decision (M8). |
| M11 | Metaphor copy, 14 of 15 against 16 rows | Partly resolved | Tab, heading and summary fixed. The strip and empty card still say "mutants" (M1). |

Regressions introduced by the fixes:
- The M9 crossing-point label is clipped at 390x844 (H1).
- The M4 reorder moved the mobile legend about 500 px below the picture (M3).
- The M10 "All values" fold hides the decision text that the M11 summary tells the reader to look at (M8).
- The L9 loading tiles use different labels from the loaded strip (M1).
- The M8 explanation exposes the 159 against 288 file count (M4).

No project file was modified. The only files I wrote were temporary image crops and a cropping script in a scratch directory outside the repository.

# Resolutions

What was done about each finding above. "Fixed" means the change is in the code and covered
by a unit test in `web/src` or a browser test in `web/e2e/smoke.spec.ts`, or visible in the
regenerated screenshots. The decisions behind the larger changes are in
docs/adr/0064-web-review-round-2-changes.md. The screenshots show sample fixtures, not real
evidence.

## High

| Id | Resolution |
| --- | --- |
| H1 | Fixed. The crossing sentence is shown under the chart as text when the figure is at most 700 px wide, and inside the plot otherwise. Browser tests at 390, 768, 1024, 1366 and 1920 px check that the visible one lies inside its box and that the page does not scroll sideways. |

## Medium

| Id | Resolution |
| --- | --- |
| M1 | Fixed. Strip tiles use one fixed label and unit per metric in every state ("Injected bugs caught", "14 of 15 injected bugs", "Rewrite time over the floor"). The empty card says "lists no injected bug". No user-facing text says "mutant"; the file name mutants.json remains because it is the real name of the source file. |
| M2 | Fixed. Dark theme contrast against the track: highlighted 4.62, 6.40, 8.85, 11.88; muted 3.23, 4.38, 5.75, 7.60. Unit tests keep 3:1 for every fill, at least 1.25:1 between adjacent classes, and each highlighted fill at least 1.4 times its muted counterpart. The hatch on muted files is one thin line. |
| M3 | Fixed. The legend follows the controls, before the totals panel. Band labels read "3 files". The partition key ("region=") is still dropped at 390 px for width; the full name is in the title of the label and in the totals panel. Browser test at 390 px. |
| M4 | Fixed. The panel uses the count recorded in the engine comparison when a row there is the same run (same rewritten bytes and same Class B requests): "288 before (recorded), 18 after at this target (the run itself ended with 22)". Without such a row it keeps the estimate and says why it can differ. With the sample data the modeled payback changes from 3 to 2 full reads. |
| M5 | Fixed. Tab strips that scroll show an edge shadow on the side with more content. |
| M6 | Fixed. Every cell ends in a chevron, and a sentence above the table says every cell opens its recorded reason. "Not run" and "Unsupported" have no box. Remaining flaw: at 390 px the chevron of a finding cell wraps under the pill. |
| M7 | Fixed, with one limit. At widths up to 760 px buttons, selects, sliders, tabs and the "All values" labels are at least 44 px high, and 44 px wide where they are not text-sized. The playback has "Previous step" and "Next step" buttons. A browser test measures the boxes in all four views at 390 px. The slider thumb itself is drawn 28 px wide inside a 44 px high input. |
| M8 | Fixed. For rows missed, partly detected, not applicable or caught by an unexpected set, the fired set, expected set and decision are always visible on cards. A fired set that differs from the expected one is marked "not the expected set". "none needed" appears only on rows caught in every search by the expected set; other rows without a decision read "no decision recorded". Those rows sort first and a list above the table counts them. |

## Low

| Id | Resolution |
| --- | --- |
| L1 | Not fixed. The bands have no tick for the target size. |
| L2 | Fixed. The text names the totals panel and no longer says "below". |
| L3 | Fixed by the move of the legend under the controls. |
| L4 | Fixed. Wider halo behind the label, round tick values ("30 min", "1 h"), and a title on the y axis. |
| L5 | Partly fixed. The table caption defines the computed minimum, and the engine table has shorter headers with the long form in its caption. The +22.2% prediction error is not emphasized. |
| L6 | Fixed. Inner tab strips are drawn as pills. |
| L7 | Fixed for the spacing: the step number and the lane sit in fixed columns. The color difference could not be reproduced in the regenerated screenshots. |
| L8 | Partly fixed. The pill takes its own width. The affected rows cards are unchanged. |
| L9 | Not fixed. In your-report mode at 1366 px the banner still pushes the last matrix row below 768 px. |
| L10 | Fixed. The empty cards name the command to run, and the matrix intro no longer says "Choose a cell". |
| L11 | Fixed. The Benchmarks section keeps its heading and says when its file is loading, absent or broken. |
| L12 | Fixed. The Soak run section does the same. |
| L13 | Not fixed. Loading panels are still one line. |
| L14 | Fixed. "Try again" is offered only after a failed fetch. An invalid file gets a sentence saying that loading it again will not help. |
| L15 | Fixed. The checkbox is drawn by the page and is empty when unchecked in both themes. |
| L16 | Fixed. Partial detection has its own icon. |
| L17 | Fixed with M8. |
| L18 | Fixed. On cards the engine versions are listed once above the matrix, and strip labels reserve two lines at 390 px. |
| L19 | Fixed. The capture parks the pointer in a corner before each screenshot. |
