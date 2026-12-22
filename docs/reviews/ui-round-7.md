# Independent UI review, round 7

## Verdict

All 192 screenshots opened and were viewed (time-lapse 54, matrix and playbacks 66, cost 36, injected bugs 36). The UI holds up well against real data: the hero fits at 1366x768, every state is designed in both themes and at three viewports, "observed" and "not exercised" cannot be mistaken for a pass, nothing clips or scrolls the page sideways at 390x844, and every number carries a unit. All six round 6 medium findings are resolved in the images and I saw no regression. There is no high finding. Three medium findings remain: the time-lapse totals panel shows 0 requests after 16 real commits, the decision text for the six bugs undetected by decision is not visible in any capture, and the 48-step not-exercised playback gives no pointer to the steps that explain its status. Because medium findings remain, this round does not pass.

Method limits:
- The files were reviewed in four parallel passes, one per view, and then consolidated. I re-opened `timelapse-ready-fragmented-1366x768-light.png` and `timelapse-ready-healing-1366x768-light.png` myself to confirm M1; the other findings rest on the per-view passes.
- Contrast was judged by eye, not measured.
- The tallest mobile captures were downscaled by the viewer until small text was unreadable: `cost-ready-390x844-*` (8043 px), `cost-your-report-390x844-*` (5227 px), `teeth-ready-390x844-*` (9158 px), `teeth-your-report-390x844-*` (6403 px) and the mobile playbacks (5155 to 6618 px). Structure, order, clipping and wrapping were judged on those images; small text was read from the desktop twins, so mobile-only wording there is unread.
- Not captured, so not judged: time-lapse frames other than 16, 17 and 19 of 19; cost tabs other than Class A and providers other than R2; any "Decision" disclosure in the open state; whether the page scrolls to an opened cell detail.

## High

None.

## Medium

**M1. "Table so far" shows 0 requests after 16 real commits.**
- Files: `timelapse-ready-fragmented-*` (all 6).
- Problem: at frame 16 of 19 the panel reads "Data files 30 files", "Manifests 16 files", "Class A requests 0 requests", "Class B requests 0 requests". The line under it says "Class A: PUT, COPY, multipart and LIST requests." Thirty data files and sixteen manifests with zero PUTs is a contradiction on its face. One frame later (`timelapse-ready-healing-*`) the tiles read 22 and 125, and 24 and 344 at frame 19. The sample scenario does count writer requests ("6 requests", "2 requests" at frame 1 in `timelapse-empty-no-maintenance-*`), so the two data sources behave differently under the same labels.
- Likely cause (inferred, not shown): the published scenario meters maintenance requests only.
- Change: count writer requests, or label the tiles for what they hold (for example "Maintenance class A requests") and show "not metered" instead of 0 on writer frames.

**M2. The decision text for rows undetected by decision is never on screen.**
- Files: `teeth-ready-1440x900-*`, `teeth-ready-1366x768-*`, `teeth-your-report-1440x900-*`, `teeth-your-report-1366x768-*`; the mobile twins appear the same.
- Problem: rows B05, B06, B21, B22, S01 and P01 show "0 of 20 searches, by decision", "none, by decision" and a closed "Decision" disclosure. The not-applicable row B13 is the same. These six rows are the whole gap between 21 and 27 in the headline number, and the reader gets no reason without opening each row. No capture shows a disclosure open, so the wording, length and wrapping of the decision text cannot be judged at all. This is a side effect of the round 6 M5 fix, which collapsed the paragraphs.
- Change: show a one-line reason in the row and keep the disclosure for the full text. Capture one state with a disclosure open at 1366 and at 390.

