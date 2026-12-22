# UI review, round 9

## Verdict

All 198 screenshots were opened and judged. The round 8 medium finding (cost table clipped at 1366x768) is resolved in the images and I saw no regression from that fix. The hero fits at 1366x768 in every state, every state is designed, the new matrix statuses "Observed" and "Not exercised" cannot be mistaken for a pass, and the "Detected" and "Other violations" columns are clearly separate. There is no high finding. There is one new medium finding: in the "your report" state the Control searches section prints a fixed conclusion that the data beside it contradicts. Most round 8 lows persist. Because of the one medium finding, this round does not pass.

Method limits:
- Contrast is judged by eye, not measured.
- Tall mobile captures (matrix playbacks 5155 to 6040 px, cost up to 8043 px, injected bugs up to 9718 px) are downscaled by the viewer. I could judge their structure but not read their small text.
- Whether touch targets are large enough is estimated from the images.

## High

None.

## Medium

**M1. The Control searches conclusion is stated regardless of the data.**
- Files: `teeth-your-report-1366x768-light.png`, `teeth-your-report-1366x768-dark.png`, `teeth-your-report-1440x900-light.png`, `teeth-your-report-1440x900-dark.png`; presumably also the two 390x844 files, where the text is too small to read.
- What is wrong: the section says "The table shows that maintenance had work to do in them, so a clean result is not an idle one." The table directly under it has the row "Orphan cleanup, 81 runs, 0 of 81 runs". For that operation the clean result is exactly the idle one the section exists to expose. The row is styled like every other row. The sample also has no "Dangling-delete removal" row, and nothing says so. The published data (`teeth-ready-*`) happens to have work in every row, so the sentence is true there only by luck.
- What to change: derive the sentence from the rows. When any operation has 0 runs with work, or no finished runs, say so by name (for example "Orphan cleanup had no work in any of its 81 runs, so its clean result says nothing") and mark that row with an icon and text, not color alone. List operations that never ran as "not run".

## Low

Time-lapse

- **L1.** `timelapse-ready-*-dark.png`, `timelapse-your-report-*-dark.png`: in the dark theme the two largest highlighted size classes are pale blue and near white, the muted swatches are near-identical greys, and hatching on muted bands is loud. Widen the lightness steps and soften the muted hatching. (R8 L2)
- **L2.** `timelapse-loading-*-dark.png`, `matrix-loading-*-dark.png`, `cost-loading-*-dark.png`, `teeth-loading-*-dark.png`: skeleton bars are barely visible against the card. Raise their contrast. (R8 L3)
- **L3.** `timelapse-empty-no-maintenance-390x844-*.png`, `timelapse-your-report-390x844-*.png`: the play controls sit below the first screen (about y 895 and y 1000). On touch the legend still says "point at it in the picture". Move the controls above the bands or make them sticky, and use "tap" wording on mobile. (R8 L4)
- **L4.** `timelapse-ready-*-390x844-*.png`: the narration box is about three lines tall for one line of text, "Frame N of M" hangs under a short slider, and the "ts_day=" prefix is dropped from band labels. Tighten the box and keep the partition key.
- **L5.** `timelapse-empty-no-maintenance-*.png`: a sample scenario is shown under the published evidence strip with no visual tie between the two. The pill says "engine tidewater" while the narration says "DuckDB appended". Label the writer and the engine separately.
- **L6.** `timelapse-empty-no-maintenance-1366x768-*.png`, `timelapse-your-report-1366x768-*.png`: the hero fits with only about 3 to 8 px to spare. One more legend line or banner line would push it below the fold. Leave a margin.
- **L7.** `timelapse-error-*.png`, `cost-error-*.png`: the reason is raw validator text ("must have required property 'title'", "at /coefficients"). Rephrase it as "the file is missing the field ...". (R8 L7)
- **L8.** `timelapse-your-report-rejected-*.png`: the view shows only the rejection card, while the text says the published evidence is still shown. Keep the published hero under the message. (R8 L6)

Evidence strip

