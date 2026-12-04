# 0010: FileIO bridge through `py-io-impl`, with the store carried in catalog properties

Status: accepted

## Context

Every byte Tidewater moves must go through an `ObjectStore`, so that the counting, fault and
virtual clock decorators see the catalog's metadata writes as well as Tidewater's own. PyIceberg
0.12.0 picks its `FileIO` in `pyiceberg.io.load_file_io`. Reading the source and running a
SqlCatalog against a wrapped store showed:

- `SqlCatalog` calls the module-level `load_file_io` directly in `create_table`,
  `register_table` and `commit_table`, and `Table` objects call it again for scans. Overriding
  `Catalog._load_file_io` in a subclass therefore covers only some call sites.
- `load_file_io` honours the property `py-io-impl`: it imports the named class and calls it
  with the catalog properties. The properties dict is passed by reference and is not
  serialized on that path, so a non-string value survives.

## Decision

`compat.sql_catalog` creates the catalog with two extra properties: `py-io-impl` set to
`tidewater.iceberg.compat.CatalogStoreFileIO`, and `tidewater.object-store` set to the
`ObjectStore` instance itself. `CatalogStoreFileIO` is a `StoreFileIO` whose constructor takes
the store out of the properties. `tidewater.store.fileio.StoreFileIO` holds the bridge proper:
ranged reads with read-ahead for input, one `put` on close for output.

A probe in `compat.run_probes` creates a table through such a catalog on an in-memory store and
fails when any metadata write bypasses the store.

## Rejected alternatives

- Subclass `SqlCatalog` and override `_load_file_io`: misses the call sites that use the
  module-level function (found by reading the PyIceberg source; not run as an experiment).
- Monkeypatch `pyiceberg.io.load_file_io`: process-wide mutable state, and it would change
  behavior for unrelated catalogs in the same process.
- A registry mapping a string key to a store: module-level mutable state, which the project
  standards forbid.
- Wrap an fsspec filesystem around the store and use `FsspecFileIO`: a second adapter layer
  with its own caching, and S3 conditional writes would be out of Tidewater's control.

## Consequences

One class covers create, load, commit and scan for the SQL catalog. The catalog properties now
hold an object that cannot be serialized; code that copies properties into a config file or a
REST request must drop `tidewater.object-store`. A REST catalog writes metadata on the server,
so the bridge covers only the client's reads there. Revisit on every PyIceberg upgrade: the
probe names the dependency.
