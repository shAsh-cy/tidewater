# Independent UI review, round 5

## Verdict

I opened all 186 screenshots and judged them against the acceptance criteria. The UI is close: the hero fits at 1366x768 in every time-lapse state, every state is designed and gives its reason, the new matrix statuses do not read as passes, and the Injected bugs table is now readable on desktop. It still fails on one clipped control at 390x844 and on a damaged chart label in every desktop cost capture, and some tool-style text remains in the playback. Round 4's H1 and five of its nine mediums are resolved, M5 is mostly resolved, and M1 and M2 are partly resolved. One round 4 low (L11) has regressed into a medium. Verdict: does not pass.

Method limits:
- Long mobile pages (cost, matrix playback, Injected bugs at 390 wide) are downscaled by the image viewer to between 0.25x and 0.5x. I judged their structure there and read their text from the desktop twins.
- Contrast was judged by eye, not measured.
- No screenshot shows the detail of an "Observed" cell, so that detail view is unjudged.

## High

**H1. Price-provider control is cut off at the right edge on mobile.**
- Files: `cost-ready-390x844-light.png`, `cost-ready-390x844-dark.png`, `cost-your-report-390x844-light.png`, `cost-your-report-390x844-dark.png`.
- What is wrong: the row of provider pills runs past the viewport. The second pill ends mid-word ("Amazon S3 St...") with no closing border, fade or scroll hint. This breaks the criterion that nothing is clipped or truncated without affordance at 390x844.
- Caveat: read from a downscaled capture, so confirm on a device.
- Change: wrap the pills onto two lines, or stack them full width.

## Medium

**M1. Payback chart label has a damaged glyph (regression of round 4 L11).**
- Files: `cost-ready-1366x768-*`, `cost-ready-1440x900-*`, `cost-your-report-1366x768-*`, `cost-your-report-1440x900-*`.
- What is wrong: the crossing label reads "paid back after 15 mir , at $0.00012" on real data, with the "n" of "min" cut. On sample data the "s" after "27 min 21" is cut. The label also sits on the cost line. The wider halo from round 4 appears to be erasing part of the text.
- Change: draw the label as one text run on one background box, offset clear of the line. The mobile "Crossing: paid back after ..." line under the chart is fine.

**M2. Tool-style text still shows as user text in playbacks.**
- Files: `matrix-playback-finding-*`, `matrix-playback-*` (all viewports).
- What is wrong:
  - Step lists still show "zamboni compact ok: started", "harness read ok", "ok: armed: ..." for a fault step and "tidewater compact (write phase) ok: parked at its first write".
  - Per-fault tables show raw fault keys in monospace.
  - Paths are listed as full s3:// URIs.
  - "ADR 0043" is an unlinked internal reference.
- Change: phrase steps as sentences, give faults plain names with the key as secondary text, show the file name with the full path behind a disclosure, and link or drop the ADR ids.

**M3. Not-exercised reason is awkward and repeated.**
- Files: `matrix-playback-not-exercised-*`.
- What is wrong: the reason reads "the subject of the scenario did not occur: not seen: a dangling-delete removal committed a snapshot". The double colon reads like a log line, and "What did not occur" restates it directly below.
- Change: one sentence, stated once, for example "No dangling-delete removal committed a snapshot, so the behaviour under test never happened."

**M4. Mobile evidence strip shows bare numbers.**
- Files: every `*-390x844-*` capture with a populated strip.
- What is wrong: the strip shows "22", "7", "4" and "21 of 27" with no unit. Only "2.02 x floor" carries one. Desktop shows "22 seeds", "7 scenarios" and so on. This breaks the criterion of units on every number.
- Change: keep the unit word after the value on mobile.

**M5. Mobile Injected bugs page is very long and opens on undetected rows.**
- Files: `teeth-ready-390x844-light.png`, `teeth-ready-390x844-dark.png` (9,748 px tall); also `cost-ready-390x844-*` (7,903 px).
- What is wrong: 28 cards, and the first six are undetected-by-decision cards with full decision paragraphs. The first detected bug is several screens down, so the first impression is a run of "0 of 20".
- Change: collapse decision text behind a disclosure on mobile, or add a compact summary list (id, count, strip) above the cards.

**M6. Finding detail is hard to read without the folded text.**
- Files: `matrix-playback-finding-*`.
- What is wrong: the per-fault table is hard to read without the folded text (how is [withheld, report pending]). The header also shows a seed count beside a run count with no stated relation.
- Change: add a sentence on how to read the table, and say how seeds relate to runs.

## Low