- **L9.** All ready states: "2.02 x floor" gives no sign that the benchmark target was missed, although the Cost view says "missed". Add "target missed" to the tile. (R8 L8)
- **L10.** All `*-390x844-*` ready states: the "6 undetected by decision" sub-line is absent from the mobile strip. Source links ("soak", "matrix") are small touch targets. (R8 L9)
- **L11.** `matrix-empty-390x844-*.png`, `matrix-error-390x844-*.png`, `teeth-empty-390x844-*.png`, `teeth-error-390x844-*.png`: "unavailable" rows wrap raggedly, with the label on two lines ("Injected bugs / caught") and the reason right-aligned on two lines. Put the reason on its own full-width line. (R8 L10)
- **L12.** `matrix-loading-*.png`, `cost-loading-*.png`, `teeth-loading-*.png`: the strip shows final numbers from the file the body says is still loading. `teeth-loading-*` omits the "6 undetected by decision" line that `cost-loading-*` shows. Show "loading" in the affected tile. (R8 L11)

Matrix

- **L13.** `matrix-ready-1366x768-*.png`, `matrix-ready-1440x900-*.png`: the zamboni column is about twice as wide as the others because of one Finding pill. Engine notes fall below the fold. Version forms differ ("iceberg-go v0.8.0" against "tidewater 0.1.0"). (R8 L13)
- **L14.** `matrix-your-report-1366x768-*.png`: the header "tidewater 0.0.0-sample *" wraps to two lines. (R8 L14)
- **L15.** `matrix-ready-*.png`, engine notes: "this row does not judge" describes a column, "never headed a ref" is jargon, and "First seen in fragment-and-heal" is a fragment. (R8 L15)
- **L16.** `matrix-playback-finding-*.png`: the detail opens below the table and notes (about y 1075), so nothing changes on screen after a click. Internal fault ids and snapshot numbers are unexplained. Scroll to the detail and gloss the ids. (R8 L16)
- **L17.** `matrix-playback-not-exercised-*.png`: narration is raw ("zamboni dangling, nothing to do", "zamboni compact, unsupported"). Write sentences. (R8 L17)
- **L18.** `matrix-playback-observed-*.png`: the cell is amber "Observed", but the callout and the "violation" pill inside the playback are red, identical to a Finding. Add a line saying why this counts as observed and not as a finding (1 of 3 runs, did not repeat).
- **L19.** `matrix-ready-390x844-*.png`: the Finding pill wraps to two lines inside its row.

Cost

- **L20.** `cost-ready-1366x768-*.png`, `cost-empty-1366x768-*.png`, `cost-error-1366x768-*.png`: "missed (at most 1.3 x the floor)" wraps inside its pill, "iceberg-go" breaks as "iceberg-" / "go", one operation name wraps to five lines, and a scenario cell wraps to three. Use no-wrap on names and pills and rebalance the column widths. (R8 L19)
- **L21.** `cost-ready-*.png`: several items are raw or unclear. (R8 L20)
  - The CPU string is raw ("AMD Ryzen 7 7840HS w/ Radeon 780M Graphics").
  - The source URL is printed raw in monospace.
  - Query time precision is mixed ("89.18 ms" against "111 ms").
  - "model tier", "engine tier" and "counting S3 proxy" are unexplained.
  - "Rows per file at target 4,342,445 rows" is ambiguous.
- **L22.** `cost-your-report-*.png`: "checked on sample." and "... 11 GB memory, sample." read as broken sentences. (R8 L21)
- **L23.** `cost-ready-390x844-*.png` (8043 px): very long page with no section jump links. `cost-your-report-390x844-*.png`: labels "Request dollars (R2 prices)" and "Wall time (min to max)" wrap. (R8 L22)

Injected bugs

