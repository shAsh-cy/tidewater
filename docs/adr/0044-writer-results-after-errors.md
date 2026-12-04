# 0044: What a writer reports after an error

Status: accepted

## Context

A `Writer` must say whether its change is in the table. With faults in the catalog path
(ADR 0041) the client's exception is not a reliable answer. Measured with the local stack:

- PyIceberg append, commit answered 503: `ServiceUnavailableError`, the commit was applied.
- PyIceberg append, connection dropped: `requests` `ConnectionError`, applied.
- PyIceberg append, 409: retried by the client, succeeded.
- DuckDB INSERT, commit answered 503: `TransactionException`, applied.
- DuckDB on 409: issues multi-object deletes for its files, rewrites manifest and manifest
  list, retries and succeeds.
- A DuckDB DELETE that matches no row creates no snapshot.
- Observed once: the same DuckDB connection, used again after a commit that failed with
  503, wrote files for an INSERT into another table, deleted them, failed with a 404 on
  its own manifest list, and left that table pointing at a manifest list that no longer
  existed.

## Decision

Both writers decide from the catalog, not from the exception:

- Before a write the current snapshot id is read; after it, the table is loaded again.
- A new current snapshot and no error: `committed` with that snapshot id.
- A new current snapshot and an error: `committed`, with a reason starting `ambiguous:`
  followed by the error type and message.
- No new snapshot and an error: not committed, reason is the error.
- No new snapshot and no error: not committed, reason `no new snapshot`.

`DuckDBWriter` closes and reopens its connection after any DuckDB error. A delete mode the
writer cannot produce on the table's format version (for DuckDB: equality deletes, position
delete files on v3, deletion vectors on v2) returns an uncommitted result with the reason,
without touching the table.

## Rejected alternatives

- Trusting the exception: reports applied commits as failures.
- Retrying inside the writer: hides the ambiguity the harness wants to show, and can apply
  a change twice.
- Keeping the DuckDB connection: cheaper, but the one observation above damaged a table.

## Consequences

- The snapshot comparison assumes one writer per table at a time in a scenario step. With
  concurrent writers a foreign snapshot could be mistaken for the writer's own; scenarios
  that interleave writers check row contents as well.
- Reopening a connection costs an extension load and an ATTACH per error.
- `written_paths` is left empty by both writers; the proxy records hold the paths.
- The DuckDB observation is recorded as an observation only. It needs three clean
  reproductions before it is reported as a finding about DuckDB.