**M3. The not-exercised playback does not point at the steps that explain its status.** (The weakest of the three; could be argued low.)
- Files: `matrix-playback-not-exercised-*` (all 6); to a lesser degree `matrix-playback-pass-*`.
- Problem: the detail has 48 steps and opens at "Step 1 of 48", narrating "duckdb append added 3 data files (snapshot 2)". The reason is "No dangling-delete removal committed a snapshot, so what this scenario tests did not happen." The steps that show this are 23 and 43 ("zamboni dangling, nothing to do") and 45 ("zamboni compact, unsupported"). They are small hollow circles among 48 dots and carry no tag in the 48-row list, where "harness advanced the clock by 1 min" appears about 17 times.
- Change: open on the first step that explains the status, and tag those rows in "All steps" the way a violation row carries its pill. On mobile, fold the clock ticks or put the list behind a disclosure (the page is 6618 px).

## Low

Time-lapse:
- L1. `timelapse-ready-fragmented-*`: "w0 append added 2 data files (snapshot 16)". "w0" is not explained anywhere; the sample says "DuckDB append". Use "writer w0 appended 2 data files". The same id appears in `matrix-playback-pass-*` and `matrix-playback-not-exercised-*`.
- L2. `timelapse-*-dark.png` ready-type captures: the four muted legend swatches are near-identical greys, and the two largest highlighted classes are both near white. The lightness ramp also runs the opposite way to the light theme. (Round 6 L1.)
- L3. `*-loading-*-dark.png`, all views: skeleton bars are barely visible. The cost benchmarks section has no skeleton, only text. (Round 6 L2.)
- L4. `timelapse-your-report-390x844-*`, `timelapse-empty-no-maintenance-390x844-*`: the "full width: 277 MiB" scale label shown on desktop is dropped, so the band scale is unlabelled on mobile.
- L5. `timelapse-*-390x844-*`: band labels drop "ts_day=", and the legend says "point at it in the picture" on a touch device. (Round 6 L4.)
- L6. `timelapse-empty-no-maintenance-390x844-*`, `timelapse-your-report-390x844-*`: play controls sit at about y 895 and y 1000, below 844. A one-line narration sits in a box three lines tall, which adds to this. (Round 6 L5.)
- L7. `timelapse-empty-no-maintenance-*`: "Appends only (sample data)" sits under the published strip, and the pill reads "engine tidewater, model tier" while the banner says no maintenance ran and the only actor is DuckDB. (Round 6 L6.)
- L8. `timelapse-your-report-rejected-*`: the tab body holds only the error card. The card says the other tabs still show the published evidence, but this tab shows nothing until the message is closed. Render the published time-lapse under the card or say so.
- L9. `timelapse-error-*`, `cost-error-*`, `matrix-error-*`: the reason carries validator or parser phrasing ("must have required property 'title'", "at /coefficients: must have required property 'per_file_open_ms'", "Expected property name or '}' in JSON at position 2 (line 1 column 3)"). Each is framed by a plain sentence, the file and the retry advice, so it is acceptable; a plainer form would be better. (Round 6 L15.)
- L10. Sparkline "Data files per frame (peak 30 files)" has no y ticks. (Round 6 L3.)
- L11. `timelapse-empty-no-maintenance-1366x768-*`: the page is 774 px, 6 px over the fold. The hero and controls are above it.

Evidence strip:
- L12. All published strips: "Rewrite time over the floor 2.02 x floor" gives no sign that the 1.3 x target was missed, while the cost page marks it "missed". "x floor" has a dotted underline that suggests a hover tooltip touch users cannot reach. (Round 6 L18.)
- L13. All ready strips: "Injected bugs caught 21 of 27 bugs" reads as six misses. Add "6 undetected by decision".
- L14. `matrix-empty-390x844-*`, `matrix-error-390x844-*`, `teeth-empty-390x844-*`, `teeth-error-390x844-*`: "unavailable" and its reason wrap raggedly. (Round 6 L16.)
- L15. Mobile strips: source links are about 12 px tall on a 23 px row pitch, small for touch.
- L16. `teeth-loading-*`: the strip already shows "21 of 27 bugs" while the body says the table is loading.