- **L24.** `teeth-ready-390x844-*.png` and `teeth-ready-decision-open-390x844-*.png` (9674 and 9718 px), `teeth-your-report-390x844-*.png` (6367 px): 28 cards in one column with no filter, no jump to "undetected by decision", and Control searches and Soak run at the very bottom. Add anchors or collapse the detected rows by default.
- **L25.** `teeth-ready-*-light.png`: in the per-search strip, the "other violation" segment (brown, B14) is a 4 px square beside dark green and is hard to spot. The dark theme's amber is clearer. Use a lighter amber or a taller segment in light.
- **L26.** `teeth-ready-*.png`: "28 rows" in the caption against "21 of 27" in the headline needs the reader to add the not-applicable row. Say "27 ran, 1 not applicable".
- **L27.** `teeth-ready-1366x768-*.png`: "Equality-delete applicability uses <= instead of <" leaves a lone "<" on its own line.
- **L28.** `teeth-*`, Soak run tiles: "Steps 1,410", "Seeds 22" and "Violations 0" are bare numbers, with the unit carried only by the label. Elsewhere on the page numbers carry units ("29 steps"). Make them consistent.
- **L29.** `teeth-your-report-*.png`: the missed row B17 shows "Decision: none recorded." in the same grey as ordinary notes. The red pill is clear, but the row has no tint or border, so only the pill marks a miss among 18 rows.

## What works well

- The hero is fully visible at 1366x768 in ready, sample, empty, error, loading and "your report" states.
- Matrix statuses are distinct by icon, text and color in both themes. "Observed" and "Not exercised" both carry "Not a pass" in the legend, and neither is green.
- Per-fault tables in the cell detail have a caption, plain column names and units. On mobile they become cards with no horizontal scroll.
- In playback, the violating step is unmistakable: highlighted column, "!" marker, red callout naming invariant and step, a "violation" pill in the step list, and affected files and rows listed.
- Injected bugs: "Detected" and "Other violations" are separate columns with units ("0 of 20 searches"). The B14 other violation is explained inline. Rows undetected by decision have a neutral pill, "none, by decision", a "Why:" line and a working "The rest of the decision" disclosure. Nothing wraps or clips at 1366 or 1440.
- Cost: the table and caption fit at 1366x768. The chart has a title, axis labels, units, a labelled payback point and a legend.
- Empty, no-evidence, error and loading states exist for every view, give a reason, name the file and say what to run. The "your report" banner and strip label are visible everywhere.
- No horizontal scroll or clipped content was seen at 390x844. Text is plain, with no marketing words and no emojis. No stack traces or absolute paths were shown; full paths sit behind a disclosure.

## Screenshots that could not be opened

None. All 198 opened.

## Round 8 high and medium findings

| Round 8 finding | Status | Evidence in images |
|---|---|---|
| High | none existed | n/a |
| M1. Per-operation cost table and caption clipped at 1366x768 with real data | resolved | `cost-ready-1366x768-light.png` and `-dark.png`: the caption wraps above the table, the header "Payback, as measured" is whole, "2.85 full reads", "1.56 full reads" and "n/a" are whole, and the computed minimum is on two lines. No clipping at 1440 or in `cost-your-report-*`. |

Regressions: none seen.

Round 8 lows the builder claimed fixed, as the images show them:

| Round 8 low | Status | What the images show |
|---|---|---|
| L1 | resolved | "none" and "No maintenance runs in this scenario." |
| L5 | resolved | The sparkline has frame labels and "baseline: 0 files". |
| L18 | resolved | The link reads "Close detail". |
| L25 | resolved | "The rest of the decision" opens and shows its text. |
| L26 | resolved | Invariants are listed in order. |
| L27 | resolved | "at least 1 search" and "0 of 20 searches" stay on one line at 1366 and 1440. |

## Resolution

The commit of 2026-12-14 for every row. Checked in unit and browser tests (the overflow test included) and in
fresh captures of the injected-bug view with the published evidence and with the sample bundle, and
of the observed detail, at 1366x768 and 390x844, light and dark.

| Finding | Status | What changed |
| --- | --- | --- |
| M1 | Fixed | The sentences of the Control searches section are built from its rows (`web/src/teeth/control.ts`). When every operation had work and there is no violation: "Every maintenance operation had work to do in some of its runs, so the clean result is not an idle one." Otherwise the operations with work are named, and each of the others gets its own sentence: "Orphan cleanup had no work in any of its 81 runs, so the result of these searches says nothing about it." and "Dangling-delete removal did not finish a run in these searches, so their result says nothing about it." Such a row carries an alert icon and the words "no work" or "not run". A known operation the document does not list is shown as a row, "not run". With a violation in the control searches the word clean is not used. Unit tests cover the three cases. |
| L18 | Fixed | Above the callout of an observed detail: "Observed, not a finding: an invariant was violated in this recorded run, and the violation did not repeat. A finding is a violation that repeats. The report gives the reason as: ...". The cell has no run counts as fields, so the counts come from its recorded reason. |
| L22 | Fixed | The sample price table is "checked on 2026-12-01 (sample date)" and the sample machine line ends "Linux". |
| L26 | Fixed | "28 rows (27 ran, 1 not applicable)", counted from the rows. |
| L27 | Fixed | The last word of a mistake stays with the word before it when it is one or two characters long. |
| Every other low | Not fixed | Out of the scope set for this round; the reasons of round 8 stand. |

