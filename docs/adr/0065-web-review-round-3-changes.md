# 0065: Web changes after UI review round 3

Status: accepted

## Context

UI review round 3 (docs/reviews/ui-round-3.md) left one high and four medium findings, all on
the 390 px layout or on the scale of the time-lapse. In the same round the first real evidence
of the harness arrived on main, and the page as built was checked against it. Positions below
were measured in the browser tests at 390x844 with the sample fixtures.

- Before the change the first data of each view started at about y 700 (time-lapse), 920
  (matrix), 1060 (cost) and 990 (injected bugs). The evidence strip alone was about 300 px.
- The time-lapse had no scale. A file is a rectangle whose area is proportional to its bytes,
  so no single width is "128 MiB" unless the height is fixed.
- The harness writes its time-lapse files as `scenarios/tidewater-<scenario>.json`, while the
  page asked for `scenarios/<scenario>.json` as the plan states. With the real evidence
  the time-lapse showed its empty state.
- The real scenario files carry the simulated clock as an absolute time, so "Simulated time"
  read "20791 d 12 h".

## Decision

- Scale: a row above the bands holds a bracket as wide as one file of the target size drawn
  at full band height, labelled with the target size, and the bytes the full band width stands
  for. The legend says what the bracket means. When the full width is less than one target
  file, as in the real evidence so far, the row says that in words and draws no bracket.
- Phone layout, up to 520 px. The strip is one row per metric (label, value, source file); a
  unit that the label already names ("Seeds explored", "3,000 seeds") is left out of the row.
  Each view has a short introduction that replaces the full one at this width; exactly one of
  the two paragraphs is displayed. The your-report banner keeps the file name and "Not sent
  anywhere." and drops the longer sentences. Measured after the change: first data at y 550,
  752, 767 and 769 in ready state, and 641, 843, 858 and 860 in your-report mode. A browser
  test requires the first data of every view to start at least 40 px above the bottom of the
  first screen in ready state.
- Partition labels: the label column is as wide as its longest label (up to 58% of the
  picture on a phone, 34% on wider screens, never under 196 px there) and the count has a
  fixed width, so a name is not cut and no label moves when a count gains a digit.
- Matrix cells: the status and the tier sit in one wrapping box and the chevron in a fixed
  box beside it. Up to 760 px the pill may wrap its text.
- The page asks for `scenarios/<scenario>.json` first and, when that is absent, for
  `scenarios/tidewater-<scenario>.json`. The engine name is a constant in the controller.
- Simulated time is shown as time elapsed since the first frame, which is correct for both
  an absolute and a relative clock.
- Smaller changes: every hatch is one thin line in the hatch color that contrasts more with
  the fill; sliders are drawn by the page so the focus ring sits on the thumb; the dollar axis
  of the payback chart ends at 1, 2, 4 or 5 times a power of ten; a prediction error of 10% or
  more is set in bold and the caption says so.

## Rejected alternatives

- A byte total at the right end of each band: it gives numbers but still no way to read a
  file's size from its area, and eight more labels compete with the picture.
- Collapsing the strip behind a tap on a phone: the five numbers are the point of the strip.
- Clamping the introductions with a "more" control: at 44 px the control costs about as much
  height as the text it hides.
- Renaming or copying the evidence files: evidence is written by the harness only.
- Reading the scenario file name from the matrix cell's playback key: it happens to be the
  same string today, but nothing in the schema says so.

## Consequences

- A missing scenario costs two requests before the empty state shows.
- The file name prefix is a guess at the harness's convention until the plan or the harness
  is changed to agree. Whichever way it is settled, the fallback can then be removed.
- The 10% threshold for a large prediction error is a fixed number in the page, not a
  statistic of the data.
- Not addressed: the last matrix row still crosses 768 px in your-report mode at 1366 px,
  loading panels are still one line, and the lane columns of an 11-step playback are still
  about 25 px wide at 390 px.
