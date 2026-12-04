# 0004: Which third-party engines are driven, and how

Status: accepted

## Context

Spike S3 asked which maintenance engines can be installed here without root and pointed at the
local stack.

Measured on 2026-12-04:

| Engine | Version | Install | Catalogs usable here |
|---|---|---|---|
| Zamboni (`iceberg-zamboni`) | 0.8.1 | dedicated venv in `~/.local/opt/zamboni-venv` | REST (`--uri`, `--warehouse`, `--s3-endpoint`), local SQL warehouse (`--local-warehouse`) |
| PyIceberg | 0.12.0 | project venv | SqlCatalog, REST |
| iceberg-go CLI | 0.8.0 is the latest release tag | `go install`, attempted in Phase 1 | REST |
| Spark 4.0.x with Iceberg runtime | not installed in Phase 0 | JDK and Spark tarballs, P1 | REST, JDBC |

`zamboni engines` documents that its local engine refuses tables with equality deletes and
drops only whole dangling delete manifests. These are documented limits, reported as
"unsupported (documented)" and never as findings.

PyIceberg 0.12.0 exposes snapshot expiry (metadata only) in `table.maintenance`. It has no
compaction API; the stock PyIceberg adapter therefore maps "compact" to the documented user
recipe `table.overwrite(table.scan().to_arrow())` and reports the other operations it lacks as
unsupported.

## Decision

P0 adapters: tidewater, zamboni, pyiceberg. P1 adapters: iceberg-go, spark. Each third-party
engine runs as a subprocess in its own environment with a scrubbed environment and a timeout.

## Rejected alternatives

- Importing Zamboni into the harness process: couples its dependency pins to ours and removes
  the process boundary the threat model relies on.

## Consequences

The plan text names iceberg-go 0.6; the current release is 0.8.0 and that is what gets tested.

## Update, Phase 1

The iceberg-go 0.8.0 CLI was installed and does expose compaction, snapshot expiry and orphan
cleanup against a REST catalog. An adapter exists; see ADR 0045. Spark remains not installed.
