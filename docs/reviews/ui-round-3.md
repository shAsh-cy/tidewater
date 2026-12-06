# UI review, round 3

## Verdict

I opened all 180 screenshots and judged them fresh against the acceptance criteria, then checked each round 2 high and medium finding against the images. The build is in good shape on desktop: the hero fits at 1366x768 with its legend ending near y 720, one partition is in focus and the rest are quiet in both themes, every state is designed and gives its reason, the playback makes the violating step and affected rows obvious, the copy is plain, and every text and fill I sampled from the pixels meets WCAG AA (lowest text ratio about 4.7:1, lowest data fill 3.2:1 against its track). Eight of the nine round 2 high and medium findings are resolved in the images (one of them with a new flaw) and one is partly resolved. One defect still breaks the 390x844 criterion: in the mobile matrix the two finding cells, the most important cells in the view, draw their red pill flush over the border of the cell box and drop the chevron onto a line of its own (H1). It is narrow and the text stays readable, but it is a visible collision on a criterion that says nothing overlaps at 390. Beyond that there are four medium findings, all on the time-lapse scale or on mobile. Method limits: about half of the desktop captures (mostly 1440x900 and the dark twins of 1366x768) were viewed as contact sheets at 0.54 to 0.57 scale after a full-size read of their 1366x768 sibling; mobile captures were read at full size in column strips except the dark and your-report twins of cost and Injected bugs (0.55 scale). Contrast was measured on sampled pixels, not on every element. Scroll position after opening a playback, hover and focus behaviour, and page-level horizontal scroll cannot be judged from full-page captures. This round does not pass.

## High

**H1. Mobile matrix: the finding cells collide with their own box.**
- Files: `matrix-ready-390x844-light`, `matrix-ready-390x844-dark`, `matrix-your-report-390x844-light`, `matrix-your-report-390x844-dark`, and the matrix part of `matrix-playback-finding-390x844-*`, `matrix-playback-pass-390x844-*`, `matrix-playback-not-recorded-390x844-*` (10 files).
- Wrong: in the cards for race-the-merge and crash-mid-rewrite, the pill "Finding: I5 (no resurrection)" / "Finding: I4 (orphan safety)" fills the cell to its top and right edge with no padding. A pixel scan of `matrix-ready-390x844-light` at y 1570 shows the pill colour running to x 364, the same column as the right border of the box, so the pill is drawn over the border. The chevron no longer fits beside it and sits alone on a second line at the bottom right, so the cell is twice the height of its neighbours and looks broken. Every other cell in the stack is one tidy line.
- Change: at this width let the pill wrap its text inside the box with the normal padding, or shorten it to "Finding: I5" with the invariant name on a second line, and keep the chevron on the first line at the right edge like every other cell.

## Medium

**M1. The time-lapse bands have no scale, so sizes cannot be read from the picture.**
- Files: all `timelapse-ready-*`, `timelapse-your-report-*` (not the rejected ones), `timelapse-empty-no-maintenance-*`.
- Wrong: the legend says "Area is proportional to bytes, on one scale for every band and frame" and "size against the 128 MiB target", but nothing in the picture shows how wide 128 MiB is or what the full track width stands for. Only the highlighted partition gets a byte total (side panel, "3 data files, 369 MiB"); for the other seven bands the reader has a file count and a colour class only. This is the hero chart and the criterion asks for every chart and axis to be labelled. Round 2 filed it as low and it was not changed.
- Change: draw one tick or bracket above the first band marking the width of one target-size file ("128 MiB"), or put a byte total at the right end of each band.

**M2. At 390x844 no view shows any data on the first screen.**
- Files: `timelapse-ready-*-390x844-*` (picture starts near y 700), `timelapse-your-report-390x844-*` (picture starts near y 880, below the 844 px screen), `matrix-ready-390x844-*` (first scenario card near y 920), `cost-ready-390x844-*` (first bars near y 1060), `teeth-ready-390x844-*` (first bug card near y 990).
- Wrong: the evidence strip takes about 300 px for five numbers (labels reserve two lines, units wrap under the value, the fifth tile sits alone on a third row), and it is followed by the tab bar, the heading and a full intro paragraph. In your-report mode the banner adds another 160 px. The hero is not on the first screen of a phone at all in your-report mode and only three bands of it show otherwise.
- Change: at this width compress the strip to one compact row per metric or a two-line summary that expands on tap, and shorten or collapse the intro paragraphs so the picture, the first matrix card and the first chart start within the first 844 px.

