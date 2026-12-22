# 0128: The frame time limit is two refreshes of the display

Status: accepted

## Context

The time-lapse had a limit of 33 ms for the 95th percentile of its frame times, with the processor
slowed down four times. On a 60 Hz display frame times come in steps of 16.7 ms: a frame that
misses one refresh takes 33.3 ms. The limit could not be met exactly, and the test compared whole
milliseconds to get around that.

The time between two frames also counts the time in which other programs had the processor. With a
load of 28 on six cores a page that only copies one image per frame has a 95th percentile of 50 ms,
so no page could pass there.

## Decision

- The limit is two refreshes, 33.4 ms. The target is one refresh, 16.7 ms. The test prints the value
  for both time-lapses and fails above the limit (`web/e2e/frame-times.spec.ts`). It runs only on
  request, on a quiet machine: `TIDEWATER_FRAME_TIMES=1 npx playwright test --project=frame-times`.
- The gate measures the processor time that the thread of the page spends on a frame of the
  time-lapse on the landing page, from the thread clock of the browser. The limit is 3 ms, which is
  twice what a frame needed when the test was written, and four times slower still fits into one
  refresh. A second test adds 8 ms to every drawing and expects the measurement to exceed the limit
  (`web/e2e/landing-budgets.spec.ts`).
- The budgets run after the tests of the pages. A test of a page never waits for a measurement of the
  machine.
- `/?fps` shows the median and the 95th percentile of the last 60 frames in a corner of the landing
  page, so that the time can be read on a real graphics processor.

## Rejected alternatives

- Frame times in the gate: the result says how busy the machine is.
- A higher limit in the gate: it would hide a page that has become slower.

## Consequences

- The time-lapse of the explorer is measured in the gate like the one of the landing page.
- A pass of the gate does not say that the limit of 33.4 ms is met. That takes the run on request.
- **The limit is not met on the development machine so far.** With a load of 31 to 34 on six cores and
  no graphics processor the 95th percentile was 83.4 ms on the landing page and 66.7 ms in the
  explorer, with medians of 16.7 to 16.8 ms. It stays open until a quiet machine shows it.
- The thread time leaves out the work of the graphics process.
- A display with another refresh rate has other steps. The limit is stated for 60 Hz.