Matrix and playbacks:
- L17. `matrix-playback-not-exercised-*`: terse strings "zamboni dangling, nothing to do", "zamboni compact, unsupported". Snapshot numbers beside steps are unexplained (for example "(snapshot 10)" at step 1). "The harness armed a fault" is capitalised while "harness advanced the clock" is not. (Round 6 L13, L14.)
- L18. `matrix-playback-finding-*`: the armed fault is drawn with the same blue filled dot as "committed or ok". Give it its own marker and legend entry.
- L19. `matrix-playback-finding-*`: the Result pill in the detail is white with a red outline, while the table cell and legend use a filled red pill. The outlined form matches the Observed pill apart from hue. Use the filled form.
- L20. `matrix-playback-finding-*`, per-fault table: internal fault ids sit in monospace under the plain names and add nothing.
- L21. `matrix-ready-*` engine notes: "this row does not judge PyIceberg's maintenance" though pyiceberg is a column; "never headed a ref" is jargon; "First seen in fragment-and-heal" is a fragment; the note wraps at a narrow fixed width on a wide page; version forms differ ("iceberg-go v0.8.0", "tidewater 0.1.0"). (Round 6 L9.)
- L22. `matrix-playback-*`: the detail opens below the table and the notes, about y 1070 on desktop and about y 3000 on mobile. (Round 6 L12.)
- L23. `matrix-ready-1366x768-*`, `matrix-ready-1440x900-*`: the zamboni column is about twice as wide as the others; at 1366 the table and notes run past the fold. `matrix-your-report-1366x768-*`: the header "tidewater 0.0.0-sample *" wraps. (Round 6 L8, L10.)

Cost:
- L24. `cost-ready-1440x900-*`, `cost-ready-1366x768-*`: the operation table says "3 full reads" under "Payback, as measured" while the what-if box says "Report, as measured 2.85 full reads" for the same operation. This is the residue of round 6 M2. Show "2.85 full reads" in the table.
- L25. `cost-*-1366x768-*`: "Compaction of every partition through the counting S3 proxy" wraps to five lines; "iceberg-go" breaks as "iceberg-" / "go"; "missed (at most 1.3 x the floor)" wraps inside its pill. (Round 6 L19.)
- L26. `cost-ready-*`, `cost-empty-*`, `cost-error-*`: ranges with equal ends ("121 ms to 121 ms", "58 requests (58 to 58)", "0 s (0 to 0)"), and mixed precision in one column ("89.18 ms to 39.93 ms" beside "111 ms to 35.95 ms"). The price source is a raw monospace URL; the sample reads "checked on sample." (Round 6 L20.)
- L27. `cost-ready-*`: "model tier", "engine tier" and "counting S3 proxy" are unexplained. "Rows per file at target 4,342,445 rows" sits beside "7.8 MiB rewritten" and "1 after at this target" and reads as if it described the output file; label it "Rows a full file holds at this target".
- L28. `cost-ready-390x844-*`: the page is 8043 px.

Injected bugs:
- L29. `teeth-your-report-*`: "The table shows that maintenance had work to do in them" sits above "Orphan cleanup, 81 runs, 0 of 81 runs", unmarked. Sample data only; the published table is consistent (121 of 177, 5 of 24, 36 of 83, 30 of 81). Mark a zero-work row and make the sentence conditional. (Round 6 L23.)
- L30. `teeth-ready-*`: "Fired in detecting searches" lists invariants beyond "Expected to fire" (B01: fired "I1, I5, I2", expected "I5") while Other violations says "0 of 20 searches". Say in the footnote that these are not counted as other violations, and sort the lists.
- L31. `teeth-ready-*`, `teeth-your-report-*`: "0 detected in fewer searches than required" is hard to parse and is not tied to the caption word "misses". Use "0 misses (detected in fewer searches than required)".
- L32. `teeth-*-light.png` row B14: strip segments are about 4 px and the single brown segment is hard to tell from green; it is also drawn under the Detected pill, which blurs the two columns slightly. (Round 6 L24.)
- L33. `teeth-ready-*`, `teeth-your-report-*` desktop: "at least 1 search" wraps in every detected row; in the sample "0 of 20 searches" wraps while Detected has spare width.
- L34. `teeth-your-report-*` row B17: "Decision: none recorded" is drawn as a disclosure with nothing to open (inferred).
- L35. Soak tiles: "Steps 1,410 steps", "Seeds 22 seeds", "Violations 0 violations" repeat the label as the unit.
- L36. `teeth-ready-390x844-*`: 9158 px, 40 px longer than in round 6. (Round 6 L25.)

