# 0003: Engine tier runs DuckDB 2.0.1 against Lakekeeper and versitygw

Status: accepted

## Context

Spike S2 asked whether DuckDB can run UPDATE, DELETE and MERGE INTO through a local REST
catalog and S3 endpoint, producing positional delete files on v2 tables and deletion vectors on
v3 tables.

Measured on 2026-12-04 with DuckDB 2.0.1 (iceberg extension f979b5b28a), Lakekeeper 0.15.1 on
PostgreSQL 19.0 (conda-forge, user-local), versitygw 1.11.0 (POSIX backend):

- CREATE TABLE with `format-version` 2 and 3, INSERT, UPDATE, DELETE and MERGE INTO all commit.
- v2: the three row-level operations produced 3 `POSITION_DELETES` parquet files.
- v3: they produced puffin deletion vectors (2 live after merging, 3 puffin files written).
- Per-commit latency on localhost: 115 to 280 ms.
- PyIceberg 0.12.0 reads both tables back with the same 990 rows.
- The warehouse uses static S3 credentials (`sts-enabled` false, remote signing off), so each
  client is configured with the endpoint and keys directly.

## Decision

DuckDB writers stay P0 in the engine tier on DuckDB 2.0.1. No fallback to 1.5.6 is needed.
The stack is PostgreSQL (user-local), Lakekeeper (release binary, checksum in
`tools/checksums.txt`) and versitygw (`go install` at v1.11.0).

## Rejected alternatives

- `moto[server]` as the S3 endpoint: kept only as the documented fallback; versitygw works.
- Docker images: not available on this machine and not allowed by the run rules.
- PostgreSQL 15 from Ubuntu packages: needs root. conda-forge currently ships 19.0, which
  Lakekeeper 0.15.1 migrated and served on without errors.

## Consequences

The engine tier needs three local services. `tidewater stack up` manages them; tests that need
them carry the `engine_tier` marker and are skipped when the binaries are absent.