**M3. Mobile time-lapse: partition names are cut, and the cut changes from frame to frame.**
- Files: `timelapse-ready-fragmented-390x844-*`, `timelapse-ready-healing-390x844-*` ("eu-centr...", "me-centr..."); compare `timelapse-ready-healed-390x844-*` where the same bands read "eu-central" and "me-central".
- Wrong: when the count has two digits ("36 files") the name is truncated to "eu-centr...", two letters short; when the count drops to "3 files" the full name comes back, so the labels change while scrubbing. The partition key ("region=") is dropped at this width as well. A touch user cannot hover for the full name, and the totals panel only names the highlighted partition.
- Change: give the name column a fixed width that fits the longest name in the scenario (shrink the count to "36" plus a column header "files", or move the count under the name), so no name is cut and nothing moves between frames.

**M4. Mobile cost what-if: the explanation comes before the result it explains.**
- Files: `cost-ready-390x844-light`, `cost-ready-390x844-dark`, `cost-your-report-390x844-light`, `cost-your-report-390x844-dark`.
- Wrong: on desktop the headline "2 full reads, which is 27 min 21 s at 100 reads per day" sits beside the controls. On mobile the order is controls, then the grey box "Two payback figures, two bases" with nine lines of small print, and only then "Payback in this model". The reader moves a slider and has to scroll past a 230 px explanation to see what changed.
- Change: at this width put the "Payback in this model" headline and its three figures directly under the two sliders, then the chart, then the "two bases" box.

## Low

- **L1.** `matrix-your-report-1366x768-light`, `-dark`: the banner pushes the last matrix row (branch-and-tag) to about y 755 to 787, so it straddles the 768 px fold. Round 2 L9, not changed.
- **L2.** `timelapse-empty-no-maintenance-*`: frame 1 reads "Simulated time: 0 ms". "0 s" or "start" would read better than a millisecond unit next to frames that are hours apart.
- **L3.** `timelapse-ready-*` and `timelapse-your-report-*` (all viewports): the scrubber is captured with a focus rectangle around the whole slider, while `timelapse-empty-no-maintenance-*` shows it without. The rectangle is heavy (it boxes about 480 px of empty track at 1366) and competes with the narration line above it.
- **L4.** Hatching in the highlighted band is much heavier than in the muted bands (`timelapse-your-report-*`, `timelapse-ready-fragmented-*`). About half of a hatched highlighted file turns white, so its size colour no longer matches any legend swatch at a glance. Use the same thin hatch as the muted bands, in a contrasting colour.
- **L5.** All `*-loading-*`: the loading panel is a single line with no skeleton, so the page jumps when data arrives (round 2 L13, not changed). In `timelapse-loading-*` the strip tiles say "reading summary.json" while the loaded tiles cite soak.json, matrix.json, mutants.json and benchmarks.json.
- **L6.** `cost-empty-*`: "The cost file has no measured operations. It needs at least one operation and one price table" gives no command to run, unlike `matrix-empty-*` and `teeth-empty-*`, which say "Run make report ...".
- **L7.** Payback chart, `cost-ready-*` and `cost-your-report-*` at 1366 and 1440: the y ticks are "$0.00087" and "$0.00044", not round values, and the x axis starts at a bare "0".
- **L8.** `cost-ready-*`, `cost-your-report-*`: the +22.2% Class A and +19.8% dollar errors on orphan cleanup, several times the stated medians, are styled like every other cell (round 2 L5, not changed).
- **L9.** Mobile playback (`matrix-playback-*-390x844-*`): the step columns are about 25 px wide and "10" and "11" nearly touch in the 11-step run; the slider between the two step buttons is only about 140 px long; its label "Step (arrow keys move one step)" wraps to two lines and names a key a phone does not have.
- **L10.** Mobile strip (`matrix-error-390x844-*`, `teeth-error-390x844-*`, `teeth-empty-390x844-*`, and every ready capture at 390): values in the same row sit on different baselines ("4 engines" about 10 px lower than "14 of 15 injected"), and "injected bugs" breaks after "injected".
- **L11.** `matrix-playback-finding-1440x900-*`: the five header fields wrap so that "Seeds explored" sits alone on a second row; at 1366 two fields wrap. Use a fixed grid.
- **L12.** `matrix-playback-*-1366x768-*`: the playback panel starts at about y 767, exactly at the fold, and at 390 it starts near y 2700, more than 1000 px below the tapped cell. Whether the page scrolls to it cannot be seen in a full-page capture; if it does not, the user sees no change after a click.
- **L13.** `cost-ready-390x844-*`: the edge shadow that marks the scrolling provider strip is about 10 px wide and faint in the light theme. It is there, but easy to miss next to a pill cut at "Amazon S3 St".
- **L14.** `timelapse-ready-*`: the legend line "point at it in the picture" does not apply on touch (390 captures show the same sentence).

## What works well

