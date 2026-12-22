# 0043: PyIceberg maintenance as a recipe run in its own environment

Status: accepted

## Context

PyIceberg has no maintenance command line. What a user can do with version 0.12.0 is a
short script, and that script is what should be measured. Inspecting 0.12.0:

- There is no compaction call. The documented way to rewrite a table is
  `table.overwrite(table.scan().to_arrow())`.
- `table.maintenance.expire_snapshots()` offers `by_id`, `by_ids` and `older_than(datetime)`.
  There is no "retain last N", and it changes metadata only; no files are deleted.
- There is no orphan file removal and no dangling delete removal.

Tidewater itself imports PyIceberg, so running the recipe in the same interpreter would
measure Tidewater's process, not a user's.

## Decision

`PyIcebergEngine` runs `pyiceberg_driver.py` as a subprocess of a dedicated virtual
environment (`~/.local/opt/pyiceberg-venv` by default, created by `ensure_environment`
with `pyiceberg[pyarrow,pyiceberg-core]==0.12.0`). The request goes in as JSON on stdin,
one JSON line comes back. The subprocess gets a scrubbed environment, a sandbox working
directory and a timeout, like any other black box.

- `compact`: the overwrite recipe. `committed` with the new snapshot ids, or
  `nothing-to-do` when no snapshot appeared.
- `expire`: `expire_snapshots().older_than(cutoff)`. `retain_last` is ignored and the
  reason says so. The reason also says that no files were deleted.
- `orphans`, `dangling`: `unsupported`, answered without starting the subprocess.
- `CommitFailedException` maps to `conflict`. `ValidationException` maps to `validation` only
  when its text begins like one of the five with which PyIceberg 0.12.0 refuses a commit because
  of a conflicting change (`ANOTHER_CHANGE` in the driver). Its other texts
  do not name a conflicting change.
- Those and every other exception map to `failed` with the exception type and message.

## Rejected alternatives

- Running the recipe in-process: shares caches, connection pools and the meter's process
  with the harness.
- Writing a real bin-packing compaction on PyIceberg's API: that would be a new engine
  written by this project, not a measurement of PyIceberg.
- Emulating `retain_last` by listing snapshots and expiring by id: also a new engine.

## Consequences

- The recipe reads the whole table into memory. It is only usable on small tables, which
  is itself a result worth showing.
- Measured in the engine-tier test on a v2 table with six data files and three position
  delete files: after the recipe the table had one data file and the same rows, and the
  three position delete files were still listed as live. The recipe does not clean them
  up.
- The environment must exist. The engine-tier test skips when it does not; creating it
  needs network access once.
