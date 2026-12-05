# UI review, round 1

The reviewer read the 180 screenshots of the evidence site (30 states, three viewports, two
themes; sample fixtures, not real evidence). This file lists every finding and what was done
about it. "Fixed" means the change is in the code and covered by a unit or browser test named
in the row, or visible in the regenerated screenshots. Design decisions behind the larger
changes are in docs/adr/0063-web-review-round-1-changes.md.

Contrast figures are WCAG ratios from `contrast()` in `web/src/design/tokens.ts`.

## High

| Id | Finding | Resolution |
| --- | --- | --- |
| H1 | Playback lane chart clipped at 390 px with no affordance; step axis out of view. | Fixed. The lanes are now one column per step that share the width (20 px minimum), with the step number inside the column, so the axis cannot drift. Eleven steps fit at 390 px: the browser test checks that the lanes do not overflow and that the first and last step are in the viewport. Longer playbacks scroll, with an edge shadow, a line of text, and the selected step kept in view. |
| H2 | Colors in non-highlighted bands match no legend swatch; order differs between themes. | Fixed. The 38 percent opacity is gone. Other partitions use a muted set of the same four classes with the same lightness order (unit test), and the legend has a second row, "Other partitions, shown muted", with those swatches. |
| H3 | "No maintenance" state: notice pushes the legend below the fold; selector names another scenario; bands stretched. | Fixed. The notice is one line. Bands are capped at 48 px and the picture shrinks to its bands. The selector shows the name of the scenario on screen. The browser test checks at 1366x768 that the whole view ends above 768 px, the selector reads `append-only`, and a band label is at most 48 px tall. |

## Medium

| Id | Finding | Resolution |
| --- | --- | --- |
| M1 | Evidence strip shows numbers "from" a file whose view says it failed or is empty. | Fixed. A tile reads "unavailable" with the reason when the file it cites could not be read, has not been generated, or holds no rows (unit tests for all three). |
| M2 | In "your report" mode the strip does not say whose numbers it shows. | Fixed. The strip is titled "Your report", its border takes the banner color, and each tile reads "your report, <file>" instead of a link to the published file. |
| M3 | Narration and highlight disagree; nothing marks the band this frame changed. | Fixed. Every partition whose files differ from the previous frame gets a bar at the left edge of its band, a legend entry, and hidden text on its label for screen readers. The highlight stays where the user pinned it. In the first frame every partition that holds a file is marked, which is correct but not informative. |
| M4 | Mobile: scrubber and controls a full screen below the canvas. | Fixed. Narration and controls now sit directly under the picture at every width; the totals panel follows. Browser test at 390x844. |
| M5 | Likely contrast failures: muted fills and dividers in dark theme, "under 1/8" swatch, hatch in muted bands, disabled next-frame button. | Fixed, measured. Lowest fill against the band track (which is also the divider color): light 3.37 highlighted and 3.23 muted, dark 4.62 and 3.83. Lowest fill against the legend surface: light 3.82 and 3.66. The hatch reaches at least 4.3 on every fill. The disabled button keeps muted text (at least 4.5) and a dashed border in the strong border color (at least 3). All of these pairs are in `tokens.test.ts`. |
| M6 | Playback opens below the fold; lane chart uses a third of the panel width. | Fixed. Opening a cell moves focus to the playback panel and scrolls it to the top of the viewport; the lanes span the panel (browser test: title and lanes in the viewport at 1366x768, lanes wider than 80 percent of the panel). |
| M7 | Matrix has no visual focus; tier repeated and unexplained; "Finding I5" not decoded; last rows below the fold. | Fixed. Passes are plain text with no box; findings are a filled pill in a bordered cell and read "Finding: I5 (no resurrection)". The tier is stated once above the table with what it runs against, and appears in cells only in a row that mixes tiers. Rows are tighter: the seven sample rows end at about 752 px at 1366x768. |
| M8 | Payback figures look inconsistent between the table and the what-if panel. | Fixed by saying what each counts. The table column is "Payback, as measured" and its caption defines it. The what-if panel shows both figures side by side (report: 41 full reads for $0.00041; model: 3 full reads for $0.00028 in the sample) with one paragraph on the two bases. The input file count stays an estimate, because the schema does not carry it, and the panel says so next to the number. |
| M9 | Payback chart under-labelled. | Fixed. Three ticks and gridlines per axis, an axis title, a point at the crossing and a label with the payback time and the dollar value. |
| M10 | Mobile tables are very long card stacks; cards repeat labels; engine names wrap. | Partly fixed. The row header is now the card title (no repeated "Scenario"), matrix cards label cells with the engine name alone, and secondary columns fold behind an "All values" checkbox per card. Full-page heights at 390 px, read from the regenerated screenshots of the sample fixtures: injected bugs 4216 px (was about 7400), cost 4651 px (was about 5270), matrix 2566 px. What remains: the cost page is still long because its bar chart and what-if panel are not tables, the fold is per card, and there is no "expand all". |
| M11 | Copy of the fourth view is a metaphor, as is the tab name; "14 of 15" against 16 rows unexplained. | Fixed. Tab and heading are "Injected bugs" (the route stays `#/teeth`). The intro says what a row is and what was measured. The summary says the table has 16 rows, 15 that ran and 1 not applicable, which is left out of the count. |

