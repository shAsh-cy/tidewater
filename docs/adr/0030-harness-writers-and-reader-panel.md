# 0030: Harness writers are deterministic; the PyIceberg append path is opt-in

Status: accepted

## Context

The harness must replay a failing interleaving exactly: the same seed has to give the same
file names, the same snapshot ids and the same verdict in a fresh directory. The plan also
asks that the harness writer be PyIceberg, so that the files under test are written by a
second implementation and not only by our own code.

Measured against PyIceberg 0.12.0 in this repository:

- `Table.append` picks a random UUID for data file names and a random snapshot id. Two runs
  with the same input give different names and ids. There is no supported way to inject
  either.
- `Table.delete` and `Table.overwrite` write copy-on-write files or position deletes chosen
  by PyIceberg; it cannot write equality deletes at all.
- Reading a snapshot with equality deletes raises
  `ValueError("PyIceberg does not yet support equality deletes ...")`.
- DuckDB 1.4 with the iceberg extension reads position and equality deletes through
  `iceberg_scan(metadata_path, snapshot_from_id => N)`.

## Decision

`harness/testwriter.py` writes through `tidewater.iceberg` (`write_data_file`,
`write_position_delete_file`, `write_equality_delete_file`, `Committer`) with names and ids
drawn from the injected `IdSource`. This is the default for every operation.

An append may instead be routed through PyIceberg's own `Table.append` (`via="pyiceberg"`
on the operation). The seeded scheduler does this for a configurable share of appends,
zero by default; the state machine and the soak turn it on. The model adopts whatever
snapshot id PyIceberg chose, so checks are unaffected; only byte-for-byte determinism of
names is lost for runs that use it, which is why determinism tests leave it off.

The reader panel is three independent readers: PyIceberg (`StaticTable` over the store),
DuckDB (`iceberg_scan` on the metadata file) and the harness's own reference reader
(ADR 0031). A reader that cannot read a state (PyIceberg with equality deletes) is recorded
as unsupported for that snapshot and is not a failure. At least two readers must have read
every checked snapshot; fewer is an environment problem, not a pass.

## Rejected alternatives

- PyIceberg as the only writer: no equality deletes, no control over file layout, and no
  determinism. The race scenarios need all three.
- Patching PyIceberg's UUID and snapshot id generation: it would test a PyIceberg that no
  user runs.
- Two readers only (PyIceberg and DuckDB): with equality deletes present only DuckDB could
  read, and a single reader cannot be cross-checked.

## Consequences

Files written by the default path come from the same low-level writer the engines may use,
so a bug in `tidewater.iceberg.datafile` could hide from the default path. The PyIceberg
append path and the two external readers are the guard against that. When the adapters
package lands, its readers replace the two in `harness/readers.py`.

## Update: the PyIceberg append path is deterministic too

The snapshot id, the file names and the snapshot time of an append through PyIceberg are
now drawn from the writer's `IdSource` and the world's clock (ADR 0090). What this record
says above about lost determinism of names no longer holds; the path stays opt-in because
it is a second implementation of a writer, not because of its names.