- The hero fits at 1366x768: in `timelapse-ready-*-1366x768-*` the legend ends near y 720, in `timelapse-your-report-1366x768-*` near y 710 and in `timelapse-empty-no-maintenance-1366x768-*` near y 640. Only the footer is below the fold.
- One thing is in focus: one scenario, one outlined and coloured partition with a bold label, seven muted bands. Measured on `timelapse-ready-healing-1366x768-dark`, the muted fills run from 3.2:1 to 9.3:1 against the track in four separable steps, and the highlighted band is clearly the only blue one. The light theme measures the same 3.2:1 floor.
- The legend covers both colour rows (highlighted and muted), the hatch and the changed-partition bar, and now sits directly under the controls at 390.
- Text contrast: secondary text measures about 7:1 to 8.5:1 in both themes, links about 7:1 and 8.4:1, the finding pill 5.7:1 (light) and 6.3:1 (dark), the banner about 11:1. The lowest text sample was the page subtitle and intro at about 4.7:1.
- The matrix reads at a glance on desktop: two red finding cells that name the invariant, quiet "Not run" and "Unsupported", a chevron on every cell, and the tier stated once.
- The playback is clear: three labelled lanes, a numbered step axis, a marker legend, a red marker and outlined column at the violating step, a red callout, an affected rows table, the affected file, and a "violation" pill on the step in the list. It fits at 390 with 44 px step buttons.
- The cost view explains itself: predicted against measured bars with a unit on every value, a caption that defines the computed minimum and the payback, the recorded 288 input files used consistently, and a box that says why 41 and 2 full reads differ. The payback chart has axis titles, ticks, a legend and the crossing sentence, which moves under the chart at 390.
- Injected bugs: the summary explains 14 of 15 against 16 rows, the misses sort first, the mismatch on B10 is marked "not the expected set", and the mobile cards always show the fired set, expected set and decision for the rows that need them.
- Every state is designed. Errors give the reason, the file and say that retrying will not help when the file is at fault. Empty states name the command. The strip shows "unavailable" with the reason for the tiles whose file failed or is empty. Sections whose file is missing keep their heading.
- Your-report mode is unmistakable in every view and viewport: amber banner with the file name, "YOUR REPORT" strip title, "your report, <file>" under each number, and a "Back to published evidence" button. The rejected-file card says nothing was loaded.
- Text is plain and factual throughout. No emojis, no marketing words. One term ("injected bugs") is used in the strip, tab, heading and empty card.

## Screenshots I could not open

None. All 180 opened.

## Round 2 status, judged from the images

| Id | Round 2 finding | Status | What the images show |
| --- | --- | --- | --- |
| H1 | Payback label clipped at 390 | Resolved | `cost-ready-390x844-*` and `cost-your-report-390x844-*` show "Crossing: paid back after 27 min 21 s, at $0.00037." as a full sentence under the chart. Nothing is cut. |
| M1 | Strip wording differs from the view and between states | Resolved | Every strip reads "Injected bugs caught, 14 of 15 injected bugs" and "Rewrite time over the floor", in loading, ready, error, empty and your-report. `teeth-empty-*` says "lists no injected bug". Leftover: loading tiles cite "summary.json" (L5). |
| M2 | Dark time-lapse: other partitions not quiet | Resolved | Muted fills measure #647489, #7a8a9f, #929fb2, #adb7c4 on a #20252b track, each step about 1.3 times the last; the highlighted band is light blue with a white outline and is the only saturated element. Muted hatch is thin. |
| M3 | Mobile legend far from picture; band labels lose unit | Resolved, with a new flaw | Legend follows the controls, before the totals panel. Labels read "37 files". Names are now cut to "eu-centr..." in some frames (M3 above), and the partition key is still dropped. |
| M4 | What-if file count contradicts the operation | Resolved | Panel reads "2.2 GiB rewritten from 288 input files, the count recorded for this run" and "288 before (recorded), 18 after at this target (the run itself ended with 22)". |
| M5 | Mobile provider strip cut with no affordance | Resolved | A shadow is drawn at the right edge in both themes. It is faint in light (L13). |
| M6 | Cells do not look clickable; non-results compete | Partly resolved | Desktop: every cell has a chevron, "Not run" and "Unsupported" have no box, findings are the only boxed cells. Mobile: the finding cell collides with its box and the chevron wraps (H1). |
| M7 | Mobile touch targets small | Resolved | Frame and step buttons measure about 44x44 px, selects and tabs about 44 px high, "All values" rows about 44 px with a 20 px box, slider thumbs about 26 px. Step columns are still about 25 px, covered by the new step buttons (L9). |
| M8 | Mobile decision hidden; partial results not flagged | Resolved | B06, B14, B13 and B10 cards show fired set, expected set and decision without opening "All values"; B10 carries "not the expected set"; B14 and B10 read "no decision recorded"; these rows sort first and a count line sits above the table. |