## Low

| Id | Finding | Resolution |
| --- | --- | --- |
| L1 | Three counters (Snapshot, Step, Frame). | Fixed. The time-lapse counts frames and the playback counts steps; the snapshot number follows the sentence in parentheses. |
| L2 | "Not run" legend pill wraps on mobile. | Fixed (no wrapping inside matrix pills). |
| L3 | Cost tab strips wrap to two rows on mobile. | Fixed. Tab strips stay on one row and scroll sideways if they do not fit; the measure tabs have shorter names. |
| L4 | Unexplained terms. | Fixed for Class A and Class B (defined in the cost intro and the time-lapse panel), "x floor" (tooltip in the strip, sentence above the benchmark tables), "Stopped by" (now "Stopped because it reached its step budget"), "pending report" (decoded) and "40 A, 296 B" (now "40 Class A, 296 Class B"). |
| L5 | Number formatting. | Partly fixed. Dollars use one rule: cents from one dollar up ("$4.50"), two significant digits below ("$0.00040"). The engine table column is "Request dollars (R2 prices)". Not changed: storage is priced per GB-month because that is the provider's billing unit; the text now says so. |
| L6 | Wrapped cells and headers in benchmark tables at 1366. | Partly fixed. Numeric cells no longer wrap. Some headers of the nine-column engine table still wrap to two lines. |
| L7 | Mobile band labels drop the partition key and file count. | Partly fixed. The file count is back as a bare number. The key is still dropped for width; the full name is in the label's title and in the totals panel. |
| L8 | Sparkline has no zero baseline label. | Fixed ("baseline: 0 files"). |
| L9 | Loading states are one line and the strip height jumps. | Partly fixed. The strip shows its five tiles with "loading" while the summary loads, so its height is stable. The view loading panels are unchanged. |
| L10 | Error and empty cards offer no next action; selector populated when no scenario exists. | Fixed. Error cards have "Try again", which fetches the evidence again. The selector is disabled and reads "none available" when nothing is listed. Empty cards already name the command that generates the file. |
| L11 | Rejected report: unclear which data the other tabs show. | Fixed. The card says nothing was loaded and that the summary and the other tabs still show the published evidence. |
| L12 | Empty space under the what-if sliders. | Fixed. The two-bases comparison sits there. |
| L13 | "What the reader saw" repeats other columns. | Fixed. The cell now reads, for example, "reappears after its delete"; the step numbers stay in their own columns. |
| L14 | Legend marker for failed or crashed is a square while lane markers are circles. | Not changed, explained. Failed steps are drawn as squares in the lanes too, so shape and color both separate them from refusals; the sample playbacks contain no failed step. The legend entry now says "drawn as a square". |

## Also done

Per-file details in the time-lapse were reachable by pointer only. The totals panel now has a
"Files in <partition>" disclosure with a table of every file of the highlighted partition at
the current frame (id, size, rows, share removed by deletes, delete files). It is reachable by
keyboard and by screen readers.
