# 0006: Toolchain pins that differ from "latest"

Status: accepted

## Context

- `typescript-eslint` 8.74.0 declares `typescript >=4.8.4 <6.1.0`. TypeScript 7.0.2 is the
  latest release and fails peer resolution.
- PyIceberg's partition transforms on Arrow data need the `pyiceberg-core` extra.
- conda-forge ships PostgreSQL 19.0; the plan asked for 15 or newer.

## Decision

- TypeScript 6.0.3, the newest release inside the supported range.
- `pyiceberg[sql-sqlite,pyarrow,pyiceberg-core]==0.12.0`.
- PostgreSQL 19.0 installed with micromamba into `~/.local/opt/postgres`.

## Rejected alternatives

- `--legacy-peer-deps` with TypeScript 7: lint results on an unsupported compiler are not
  evidence.

## Consequences

Revisit the TypeScript pin when `typescript-eslint` supports 7.