## What works well

- The hero fits at 1366x768 in the three published ready states. One partition is outlined and saturated, the others muted. The target bracket, the size-class legend, the hatching and the changed-bar legend are all present, and band widths match the stated sizes.
- Narration matches the picture on the captured frames. Frame 17 reads "added 2 data files and removed 30 data files across 2 commits (snapshots 17 and 18)" and the bands go from 30 files to 2.
- Matrix statuses are distinct by shape, colour and text in both themes: red filled pill, amber outline with a triangle, neutral half circle, green check. The legend says "Not a pass" for Observed and Not exercised and gives counts with "cell(s)".
- The violating step is obvious in the finding and observed playbacks: highlighted column, red marker, a callout that names the invariant and the step, and a "violation" pill on the row. Lanes, step axis and slider are labelled; the marker legend covers every marker.
- The per-fault table has a caption that explains how to read it.
- Cost arithmetic is internally consistent wherever it could be checked: "1.04 full reads ... 15 min at 100 reads per day", the chart crossing, the prediction errors (-50%, -20.7%, +139.6%), and the dollar columns at R2 prices. Tiny dollar values are shown in full. Both charts have titles, axis labels, units and legends.
- Injected bugs: Detected and Other violations are separate columns, the strip has a legend, the summary counts agree with the rows (21 + 6 + 1 = 28), and Control searches is clear on published data.
- Every state exists for every view in both themes and three viewports. Errors give the reason, the file and whether retrying helps. Empty states say what to run. The rejected-file state names the version mismatch and the size limit with a unit.
- "Your report" is unmistakable: amber banner with the file name, "is not sent anywhere", "Back to published evidence", a "YOUR REPORT" strip and "(sample data)" in titles.
- At 390 px nothing is clipped or overlapping and no page scrolls sideways. Lanes scroll inside their own box with a note saying so, tables become cards, and play buttons are about 44 px.
- Copy is plain and factual: no marketing words, no emojis, no stack traces, no absolute paths by default.

## Screenshots I could not open

None.

## Round 6 high and medium findings

Round 6 had no high findings.

| Round 6 finding | Status | What the images show |
|---|---|---|
| M1 healing frame narration disagrees with the picture | Resolved | `timelapse-ready-healing-*` reads "tidewater compact (cleanup phase) added 2 data files and removed 30 data files across 2 commits (snapshots 17 and 18)", matching 30 files becoming 2 with changed bars on both bands. |
| M2 payback headline states two figures that disagree | Resolved | "after 1.04 full reads (the 2nd read completes it), which is 15 min at 100 reads per day"; the box and chart label agree. Residue in the operation table: "3 full reads" against "2.85 full reads" (L24). |
| M3 observed legend promises a playback the capture lacks | Resolved | Legend reads "the playback is kept when one was recorded. Not a pass". `matrix-playback-observed-*` shows lanes, violating step 7 of 8, the callout, affected rows and files. The no-playback case is kept as `matrix-playback-not-recorded-*`. |
| M4 fault injection attributed to the engine under test | Resolved | "The harness armed a fault for (engine): ...". Marker legend reads "invariant violated (shown in place of the outcome of that step)". Leftover: the fault step uses the "committed or ok" marker (L18). |
| M5 injected bugs desktop order contradicts caption and mobile | Resolved | Caption reads "28 rows. Order: misses, detected, undetected by decision, not applicable." and the desktop rows follow it; the first screen shows detected rows. Mobile shows the same block order (structure only, downscaled). Side effect: the decision text is now never visible (M2 above). |
| M6 missed benchmark target refers to a floor the row lacks | Resolved | "missed (at most 3 x target file size; measured 4.86 x)" in `cost-ready-*`, `cost-empty-*`, `cost-error-*`. Rows with a floor still read "at most 1.3 x the floor". |

