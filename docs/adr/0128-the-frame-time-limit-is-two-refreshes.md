# 0128: The frame time limit is two refreshes of the display

Status: accepted

## Context

The time-lapse had a limit of 33 ms for the 95th percentile of its frame times, with the processor
slowed down four times. On a 60 Hz display frame times come in steps of 16.7 ms: a frame that
misses one refresh takes 33.3 ms. The limit could not be met exactly, and the test compared whole
milliseconds to get around that.

## Decision

- The limit is two refreshes, 33.4 ms. The target is one refresh, 16.7 ms. The test prints the value
  and fails above the limit (`web/e2e/landing-budgets.spec.ts`).
- `/?fps` shows the median and the 95th percentile of the last 60 frames in a corner of the landing
  page, so that the time can be read on a real graphics processor.

## Rejected alternatives

- Failing above one refresh: the machine is shared with other builds, and one late frame in twenty
  would fail the gate.

## Consequences

- The time-lapse of the explorer keeps its own test with the old comparison until it is rebuilt.
- A display with another refresh rate has other steps. The limit is stated for 60 Hz.
