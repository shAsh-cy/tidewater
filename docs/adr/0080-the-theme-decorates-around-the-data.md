# 0080: The theme decorates around the data

Status: accepted

## Context

The web app gets a Tidewater theme: water, tides, shoreline (`docs/design/THEME.md`). The page
is an evidence page. Every mark on it either states a measured number or must not look as if it
did. A theme adds color, motion and drawn shapes, and each of those can turn into a second,
unintended encoding. This record lists the choices a reviewer would question.

## Decision

- **Table health has one definition.** The tide gauge shows the share of data bytes that sit in
  files of the size class "1/2 to 1.5 times target", the class the legend already draws.
  `wellSizedShare` in `web/src/hero/scale.ts` computes it from the files of a frame, the
  selectors `heroHealth` and `finalHealth` read it, and the text beside the glass states the
  range with the target size. It is a share of bytes, so a table of many small files and one
  large one reads as what it costs to scan.
- **Counts beside the picture come from the picture.** "Data files" and "Data size" in the side
  panel and in the label of the canvas are counted from the files the frame draws. The frame's
  `totals.bytes` is larger than the drawn data files once delete files exist (22 of 26 frames
  of the published merge-pressure scenario), and the label says "data size".
- **The size scale runs the same way in both themes.** Foam (palest, least color) for the
  smallest class to deep water for the largest, each class darker than the one before in light
  and in dark. The earlier dark theme ordered the classes by contrast against the track, which
  reversed the reading between themes.
- **Delete burden stays a share of area.** The diagonal hatch becomes sediment: a full-strength
  line at the top of the share (the quantity) and quiet grains under it whose color is the fill
  moved toward the ink to a fixed contrast, 1.7:1 on the highlighted band and 1.35:1 on muted
  bands. A fixed contrast, not a fixed color, keeps the texture equally quiet on all eight fills.
- **Status colors are checked under simulated color vision deficiency.** Pass, finding,
  unsupported and not run differ by at least 8 (OKLab distance times 100) under simulated
  deuteranopia and protanopia and by 12 for full color vision, in both themes. The check is
  `web/scripts/check-contrast.ts`, run by the unit tests. Each status keeps its icon and label.
- **Motion never touches a data mark.** One ripple primitive (a ring outline, 450 ms) answers
  presses and marks a committed compaction during playback, in an overlay over the canvas.
  Looping decoration (the drifting wave of the strip; the gauge does not move) pauses while
  the tab is hidden, while it is out of view and while the time-lapse plays. With the loops
  running during playback the 95th-percentile frame time under 4x CPU throttling was 50 to 67
  ms; with them paused it is at the budget (see below).
- **A playback step runs at the start of an animation frame.** `frameAlignedTimers` in
  `web/src/hero/Player.ts` moves the tick of the 600 ms timer to the next animation frame, so
  the store update, the React commit and the canvas draw share one frame. At most one tick
  waits, so a tab that was hidden does not run a burst of steps.
- **The ripple and the loop guard live outside React.** They are installed once from
  `app/bootstrap.ts` on the document, like the drop target. No component holds state for them.
- **The frame-time budget is compared in whole milliseconds.** The budget is 33 ms at the 95th
  percentile. A frame that misses one refresh of a 60 Hz display measures 33.3 ms, so the test
  rounds the measured percentile before comparing. The printed line gives the unrounded value
  and the share of frames longer than two refreshes.
- **One display face, self-hosted.** Instrument Serif (SIL Open Font License 1.1) for the
  wordmark and view titles, fetched by CSS with `font-display: swap`. The favicon is the mark
  written as a data URL from the same path data, so there is one definition of the mark and no
  extra request. `img-src` of the Content Security Policy already allows `data:`.

## Rejected alternatives

- A wave-shaped top edge on the bands of the time-lapse, or water that rises in a band. Both
  bend a data mark; the area of a rectangle is the number.
- Table health as the share of files (not bytes) at the target size. Twenty tiny files and one
  huge one would read as 5 percent or 95 percent depending on which was well-sized, unrelated to
  the bytes a query reads.
- Animating the gauge level between frames. The level would show values no frame has.
- A looping wave behind the canvas during playback. It costs main-thread time in every frame
  that the step of the time-lapse also needs.
- An icon font or a raster logo. Either adds a request and a second definition of the mark.
