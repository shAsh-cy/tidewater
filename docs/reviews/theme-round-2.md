# UI review, theme round 2

File count: `docs/screenshots/` holds 240 PNG files (round 1 had 239; `timelapse-empty-no-maintenance-390x844-dark.png` now exists). They are 40 view states, each at 1366x768, 1440x900 and 390x844, in light and dark: time-lapse 72, matrix 78, cost 42, injected bugs ("teeth") 48. I opened all 240 myself. No file failed to open. Sixteen very tall 390 px captures were shown scaled down and were only partly legible; they are listed at the end.

## Verdict

Passes. I found no high and no medium finding. Seven low findings remain; three of them are round 1 lows that the resolution table records as open.

One limit on this verdict: small text on the tallest 390 px captures could not be read, so a medium fault in mobile small text cannot be ruled out from these images. This matters most for round 1 M-2, which I could only confirm at reduced scale.

## High

None.

## Medium

None.

## Low

**L-1. The strip's health tile is crowded at desktop widths. Rubric item: C4.**
Files: every 1366 and 1440 capture with a full strip, for example `cost-ready-1366x768-light.png`, `teeth-error-1440x900-dark.png`, `timelapse-ready-healed-1366x768-light.png`.
The source link wraps to two tight lines and starts under the gauge glass at the tile's left edge, unlike the other five tiles. Nothing is clipped. This is round 1 L-7, still open.

**L-2. The body says "Loading" while the strip already shows that file's number. Rubric item: H2.**
Files: `matrix-loading-1366x768-light.png`, `teeth-loading-1366x768-light.png`, `teeth-loading-390x844-dark.png`, `cost-loading-1440x900-dark.png` and siblings.
"Loading the injected-bug table" and "Loading the soak run" sit under "21 of 27 bugs, source: mutants.json" and "22 seeds, source: soak.json". In the same captures the bugs tile lacks the "6 undetected by decision" line that the ready captures carry. The numbers shown are the correct ones. This is round 1 L-3, still open.

**L-3. The palest size class is not pale in the light theme. Rubric item: C5.**
Files: `timelapse-ready-fragmented-1366x768-light.png`, `timelapse-ready-fragmented-1440x900-light.png`.
The smallest class is a mid grey-green on a white surface, and its highlighted and muted fills are close. The order from light to dark still reads and the legend explains all four classes. This is round 1 L-6, still open.

**L-4. A stray colon follows the "not run" badge in the engine comparison. Rubric item: C4.**
Files: `cost-ready-1366x768-light.png`, `cost-empty-1440x900-dark.png`, `cost-error-1366x768-light.png`, `cost-your-report-1440x900-light.png` and siblings.
The cell reads "(not run) : Spark is not installed on this machine", with the colon floating after the badge outline. At 1366 the reason then wraps under the badge.

**L-5. The same "not run" status is drawn in two colors. Rubric item: C1.**
Files: `teeth-your-report-1366x768-light.png`, `teeth-your-report-1440x900-dark.png` (amber outline in the control searches table) against `cost-your-report-1366x768-light.png`, `cost-ready-1440x900-dark.png` (neutral outline in the engine comparison).
The icon (circle with dash) and the label are the same in both places, so the status still reads.

**L-6. On 390 px an "unavailable" strip row breaks unevenly. Rubric item: A8.**
Files: `teeth-empty-390x844-light.png`, `teeth-empty-390x844-dark.png`, `teeth-error-390x844-light.png`, `teeth-error-390x844-dark.png`.
In the row "Injected bugs caught / unavailable / mutants.json holds no rows" the label wraps to two lines and the reason wraps to a right-aligned second line ("rows", "not be read"). Nothing overlaps and all the text is readable.

**L-7. On 390 px the backdrop wave's edge passes behind the footer text. Rubric item: C4.**
Files: `cost-loading-390x844-light.png`, `teeth-error-390x844-dark.png`, `timelapse-your-report-390x844-light.png` and other 390 captures.
The last two or three footer lines sit half on the page color and half on the wave color. The text stays readable in both themes.

## Advice (no rubric item)