Regressions introduced by the fixes:
- The chevron added for M6 does not fit beside the finding pill at 390, which produces H1.
- The "files" unit added for M3 takes width from the name column at 390, which is the likely cause of the truncated names in M3 above (the round 2 review quotes the shorter "ap-east 37" form; I did not see those images).
- No other regression seen. The round 2 lows L1, L9 and L13 are unchanged, as the builder states; the others the builder lists as fixed look fixed in the images (round tick values on the x axis, pill-style inner tabs, own icon for partial detection, empty checkbox in dark theme, no "Try again" on invalid files, Soak run and Benchmarks headings kept in every state).

No project file was modified. The only files I wrote were temporary image crops, contact sheets and three small helper scripts in a scratch directory outside the repository.

# Resolutions

What was done about each finding above. "Fixed" means the change is in the code and covered
by a unit test in `web/src` or a browser test in `web/e2e/smoke.spec.ts`, or visible in the
regenerated screenshots. Decisions are in docs/adr/0065-web-review-round-3-changes.md. The
screenshots show sample fixtures, not real evidence.

## High

| Id | Resolution |
| --- | --- |
| H1 | Fixed. The pill wraps inside the cell and the chevron stays on the first line at the right edge. A browser test at 390 px checks that each finding pill lies inside the padding box of its cell and that the chevron is beside its first line. |

## Medium

| Id | Resolution |
| --- | --- |
| M1 | Fixed. A row above the bands shows a bracket as wide as one target-size file at full band height ("128 MiB target") and, at the right, the bytes of the full band width ("full width: 399 MiB"). The legend explains the bracket. At 390 px the full-width text is left out for room. |
| M2 | Fixed. At 390x844 the first data starts at y 550 (time-lapse), 752 (matrix), 767 (cost) and 769 (injected bugs) in ready state, checked by a browser test; in your-report mode at 641, 843, 858 and 860, so the last two start just below the first screen. The strip is one row per metric (139 px), the introductions have a short form, and the banner is 83 px. |
| M3 | Fixed. The label column fits its longest label and the count has a fixed width. A browser test compares the label boxes at the first frame, the last frame and a frame with two-digit counts, and checks that no name is cut. The "region=" key is still left out at 390 px. |
| M4 | Fixed. At widths up to 900 px the order is sliders, result, chart, then the two-bases box. Browser test at 390 px. |

## Low

| Id | Resolution |
| --- | --- |
| L1 | Not fixed. The last matrix row still crosses 768 px in your-report mode at 1366 px. |
| L2 | Fixed. Zero reads "0 s". |
| L3 | Fixed. The capture drops keyboard focus first, and the focus ring of a slider now sits on its thumb. |
| L4 | Fixed. Every band uses the same thin hatch, in the hatch color that contrasts more with the fill. |
| L5 | Partly fixed. Loading tiles say "source not read yet" and no longer cite a file. Loading panels are still one line. |
| L6 | Fixed. The cost empty state names the command. |
| L7 | Fixed. Dollar ticks are round ("$0.0010", "$0.00050") and the time axis starts at "0 s". |
| L8 | Fixed. A prediction error of 10% or more is set in bold and the caption says so. |
| L9 | Partly fixed. The slider label is "Step". The lane columns of an 11-step run are still about 25 px at 390 px. |
| L10 | Fixed by the one-row strip. |
| L11 | Fixed. The header fields sit in a grid of three columns, one column at 390 px. |
| L12 | No change needed. The page scrolls the playback into view when a cell opens; the browser test "opening a matrix cell brings its playback into view" covers it at 1366 px. |
| L13 | Fixed. The edge shadow is wider and darker. |
| L14 | Fixed. On a device without hover the sentence names the file list only. |

## Also done

- The page reads the time-lapse files the harness writes
  (`scenarios/tidewater-<scenario>.json`) when `scenarios/<scenario>.json` is absent.
- Simulated time is shown as elapsed since the first frame.
- "1 seed", not "1 seeds", in the playback header.

## Lows revisited in the next code pass

Measured with the sample fixtures in the browser tests; decisions are in
docs/adr/0066-web-reads-the-fuller-matrix-and-bug-documents.md.

| Id | Resolution |
| --- | --- |
| L1 | Not fixed, and worse. The matrix legend now counts six statuses and takes three lines at 1366 px; in your-report mode the last matrix row ends at y 878. The banner itself is 50 px. |
| L5 | Fixed. A loading panel is at least 240 px high and shows three placeholder lines, so the content that replaces it moves the page less. |
| L8 | Changed. The error uses the definition of the report, 100 x (predicted - measured) / measured, so the orphan cleanup row reads -18.2% and -16.5%; the caption states the formula. |
| L9 | Partly fixed. Step numbers are 11 px on a phone so two-digit numbers no longer touch. Columns of 24 px were tried: an 11-step run then overflows 390 px by 13 px, so the minimum stays 20 px. |
