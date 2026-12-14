# 0009: Import contracts match the stated dependency direction

Status: accepted

## Context

The final audit (docs/reviews/final-solid.md, M2) probed the import-linter contracts and found
rules that the documents state but no gate enforced: `engine` and `store` could import
`report`, `core` could import I/O modules, a PyIceberg private name could be imported outside
`iceberg/compat.py`, and `bench` was outside the checked packages.

It also found two departures from the direction written in the build plan ("nothing depends
on harness and adapters"): `cli` imports `harness`, and `harness` imports `adapters`.

## Decision

- `report` is a forbidden import for `core`, `store`, `iceberg`, `engine` and `meter`.
- A contract forbids `core` from importing `os`, `pathlib`, `subprocess`, `socket`, `http`,
  `urllib`, `sqlite3`, `shutil`, `tempfile`, `boto3`, `botocore`, `duckdb`, `requests` and
  `sqlalchemy`. External packages are now part of the import graph.
- `bench` is a second root package. `tidewater` may not import it.
- `tools/check_private_imports.py` fails `make lint` when a name with a leading underscore is
  imported from `pyiceberg` anywhere but `src/tidewater/iceberg/compat.py`.
- `cli` may import `harness`, and `harness` may import `adapters`. `tidewater check` is a
  command, so the command layer has to reach the harness, and the harness drives third-party
  engines through the adapters. The layers contract keeps that order (cli, harness, adapters)
  and forbids the reverse. Nothing below `adapters` may import either.

## Consequences

Seven contracts and one script hold the direction. The private-import script looks at import
statements only: attribute access to a private name on a public PyIceberg object is not
caught by it and stays a matter for review and for the probes in `compat.py`.