- **L1.** Matrix table still extends past the fold at 1366x768, with the engine notes below it (`matrix-ready-1366x768-*`). The zamboni column is very wide, leaving the chevron far from the status. Legend items run together inline.
- **L2.** Engine note leftovers (`matrix-ready-*`): the fragment "First seen in fragment-and-heal", the jargon "never headed a ref", and "this row does not judge PyIceberg's maintenance" although pyiceberg is a column.
- **L3.** Mobile band labels drop the "ts_day=" key and the "full width: N" label (`timelapse-*-390x844-*`).
- **L4.** Dark theme: muted legend swatches are hard to tell apart, and loading skeleton bars are close to invisible (`*-loading-*-dark.png`, including `teeth-loading-*-dark.png`).
- **L5.** `timelapse-empty-no-maintenance-*` shows a "(sample data)" scenario under the real evidence strip without the your-report treatment.
- **L6.** The "Data files per frame" sparkline has no y ticks (`timelapse-*`).
- **L7.** Narration repeats itself (`timelapse-*`): "deleted 1 object from storage: deleted 1 orphan file, 37 bytes", and "added 1 data file and removed 15 data files: 2 of 2 groups committed".
- **L8.** The legend says "point at it in the picture" on touch viewports (`timelapse-*-390x844-*`).
- **L9.** The real time-lapse scenario has no delete files, so hatching appears only in the sample your-report captures. The legend does explain it.
- **L10.** Cost desktop (`cost-ready-1366x768-*`, `cost-ready-1440x900-*`):
  - target pills wrap to two lines inside their capsule ("missed (at most 1.3 x the floor)");
  - the Operation cell wraps to six lines at 1366;
  - the intro paragraph is capped narrow while other text runs full width;
  - there is a blank gap between the payback headline and the data-files row.
- **L11.** The cost engine comparison uses "196 to 4 files" for before and after, while neighbouring columns use "(min to max)" for a range. The "none" row carries an unexplained green "ran" pill.
- **L12.** The strip value "2.02 x floor" gives no hint that the 1.3 x target was missed.
- **L13.** Injected bugs table (`teeth-ready-*`, `teeth-your-report-*`):
  - "Other violations" shows a bare "0" where other rows say "1 of 20 searches";
  - time precision is mixed ("3.1 s" beside "3.96 s");
  - "Fired in detecting searches" wraps to three lines at 1366;
  - "ADR 0035", "ADR 0071" and "ADR 0005" are unlinked.
- **L14.** `teeth-your-report-*`: the detection strip is a solid bar for most rows but segmented for B14, while the legend says "one segment per search". The 0 of 20 strip on B17 is close to invisible in light theme.
- **L15.** `teeth-your-report-*`: Control searches shows "Orphan cleanup 0 of 81" under a sentence saying maintenance had work to do. A zero row should be flagged.
- **L16.** `timelapse-your-report-rejected-*` offers "Back to published evidence" although published evidence is already shown.
- **L17.** The mobile narration box reserves three lines, which leaves an empty block on short narrations (`timelapse-*-390x844-*`). This is an acceptable trade for stable controls.

## What works well

- **Hero:** fully visible at 1366x768 in every time-lapse state, with one partition highlighted and the rest muted, plus a target bracket and scale.
- **Legends:** cover size colors, hatching and the changed bar. The Injected bugs strip now has a key above the table.
- **Matrix statuses:** clearly distinct. Finding is red, boxed and names the invariant. Not exercised is a neutral half circle, Observed is an amber outline, and the legend says "Not a pass" with counts. Only pass keeps a green pill.
- **Playback:** three labelled lanes, a numbered step axis, a marker legend and a highlighted selected column. The violation has a red marker, a callout that names the invariant and the step and a "violation" pill in the list. Step counters are one-based and match totals.
- **Injected bugs on desktop:**
  - the mistake column is readable and slugs break cleanly;
  - decision text sits on a full-width line;
  - Detected and Other violations are separate columns;
  - decided rows use a neutral pill and a real miss uses a red one with "no decision recorded";
  - the invariant key sits under the table;
  - Control searches and Soak run carry units.
- **States:** all designed in all four views.
  - Loading has a titled skeleton.
  - Empty gives the next step ("Run make report").
  - No-evidence has its own message.
  - Error gives the reason, the file, and "loading it again will not help".
  - The strip says "unavailable" with the cause.
  - Your report has an amber banner with the file name, a "YOUR REPORT" strip and a Back button.
- **Mobile:** all 390 captures are exactly 390 px wide, long paths wrap, the time-lapse controls stay put while stepping, and the matrix key sits above the first card.
- **Copy and theming:** copy is plain, with no marketing words or emojis. The two themes are consistent and I saw no text contrast failure by eye.

