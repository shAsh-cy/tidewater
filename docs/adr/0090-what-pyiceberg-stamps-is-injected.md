# 0090: What PyIceberg stamps and draws is injected

Status: accepted

## Context

The model tier runs on a virtual clock and seeded identifiers so that a run is a function
of its seed. PyIceberg, which the SQL catalog and two writer paths go through, takes some
values on its own:

| Value | Where PyIceberg takes it | Who triggered it in the model tier |
|---|---|---|
| `timestamp-ms` of a snapshot | `time.time()`, default of the `Snapshot` model | the `hostile` operation and appends "via pyiceberg", both built by PyIceberg's snapshot producer |
| `last-updated-ms` | `datetime.now()` in `update_table_metadata` when no update set it; default of new metadata | every commit that adds no snapshot: tag, branch, move and drop of a ref, rollback, expiry, property changes; table creation |
| snapshot log entry time | `last-updated-ms` of the same commit | a change of `main` that adds no snapshot (rollback) |
| snapshot id | `uuid4`, in `TableMetadata.new_snapshot_id` | the snapshot producer |
| names of manifests, manifest list and data files | `uuid4` commit UUID of the snapshot producer | the snapshot producer |
| name of each metadata file | `uuid4` in the location provider | every commit and table creation |
| table UUID | `uuid4` in `new_table_metadata` | table creation |
| Avro sync marker of manifests | `os.urandom` in `AvroOutputFile` | the snapshot producer |

The first row made results depend on the date of the run. A snapshot written by `hostile`
carried the real time. The virtual clock starts on 2026-12-04; once the real date was more
than five days later, the expiry that follows `hostile` after `advance(5 days)` saw the
snapshot as lying in the future and kept it, so the misleading path was never offered for
deletion. One test failed from then on, and the detections of the mutants that rest on
`hostile` could not have occurred on a later date. Appends "via pyiceberg" put the real time
on `main`; every later snapshot is stamped after its parent, so the whole history looked
younger than it was until the virtual clock passed the real date, and an expiry by age had
less or nothing to remove.

## Decision

Every row but the last comes from the injected `Clock` and `IdSource`. All of it lives in
`iceberg/compat.py`, the one module that touches PyIceberg internals, with the probe
`injected-catalog`.

- `compat.sql_catalog(..., clock, ids)` returns a `SqlCatalog` subclass. Its staging step
  (`_update_and_stage_table`, the single place every commit passes) gives a snapshot that
  was built without a time the clock's time, kept later than its parent's as the project's
  committer does; replaces `last-updated-ms` and a new snapshot log entry that PyIceberg
  stamped with the clock's time; and names the metadata file with a UUID from `ids`. A
  snapshot whose builder gave it a time is left alone, so a maintainer with a skewed clock
  still writes its skewed time. Whether a time was given is read from the model's
  `model_fields_set`; the probe checks that this still tells the two apart.
- `create_table` goes through a create transaction, so the first metadata file takes the
  same path, and the table UUID is drawn from `ids` before the transaction starts.
- `compat.pyiceberg_fast_append` runs PyIceberg's snapshot producer with a snapshot id and
  a commit UUID drawn from the caller's `IdSource`. The test writer uses it for both of its
  PyIceberg paths.
- The model tier opens its catalog with the world's clock and with ids seeded from the
  world's seed.

Without `clock` and `ids` the catalog behaves as before; the command line and the engine
tier use the real clock and real identifiers on purpose.

## Not injected

The Avro sync marker of the manifest and the manifest list that PyIceberg's snapshot
producer writes: 16 bytes from `os.urandom`, drawn in the constructor of `AvroOutputFile`,
which the producer reaches through `write_manifest` and `write_manifest_list` with no
parameter for it. Injecting it would mean replacing the producer's commit method. The
marker is not a time, is never read as data, and changes neither the name nor the length
nor the decoded content of the file. The byte comparison in
`tests/harness/test_virtual_time.py` blanks it and nothing else. The project's own manifest
writers already derive the marker from the file location.

File modification times of the local store are real, but the model tier never sees them:
`VirtualClockStore` records the clock's time at every `put` and reports that.

## Consequences

- Two runs of one script in one directory write the same object names with the same bytes
  (but for the marker above), at any date.
- ADR 0030 said the PyIceberg append path loses byte-for-byte determinism of names. It no
  longer does.
- The line in docs/RETRO.md about `metadata.json` named with `uuid4` describes the state
  before this decision.
- Tests of the engine and of the catalog layer open their catalog with the test clock, so
  `last-updated-ms` in their tables is virtual too.
