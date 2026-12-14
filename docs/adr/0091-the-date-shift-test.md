# 0091: The smoke set is run at two frozen dates

Status: accepted

## Context

A wall-clock value in a model-tier table (ADR 0090) went unnoticed for as long as the real
date stayed close to the start of the virtual clock. Nothing in the gate would have shown a
new leak of the same kind until the calendar moved far enough.

## Decision

`tests/harness/test_date_shift.py` runs the model-tier smoke set twice with `time-machine`,
the system clock frozen at 2001-01-01 and at 2041-06-15: every curated scenario and three
seeded schedules with faults on the reference engine, and one scenario on an engine with a
known defect so that a counterexample is found and minimized. Between the two dates these
must be equal:

- the verdict of every run and the exit codes;
- the canonical JSON (sorted keys, no whitespace) of the cells, the matrix document, every
  scenario time-lapse and every playback, byte for byte;
- every file of the reproduction directory of the minimized counterexample, byte for byte.

Both runs use the same directory, one after the other, so that paths in the evidence are
equal.

The smoke set alone would not have found the leak of ADR 0090: no curated scenario and no
seeded schedule of the smoke set lets PyIceberg build a snapshot. With the catalog opened
without the clock, the comparison above still passes. A second test in the same file
therefore runs, at both dates, three directed searches that use the `hostile` operation and
one schedule with 40 percent of its appends through PyIceberg, and compares operations,
steps, frames, violations and facts. It asserts that both kinds of operation occurred.

The test carries the markers `date_shift` and `slow`: the fast gate leaves it out, and
`make check` runs it by its marker. The dates lie on both sides of the virtual clock's
start, so a value read from the system clock is in the past in one run and in the future
in the other.

`tests/harness/test_virtual_time.py` is the fast counterpart: one script over every writer
path, checked time by time against the virtual clock, and one hostile script whose stored
objects are compared byte for byte between 2001 and 2100.

## Consequences

- A new wall-clock read that reaches a verdict, a counterexample or published evidence
  fails `make check` on any day, not only when the date has moved.
- Measured durations are not part of what is compared: the documents compared here hold
  none. Soak and mutant documents hold seconds and are not compared.