- The strip's "2.02 x floor" gives no sign that the target was missed; the benchmark table marks the same figure "missed (at most 1.3 x the floor)" (`cost-ready-*`).
- The matrix engine note says "this row does not judge PyIceberg's maintenance", but engines are columns on desktop (`matrix-ready-1366x768-light.png`). Round 1 records the sentence as harness data.
- The mobile narration box keeps a blank second line under a one-line narration (`timelapse-ready-*-390x844-*`, `timelapse-empty-no-maintenance-390x844-dark.png`).
- Playback opens below "Notes on engines", far from the clicked cell (`matrix-playback-*`).
- Step lists name the writer two ways ("duckdb" and "writer w0"). On the your-report time-lapse the pill says "engine tidewater, model tier" while the narration says "DuckDB merge" (`timelapse-your-report-390x844-light.png`).
- The matrix error shows the raw parser message (`matrix-error-*`). The cost and injected-bug errors read better: "must have required property 'per_file_open_ms'", "Unsupported report schema version "2.0"; this page reads version 1.0."
- The 390 px pages for cost and injected bugs run from 4,500 to 9,800 px with no jump links.
- The published injected-bugs evidence has 0 misses, so the missed-row treatment appears only in the sample report (`teeth-your-report-*`).

## Rubric items not judgeable from screenshots

- A1: time to the start of playback. The hero is above the fold in every time-lapse capture; the timing is not judgeable from screenshots.
- A5: design foundation in code.
- A6: keyboard operation and focus order.
- T1: transient overlays while moving. In the stills the data encoding is unchanged.
- T2: numeric contrast ratios. Nothing looked unreadable by eye in either theme.
- T4: animation properties, timing, compositor-only motion and pausing when hidden. Not judgeable from screenshots. The reduced-motion captures show the same content as the normal ones, and nothing in them depends on motion.
- T5: runtime dependencies.
- T6: size and performance budgets.
- T7: provenance of artwork and font licences.
- H1: test coverage of generated sentences.
- Hover and focus states, tooltips, and the sideways scroll of the playback lanes on 390 px (the page states that the lanes scroll).

## What works well

- Numbers agree across each page and with the strip.
  - Matrix: 24 pass + 3 not exercised + 1 finding = 28 = 7 x 4. The sample report's six statuses also sum to 28.
  - Injected bugs: 21 detected rows + 6 by decision = 27 ran, plus 1 not applicable = 28 rows, matching "21 of 27" and "6 undetected by decision" in the strip. The sample has 15 detected + 1 miss + 1 by decision = 17.
  - Cost: the strip's 2.02 x equals the first benchmark row (1.07 s over 0.53 s). The sample's 1.4 x matches its benchmark row.
  - Soak: 22 seeds in the strip and in the soak panel.
- Missing values are never drawn as zero. They read "n/a", "none", "none yet", "unavailable" with a cause, or "loading / source not read yet".
- Every state is designed at all three sizes in both themes:
  - Loading shows three wave lines and a title.
  - Empty shows the still-water picture, a reason and a next action.
  - Error shows a coral border with a triangle, the reason, the file and what to do.
  - The strip tile switches to "unavailable" with the cause.
- Sample and opened-report data is clearly labelled: the amber banner, the "YOUR REPORT" strip heading, "your report, <file>" sources, "(sample data)" on scenario titles and price tabs, and "Sample row." on each bug.
- Status is never color alone. Check, triangle, eye, circle with bar, circle with dash and ring each carry a text label. The missed row adds a left bar.
- The theme is the same on every screen: mark and wordmark, wave edge on the strip, wave dividers above every secondary section and the footer, tide gauge, shared badge shapes and the backdrop wave.
- The time-lapse scale reads as shallow to deep water in both themes. The legend covers the four classes, the muted set, the delete texture, the left-edge bar and the slider marks.
- Predicted and measured series are told apart by color and by a row label in both themes.
- Copy is plain. I saw no water puns.
- No desktop capture shows clipping or overlap.

## Screenshots that could not be opened

None. All 240 opened.

Opened but only partly legible, because very tall 390 px captures are shown scaled down and I could not crop. For these I judged layout order, color, badges and gross overlap, not small text:

