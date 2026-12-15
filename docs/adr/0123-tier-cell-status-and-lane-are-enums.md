# 0123: Tier, cell status and lane are enums; the outcome of a step stays a word

Status: accepted

## Context

docs/reviews/final-solid.md L3: states travelled through the harness as bare strings.
`tier: str` was checked at run time in `harness/check.py`; the status of a matrix cell and
the lane of a timeline step were module constants (`STATUS_PASS`, `LANE_WRITER`) typed as
`str`, so a function taking a status accepted any text.

## Decision

- `harness.documents.Tier` (`model`, `engine`), `harness.documents.CellStatus` (the six
  statuses of the report schema) and `harness.timeline.Lane` (`writer`, `maintainer`,
  `storage`) are `StrEnum`s. The constants are gone; parameters and fields are typed with
  the enum.
- A `StrEnum` member is a `str` with the same value, hash and JSON form, so every published
  document is byte-identical. `tests/harness/test_date_shift.py` and the document tests
  compare them.
- `run_check` no longer checks its tier at run time: mypy refuses anything but a `Tier`.
  The command line still restricts `--tier` to the two values through argparse, with the
  same error text. The test that passed the string `cloud` to `run_check` now asserts that
  `Tier("cloud")` is refused.

## Rejected alternatives

- An enum for the outcome of a step. It is either the value of a `core.outcome.OutcomeKind`
  or one of the harness's own words (`ok`, `skipped`, `crashed`), and it is
  published as written. One enum for both would repeat `OutcomeKind`; two would make every
  step handler return a union. Left as it is and listed in `docs/STATUS.md`.
- Enums for `via`, `relation` and `variant` in `harness/ops.py`. They are the arguments of
  scripted operations, written as keywords in several hundred calls and stored in repro
  files as text.
- A declared "lists snapshots" capability. It needs a new member of the `MaintenanceEngine`
  protocol in `core`; listed in `docs/STATUS.md`.

## Consequences

- `repr` of a tier, status or lane is no longer the bare string. Nothing publishes a repr;
  messages format them with `str`, which gives the value.