## Screenshots I could not open

None. All 186 opened.

## Round 4 high and medium findings

| Round 4 | Finding | Status | Note |
|---|---|---|---|
| H1 | Page 439 px wide at 390 in finding playback | Resolved | Capture is 390 px wide |
| M1 | Raw tool output as user text | Partly resolved | Narration is prose and raw output sits behind a disclosure; step lists, fault keys and s3 URIs remain (M2) |
| M2 | Finding header hard to read and run-on | Partly resolved | Finding reason is clean with a per-fault table; not-exercised reason is still awkward (M3) and the table is hard to read (M6) |
| M3 | Pass-styled pill in Not exercised detail | Resolved | Plain muted text; Observed detail has no screenshot |
| M4 | Injected bugs table crushes the mistake column | Resolved | Desktop is readable; mobile length is filed as M5 |
| M5 | Engine note run-on | Resolved (mostly) | One sentence per line; small leftovers in L2 |
| M6 | Detection bar has no legend | Resolved | Key line with three swatches above the table |
| M7 | Mobile time-lapse controls move while stepping | Resolved | Controls stay at the same position across frames |
| M8 | Mobile matrix legend after all cards | Resolved | Compact key with counts above the first card |
| M9 | Step counter zero-based against total | Resolved | "Step 1 of 48" |

Regression: round 4 L11 (payback label) was "changed" with a wider halo and now has a cut glyph in every desktop cost capture (M1).
## Resolution

The commit of 2026-12-06 for every row. Checked in the browser tests and in fresh captures of the affected
states at 1366x768 and 390x844, light and dark, with the published evidence and the sample bundle.

| Finding | Status | What changed |
| --- | --- | --- |
| H1 | Fixed | The pills wrap onto further lines. A browser test at 390 px fails if any element of the cost view, or the right edge of a provider pill, lies past the viewport. |
| M1 | Fixed | The crossing label is one text run on one filled box, with no halo. Right of the marker it sits below the cost line, left of it above, where the saving line does not run. Read whole in the captures: "paid back after 15 min, at $0.00012". |
| M2 | Fixed | Steps read "zamboni started a compaction run", "harness armed a fault: ...", "tidewater compaction paused at its first write (write phase)", "harness read the table". Faults read as words with the key as small secondary text. The footer says once that an ADR number names a decision record under docs/adr in the repository. |
| M3 | Fixed | One sentence built from the missing facts: "No dangling-delete removal committed a snapshot, so what this scenario tests did not happen." The separate "What did not occur" entry is gone. |
| M4 | Fixed | Every phone strip value keeps its unit ("22 seeds", "21 of 27 injected bugs"). Each metric is a one-line row; the source shows the file name without ".json" in a column of fixed width. The strip is 143 px high (139 px before units). The first-screen test is unchanged and passes: the cost view's short introduction moved the request classes to a line under the bars. |
| M5 | Fixed, choice recorded here | On a phone a decision folds behind a "Decision" disclosure and the order is misses, detected rows, rows undetected by decision, rows not applicable. The wide layout keeps the decision line and lists misses and decided rows first. The order differs by CSS only, so a screen reader meets the wide order. |
| M6 | Fixed | The table says how to read it. The report does not say how seeds map to runs, so a cell with a per-fault table shows runs only. |
| L7 | Fixed | A reason that repeats the file counts is left out ("deleted 1 object from storage", "added 1 data file and removed 15 data files"). |
| L11 | Fixed | "from 196 to 4 files". The row of no engine reads "no maintenance, the baseline" in place of the pill. |
| L13 | Partly | "0 of 20 searches" in place of a bare 0; seconds always have two decimals. The fired column still wraps at 1366 px. |
| L14 | Fixed | Every row has one segment per search, from the counts when the report lists no per-search results. The colour of a search that found nothing is darker. |
| L16 | Fixed | A rejected file with the published evidence still shown offers "Close this message". |
| L1 | Not fixed | Seven scenarios with their descriptions and the notes are taller than 768 px. |
| L2 | Not fixed | Harness text. |
| L3, L4, L6, L8, L10, L15, L17 | Not fixed | Not in this pass; L17 is judged acceptable by the review. |
| L5 | Not fixed | Every published scenario has maintenance, so the state is shown with the labelled sample. |
| L9 | No change | A fact about the published scenario. |
| L12 | Not fixed | summary.json carries the value without the target result; needs a field in the schema. |

Also added: a capture state for the detail of an observed cell (`matrix-playback-observed`, shown
with the sample bundle because no published cell is an observed one). The set is now 32 states,
192 images.
