# 0008: A finding in a third-party engine does not fail `make full`

Status: accepted

## Context

`tidewater check --tier engine` exits 10 when any cell of the matrix is a finding. The
`engines` target of `make full` runs it over every installed engine. The published matrix has
a finding in a third-party engine, so `make full` could not pass for a reason that is not a
defect of this repository, and nothing after `engines` ran.

## Decision

- `tidewater check` keeps its default: any finding exits 10. A user who checks one engine
  gets a non-zero exit when it violates an invariant.
- A flag, `--gate-reference-only`, exits 10 only for a finding in the reference engine. The
  `engines` target uses it. Findings in other engines are still printed and published in
  `evidence/matrix.json`.

## Rejected alternatives

- Ignoring the exit code in the Makefile: a finding in the reference engine would pass.
- Excluding the engine with the finding from the target: the matrix would lose its row.

## Consequences

- `make full` passing says nothing about third-party engines. `docs/FINDINGS.md` and the
  matrix do.
