# 0066: How the web page reads the fuller matrix and injected-bug documents

Status: accepted

## Context

The report schema gained cell statuses `observed` and `not_exercised`, the cell fields `subject`,
`missing` and `faults`, an engine `note`, six step operations, and for injected bugs `other`,
`other_fired`, `required`, per-search `results` and a `control` block. In the same pass three
review items were open: quality M5 (two definitions of prediction error), security L7 (the
Content Security Policy is a meta tag and cannot carry `frame-ancestors`; a valid report has no
bound on array length), and the low findings of UI review round 3.

Facts used below, read from the published files on main at the time of writing:

- `evidence/matrix.json`: 28 cells, of which 24 pass, 3 are not exercised and 1 is a finding.
- `evidence/mutants.json`: 28 rows, `required` is 0 or 1 per row.
- `evidence/scenarios/`: 7 files with a target of 196608 bytes. The largest partition is between
  0.52 and 1.40 times the target (101719 to 275507 bytes). In three files the target is larger
  than every partition.
- The largest published document holds fewer than 50000 JSON values.
- Python publishes prediction error as `100 * (predicted - measured) / measured`
  (`prediction_error` in `cost.json`). The page computed `(measured - predicted) / predicted`
  for each row, so a row and the medians above it disagreed in sign and in base.

## Decision

1. A status is counted on its own line. The matrix legend lists only the statuses present, each
   with its number of cells. `not_exercised` and `observed` have their own icon, cell style and
   wording ending in "Not a pass", and are never added to the passes. The page computes no pass
   total of its own; the evidence strip shows what `summary.json` publishes.
2. The outcome of an injected bug comes from `required`: detected when `detected` is above zero
   and at least `required`; left undetected by decision when `detected` is 0 and `required` is 0;
   otherwise a miss. For a document without `required` the earlier rule holds (a decision text
   on an undetected row makes it decided). Detected and other violations are two columns and
   no sum of them is shown anywhere.
3. Prediction error has one definition, `predictionError` in `web/src/format/format.ts`, with the
   formula and sign of the report. The medians shown are the published ones. A unit test
   recomputes the medians of the sample from its rows with that function and compares them to
   the published sample values.
4. The page declines to run when it is inside a frame (`window.top !== window.self`), because a
   meta policy cannot say `frame-ancestors`. A host that can send headers should still send
   `Content-Security-Policy: frame-ancestors 'none'`.
5. A dropped or fetched document is refused before schema validation when it holds a list of
   more than 100000 items or more than 3000000 values in total.
6. The full band width of the time-lapse stands for the largest partition, or for the target
   file size when the target is larger and at most twice the largest partition. With the
   published scenarios the bracket of one target-size file then always fits the band.
7. On a phone the matrix legend follows the cards. With six statuses and their counts it is
   about 100 px taller than before, and above the cards it pushed the first card below the
   first screen (y 946 of 844 in the browser test).

## Rejected alternatives

- Showing `not_exercised` with the pass icon in a muted colour: it reads as a pass at a glance.
- Deriving "by decision" from the presence of decision text when `required` exists: the document
  states the requirement, and a row can carry a decision text and still be required.
- Keeping the per-row error as it was and renaming it: two numbers called error with opposite
  signs on one page is the finding itself.
- Relying on the host for framing protection only: the repository has no host configuration, so
  nothing would enforce it for a plain static host.
- Bounds inside the JSON schema (`maxItems`): the schema belongs to the report workstream and the
  limit is about what a browser tab can render, not about what a report may be.
- Always scaling the band to the target: a target far above the data (the sample has 128 MiB
  against a few MiB) would draw every file as a sliver.
- Lane columns of 24 px in the playback: an 11-step run then overflows a 390 px screen by 13 px
  and the test that every step fits fails. The columns stay at 20 px minimum and the step
  numbers are set smaller on a phone.

## Consequences

- A document with a new status fails type checking in `STATUS_INFO` until it is given a label,
  tone and meaning, so it cannot appear unlabelled.
- A page embedded on purpose (for example in a documentation site) shows one line of text
  instead of the report. Revisit if such a use appears.
- The limits in decision 5 are far above the published documents. A soak or matrix document
  that grows past them needs the limits raised with a measurement of render time.
- In your-report mode at 1366x768 the last matrix row of the sample ends at y 878, below the
  fold (UI round 3 L1). The legend with counts made this worse and it is not fixed.
