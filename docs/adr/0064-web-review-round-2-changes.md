# 0064: Web changes after UI review round 2

Status: accepted

## Context

UI review round 2 (docs/reviews/ui-round-2.md) read the 180 screenshots again and did not
pass: one high and eight medium findings, five of them caused by the round 1 fixes. Most fixes
are plain corrections. This record covers the ones where a reviewer could ask why it was done
this way. Contrast figures are WCAG ratios from `contrast()` in `web/src/design/tokens.ts`,
measured against the band track of the dark theme (`surfaceRaised`, #20252b).

- The what-if panel estimated 159 input files for an operation that the engine comparison of
  the benchmarks document records as 288 to 22 files. The cost document itself carries no file
  count and no key that links an operation to a benchmark row.
- In the dark theme the muted fills reached 10.5:1 against the track while the highlighted
  set started at 4.62:1, so a muted band of large files was brighter than most of the
  highlighted band.
- The crossing label of the payback chart is SVG text, which neither wraps nor clips to the
  plot. At 390 px it ran past the right edge.
- Controls measured on the 390 px screenshots were below 44 CSS pixels.

## Decision

- File counts in the what-if panel come from the engine comparison when one of its rows is
  the same run as the selected operation. A row counts as the same run when its status is
  "ran" and both its rewritten bytes and its Class B request count equal the measured values
  of the operation. The panel then says "recorded" and also shows the output count the run
  ended with, next to the count the model computes for the chosen target. When no row
  matches, the estimate stays (measured Class B requests divided by requests per file read)
  and the panel says why it can differ: the divisor is an average, and a rewrite also reads
  delete files and manifests. With the sample fixture the recorded count changes the modeled
  payback from 3 to 2 full reads.
- Dark theme fills. Highlighted: 4.62, 6.40, 8.85, 11.88. Muted: 3.23, 4.38, 5.75, 7.60.
  Every fill keeps 3:1 against the track. Unit tests require that adjacent classes in each set
  differ by at least 1.25:1, that each highlighted fill has at least 1.4 times the track
  contrast of its muted counterpart, and that the brightest muted fill stays below the second
  brightest highlighted one. The delete hatch on a muted file is one line 1 px wide in
  whichever hatch color contrasts more with the fill; the highlighted band keeps the two-line
  hatch 1.5 px wide.
- The crossing sentence exists twice: as SVG text in the plot and as an HTML line under the
  chart. A container query on the figure shows exactly one of them, the HTML line when the
  figure is at most 700 px wide. The chart horizon is the first round duration (from a fixed
  ladder of minutes, hours and days) that is at least twice the payback time, so the crossing
  sits in the left half, the label always runs to the right, and the ticks are round values.
  A browser test checks at 390, 768, 1024, 1366 and 1920 px, for the shortest and the longest
  sentence of the sample data, that the visible one lies inside its box.
- At widths up to 760 px buttons, selects, tabs and the fold checkbox labels are at least 44
  px high (and 44 px wide where they are not text-sized), range inputs are 44 px high with a
  28 px thumb, and the playback has "Previous step" and "Next step" buttons because its lane
  columns cannot widen. A browser test measures the boxes at 390 px in all four views.
- Strip tiles take their label and unit from a fixed list in the page, keyed by metric id,
  in every state. The summary document's own label and unit are no longer shown, since they
  made the loaded strip differ from the loading strip and from the wording of the views.
- A column of a stacked table can decide per row whether it folds behind "All values". In the
  injected-bug table the fired set, the expected set and the decision stay visible for every
  row that was missed, partly detected, not applicable, or caught by a set other than the
  expected one. Those rows sort first. "none needed" is printed only for a row caught in every
  search by the expected set; any other row without a decision reads "no decision recorded".
- An error is marked transient when the fetch failed or the server answered with an error
  status. Only then the card offers "Try again". A file that was fetched but is invalid gets
  a sentence saying that loading it again will not help.

## Rejected alternatives

- Matching the operation to a benchmark row by label text ("Compact 288 small files"): labels
  are free text. Matching on two measured numbers is exact and fails closed to the estimate.
- Adding a file count to the cost document: that is a schema change outside the web
  workstream. It would be the cleaner source, see Consequences.
- Anchoring the SVG label to the left of the point when it would overflow: the page cannot
  measure text without layout code in the renderer path, and at 390 px neither side has room
  for the sentence.
- Widening the lane columns of the playback to 44 px: eleven steps would no longer fit 390
  px, which was the high finding of round 1.
- Muting by opacity in the dark theme: rejected in ADR 0063 for the same reason as before,
  the result depends on the track color and cannot be tested as a token.

## Consequences

- If two engine rows ever share bytes and Class B requests with one operation, the first is
  used. A key from operation to benchmark row in the report schema would remove the guess.
- The slider thumb is 28 px wide, not 44. The input's hit area is 44 px high and a tap
  anywhere on the track moves the thumb, and the step buttons give a 44 px target for single
  steps. The test measures the input box, since a pseudo-element has no box to measure.
- The fixed strip labels mean a new metric id in the summary needs a line in the page before
  it shows.
- Not addressed in this round: a scale tick for the target size on the bands, the last matrix
  row falling below 768 px in your-report mode at 1366 px, and skeleton loading panels.