Regressions: none seen in layout or content. The one cost of a round 6 fix is M2 above (decision text hidden by the M5 fix). M1 above (0 requests) was not reported in round 6; the images cannot show whether it is new.

## Resolution

The commit of 2026-12-07 for every row; the reasons for M1, M2 and M3 are in
docs/adr/0069-request-totals-are-maintenance-and-a-detail-opens-on-what-explains-it.md. Checked in
unit and browser tests and in fresh captures of the affected states at 1366x768 and 390x844, light
and dark, with the published evidence.

| Finding | Status | What changed |
| --- | --- | --- |
| M1 | Fixed | The request tiles sit under "Maintenance requests so far" and read "none yet" before the first maintenance frame (frame 16), then 22 and 125, then 24 and 344. The note says that only maintenance runs are metered and that writer requests are not in these documents. The sample scenarios no longer count writer requests; a unit test checks the published scenario and the three samples. |
| M2 | Fixed | Each row with a decision shows its first sentence after "Why:" and a "Full decision" disclosure for the whole text. New capture state `teeth-ready-decision-open` (published evidence, every viewport and theme) shows the first one open. The set is now 33 states, 198 images. |
| M3 | Fixed | The zamboni merge-pressure detail opens on step 23 of 48, and steps 23 and 43 carry the pill "explains the status". Step 45 is not tagged: the missing fact names the dangling-delete removal only. A finding or observed detail opens on its violating step as before. On a narrow screen the 16 clock steps are one row with their total (16 min); the lanes still show them. |
| L1 | Fixed | "writer w0 appended 2 data files"; "duckdb appended 1 data file". Other operations keep their form ("writer w0 upsert added 3 data files and 3 delete files"). |
| L13 | Fixed on wide screens | "21 of 27 bugs" with "6 undetected by decision" on a line under it. Hidden at 900 px and below, where the one-line rows have no room; the first-screen test passes unchanged. |
| L18 | Fixed | An armed fault is a hollow diamond with its own legend entry. |
| L19 | Fixed | The Result pill of a finding detail is the filled red pill of the table. |
| L24 | Fixed | The operation table shows "2.85 full reads". |
| L26 | Fixed in part | A range with equal ends is one value ("58 requests", "121 ms, unchanged"). Mixed precision in the query time column and the price source are unchanged. |
| L31 | Fixed | "0 misses (detected in fewer searches than required)". |
| L34 | Fixed | "Decision: none recorded." is a plain line. |
| L35 | Fixed | "Steps 1,410", "Seeds 22", "Violations 0". |
| L2, L3, L32 | Not fixed | Colour and contrast; they need measured contrast for every token pair. |
| L4, L5, L6, L7, L8, L10, L11 | Not fixed | Time-lapse layout and copy outside the listed set. L7 is the labelled sample, because every published scenario has maintenance. |
| L9, L17, L21 | Not fixed | Text of the report, the validator and the parser, shown as written. |
| L12 | Not fixed | summary.json carries the value without the target result; needs a field in the schema. |
| L14, L15, L16 | Not fixed | Strip details on a phone and while one file loads. |
| L20 | Not fixed | The fault keys are the names the report and the repository use; kept as small secondary text. |
| L22, L23, L25, L33 | Not fixed | Position of the detail, column widths and wrapping at 1366 px. |
| L27, L28, L29, L30, L36 | Not fixed | Not in the listed set. |