### Sentence audit

Every sentence on the page that states something about the data was read against the question:
is it derived from the document, or true for any valid document? Changed:

| Sentence | Problem | Now |
| --- | --- | --- |
| Control searches: "maintenance had work to do in them, so a clean result is not an idle one" | False when a row has no work, an operation is absent, or the searches had a violation. | Derived, see M1. |
| Injected bugs headline: "N of M ... were detected in at least one search" | N counted the rows that met their requirement, which is another number when a row was detected in fewer searches than required. | N counts the rows with at least one detecting search. |
| Injected bugs headline: "Each ran 20 independent searches" | Taken from one field of the document while each row carries its own count. | Said only when every row that ran has that count; otherwise "Each was set to run 20 independent searches, and the rows give the number each ran". |
| Other violations: "I1, I7, expected, but fired outside a maintenance step" | In a mixed list the words applied to every id. | The expected ids are named: "I1, I7: I7 is expected, but fired outside a maintenance step". |
| Soak run: "A long random search" | The document may hold a short run. | "A random search with no bug injected." |
| Matrix introduction: "Each engine runs each curated scenario" | False for a cell that was not run or is unsupported; the sample has such cells. | "One cell per engine and curated scenario. Where the scenario ran, the harness checked the invariants after every step; a cell that did not run says why." |
| Matrix: "Every cell ran in the model tier" | Same. | "Every cell belongs to the model tier". |
| Matrix legend, finding: "the cell names it and opens the playback" | Invariant and playback are optional fields. | "... where the report holds them". |
| Matrix table caption: "Choose a cell to open its playback" | A cell may have none. | "... to open its detail". |
| Time-lapse notice: "so the bands fragment and nothing heals them" | A scenario with one append does not fragment. | "so nothing here compacts or cleans the table". |
| Rejected file: "the other tabs still show the published evidence" | False when a report of the reader was open before the rejected file. | Then it reads "The report you opened before it is still shown." |

Read and left as they are, because they are derived or hold for any valid document:

- Time-lapse: the frame sentence and its snapshots (derived, round 6); "none yet" and "none" for requests (derived from the frames); the note that only maintenance requests are metered (the schema says so since 2026-12-07); the legend texts, which describe how the picture is drawn; "No maintenance ran in this scenario" (shown only when no frame is a maintenance step).
- Matrix: the legend meanings of pass, observed, not exercised, unsupported and not run (definitions of the statuses in the schema); the counts per status; the tier descriptions (properties of the two tiers); "No invariant was violated in this run" and its two variants (shown by status and only when the playback holds no violation); the not-exercised sentence (built from `missing`); "explains the status" (derived, round 7); the caption of the per-fault table (says what can happen, not what did); the clock summary row (counted from the steps).
- Cost: the payback headline, chart label and comparison box (derived, round 6); "the count recorded for this run in the engine comparison" against "an estimated" (chosen by whether a row of the comparison is the same run); the prediction error line (states that the report publishes it); the bold errors (computed per cell); "met" and "missed" (the report's own field) with the target in the unit of the row; the price warning (shown only when the table asks for it); the benchmark and engine captions (definitions of the columns).
- Injected bugs: the four counts and the order in the caption (counted and sorted from the rows); "by decision" and "not applicable" (from `required` and `status`); the definitions under the table.
- Strip: every value and "6 undetected by decision" (read or counted from the documents); "unavailable" with its reason (from the state of the cited file).
- Empty, loading and error states: each is chosen by the state of the file, and "loading it again will not help" is shown only for an error that is not transient.

Not derivable from the documents, and reported as such: whether a missed benchmark target is
missed (the strip has the value only), and how the seeds of a cell map to its runs.