- `teeth-ready-390x844-light.png`, `teeth-ready-390x844-dark.png`, `teeth-ready-reduced-motion-390x844-light.png`, `teeth-ready-reduced-motion-390x844-dark.png`, `teeth-ready-decision-open-390x844-light.png`, `teeth-ready-decision-open-390x844-dark.png` (about 103 px wide; text not readable)
- `cost-ready-390x844-light.png`, `cost-ready-390x844-dark.png`, `cost-ready-reduced-motion-390x844-light.png`, `cost-ready-reduced-motion-390x844-dark.png` (about 125 px wide; headings only)
- `teeth-your-report-390x844-light.png`, `teeth-your-report-390x844-dark.png` (about 152 px wide; partly readable)
- `matrix-playback-finding-390x844-*`, `matrix-playback-pass-390x844-*`, `matrix-playback-observed-390x844-*`, `matrix-playback-not-exercised-390x844-*` (165 to 192 px wide; layout only)
- `cost-your-report-390x844-*`, `cost-empty-390x844-*`, `cost-error-390x844-*` (193 to 222 px wide; mostly readable)

All 390 px time-lapse, loading, empty, no-evidence and injected-bug error captures were read at full size.

## Status of round 1 high and medium findings

| Round 1 finding | Rubric item | Status in round 2 | Evidence |
| --- | --- | --- | --- |
| H-1: sample scenario's number shown as published evidence under the published file's name | H4 | Fixed | All six `timelapse-empty-no-maintenance-*` captures, including the 390 dark one that was missing. They show the banner "Showing your report: append-only.json", the strip headed "YOUR REPORT" with "Your report has no summary document, so there are no totals to show for it.", and the title "Appends only (sample data)". No published file is named and no strip number is shown. The 0% health appears only in the side panel for the sample. |
| M-1: on 390 px the target bracket runs through "full width: N MiB" | A8 | Fixed | `timelapse-your-report-390x844-light.png`, `timelapse-your-report-390x844-dark.png`, `timelapse-empty-no-maintenance-390x844-light.png`, `timelapse-empty-no-maintenance-390x844-dark.png`, all read at full size. "full width: 277 MiB" and "full width: 257 MiB" sit on their own line under the bracket, clear of it. |
| M-2: on 390 px the missed row's coral bar covers the first character of the row | A8 | Appears fixed; not confirmed at full size | `teeth-your-report-390x844-light.png`, `teeth-your-report-390x844-dark.png`, seen at about 152 px wide. The bar is on the card's outer edge, and "B17" and "Decision: none recorded." start inside it with a visible gap. I could not check the gap at full size. The desktop captures of the same row are clean. |
| M-3: on 390 px the strip's numbers do not name their source files | H6 | Fixed | `teeth-loading-390x844-light.png`, `cost-loading-390x844-dark.png`, `teeth-error-390x844-light.png`, `timelapse-your-report-390x844-light.png`, all read at full size. The rows end in `soak.json`, `matrix.json`, `matrix.json`, `mutants.json`, `benchmarks.json`. Table health has "source: tidewater-fragment-and-heal.json" on its own line; in report mode it reads "your report, merge-pressure". The sources do not overlap labels or values. |

Round 1 lows, for reference:

- L-1 (status icons): fixed. Observed has an eye, no-work has a ring, and "not run" has the circle with dash and a badge.
- L-4 (payback sentence): fixed. It now reads "after 1.04 full reads, which is 15 min at 100 reads per day".
- L-5 (wave dividers): fixed. They appear above "Notes on engines", "Control searches", "Soak run" and "Benchmarks".
- L-2 (file naming between empty and error states): not rechecked in this pass.
- L-3, L-6 and L-7: still present, reported above as L-2, L-3 and L-1.

## Resolution

Round 2 has no high and no medium finding, so the review loop stops here, one round short of
its cap of three.

| Item | Status |
| --- | --- |
| M-2 of round 1, not confirmed at full size by the reviewer | Confirmed by a browser test instead: `web/e2e/smoke.spec.ts` ("the bar of a missed row lies beside its text") measures the gap at phone width and fails without the fix |
| L-1 to L-7 of this round | Open. Listed in `docs/STATUS.md` |
| Advice items | Open. Not findings under the rubric |
| Small text on the tallest 390 px captures | Not judged by either round. The overflow and overlap specs in `web/e2e` cover clipping and overlap at that width; wording on those pages is the same as on desktop |

The screenshots in `docs/screenshots/` are the set this round judged.
