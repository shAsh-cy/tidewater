# 0063: Web changes after UI review round 1

Status: accepted

## Context

The first UI review (docs/reviews/ui-round-1.md) read the 180 screenshots and found three
high and eleven medium problems. Four of the fixes change a decision of ADR 0060 or add a
mechanism a reviewer would question, so they are recorded here. Contrast figures below are
WCAG contrast ratios computed by `contrast()` in `web/src/design/tokens.ts`, the same function
the unit test uses.

- Partitions that are not highlighted were drawn at 38 percent opacity. Blended with the band
  track, the result matched no legend swatch, changed the lightness order between themes and
  fell below 3:1 in several cases.
- With three partitions the equal-height bands were 85 to 130 px tall and the legend left the
  first screen at 1366x768.
- The playback lanes were an SVG at a fixed 40 px per step inside a scrolling box. At 390 px
  six of eleven steps were visible and nothing said so.
- Tables stacked into one card per row with every column on its own line. The injected-bug
  view was about 7400 px tall at 390 px.

## Decision

- Muted fills are four palette tokens per theme (`sizeTinyMuted` to `sizeOverMuted`), not
  opacity. They are desaturated versions of the four size classes with the same lightness
  order. Lowest contrast against the band track: light 3.23 (highlighted set 3.37), dark 3.83
  (highlighted set 4.62). The unit test checks every fill against the track and the legend
  surface at 3:1, the order within each set, and the delete hatch on every fill. The legend
  shows both sets.
- A frame's changed partitions are computed in the page by comparing each partition's file
  tuples with the previous frame, and marked by a bar in an 8 px gutter left of the band. The
  pinned highlight is a separate thing and keeps its outline.
- Bands are at most 48 px tall. The picture's CSS height is the smaller of the viewport-based
  height and the height of its bands at 48 px, selected by a `data-bands` attribute (1 to 11;
  twelve or more bands always fill the viewport-based height).
- The lanes are HTML: one button per step, holding one cell per lane and the step number. The
  columns share the width equally with a 20 px minimum, so eleven steps fit a 390 px screen;
  longer playbacks scroll, with an edge shadow and a line of text saying so, and the selected
  step is scrolled into view. Each step is now reachable by keyboard.
- On narrow screens the row header is the card title, and columns marked `detail` are hidden
  until the card's "All values" checkbox is ticked. The rule is CSS only
  (`tr:not(:has(input:checked)) > .tw-table__detail`), so no component state is involved.
- The what-if panel keeps estimating the input file count from measured Class B requests,
  because the report schema does not carry it (the request to add it was declined). The panel
  says so next to the number, and shows the report's payback and the model's payback side by
  side with one paragraph on what each counts.
- Opening a matrix cell moves focus to the playback panel and scrolls it into view.

## Rejected alternatives

- One opacity step with the legend drawn at the same opacity: the blended colors still depend
  on the track color, so the two themes cannot both keep 3:1 for the lightest class.
- Scaling the lane SVG to the width: at 390 px the markers shrink to 8 px and the step
  numbers to 7 px.
- A `details` element per table row for the folded columns: a `details` element cannot wrap
  table cells without breaking the table for assistive technology on the wide layout.
- React state for the folded rows: the project keeps state in the external store, and
  per-row disclosure state there would be noise for a pure presentation concern.
- Following the changed partition with the highlight automatically: the highlight is the
  user's pin, and moving it on every frame would undo their choice.

## Consequences

- `:has()` is required for the folded cards. Browsers without it show only the primary
  columns on narrow screens and all columns on wide ones.
- The first frame marks every partition that holds a file as changed, which is true but
  uninformative.
- The muted set is eight more palette values to keep in order; the unit test fails if a
  future palette change breaks the order or the 3:1 floor.
- If the schema later carries `data_files_before` and `data_files_after` per operation, the
  estimate in `baselineFrom` and its wording should be replaced by the recorded count.
