# Status

Updated at each gate run. Every number here comes from a command in this repository.

## Phase

Phase 0 (contracts) complete. Phase 1 workstreams not yet integrated.

## Gates

| Gate | Result | Notes |
|---|---|---|
| `make check-fast` | pass | Phase 0 skeleton: Python coverage 99 percent, TypeScript coverage 100 percent, duplication 0 percent |
| `make check` | not run | harness, mutants and engine smoke do not exist yet |
| `make full` | not run | |

## Spikes

| Spike | Result | ADR |
|---|---|---|
| S1 committer through SqlCatalog and REST | works for format v2; v3 manifests cannot be written | 0001, 0005 |
| S2 DuckDB row-level writes through Lakekeeper and versitygw | works on DuckDB 2.0.1, v2 and v3 | 0003 |
| S3 third-party engines | Zamboni 0.8.1 and PyIceberg 0.12.0 installed; iceberg-go and Spark are P1 | 0004 |

## Missed targets

None measured yet.

## Not under the harness

Filled in during integration.

## Unexercised

- `.github/workflows/`: not written yet.
- Live R2: not attempted.
