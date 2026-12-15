# 0097: Model-tier locations name a fixed root, not the directory of the run

Status: accepted

## Context

A model-tier world kept its files in a directory it was given (a temporary directory when
the caller named none) and located its table at `file://<that directory>/warehouse/db/t`.
The directory was therefore written into every metadata file, manifest list and manifest.
A temporary directory has a random name and no fixed length, so:

- the size of every metadata file and manifest moved by a few bytes from run to run, and
  with it the published byte totals and the byte figure of "deleted N file(s), X bytes";
- reasons and error texts that quote a location carried the directory.

Two runs of `tidewater check --tier model --published-size --publish` on one tree did not
give the same scenario documents. This is the same class of leak as the wall clock (ADR
0090): a source of identity that was not injected. The date-shift test (ADR 0091) did not
see it, because both of its runs used one directory.

## Decision

Every location of a model-tier table starts with one fixed root:

    file:///tidewater/model/warehouse/db/t/...

`harness/placement.py` holds the root (`VIRTUAL_ROOT`), a `Placement` (the real directory
that stands behind the root in one run) and `PlacedStore`, an `ObjectStore` that puts the
real directory in place of the root on the way to `LocalStore` and takes it out of listings
and error texts on the way back. `World` puts `PlacedStore` at the bottom of its store
stack, under the virtual clock, the journal, the fault injection and the counters, so the
harness, the engines under test, PyIceberg (through `StoreFileIO`) and the reference reader
all see fixed locations and nothing above the store knows the directory.

The mapping replaces the root where it stands in the location and leaves the spelling
around it alone (`file:/`, a doubled slash, `..`, a trailing slash). What a spelling means
stays the decision of the store and of `tidewater.store.location`, so the hostile-path
operations test what they tested before.

DuckDB opens files itself and cannot be given a store. It is handed the real directory of
the table with `allow_moved_paths`, which makes it resolve every path in the metadata
against that directory (`PlacedDuckDBReader`). It still reads the metadata file, the
manifest list, the manifests and the data files on its own, so it stays an independent
reader. Its error texts pass through the placement. The query with `allow_moved_paths` is
`DuckDBReader.read_moved` in `harness/readers.py`; it is the query of the adapters' reader
with three more arguments, and its errors are judged by the adapters' rule (`classified`).

The SQLite file of the catalog stays at its real path. The path is the address of a
connection; it is not stored in the table and no message quotes it.

No directory `/tidewater/model` is created or needed.

### Alternatives

- The in-memory store. DuckDB needs files, and a kept failing warehouse must be on disk.
- A fixed real directory. Two runs at once would share it.
- Padding the run directory to a fixed length. The name would still be in stored bytes and
  in messages.
- Cutting the directory out of published strings (`public_text` cuts home directories).
  The sizes would still move.

## Consequences

- Stored bytes, sizes and published figures of a model-tier run do not depend on where it
  runs. A second date-shift test runs the smoke set, two directed searches and a run with
  PyIceberg appends in two directories with paths of different lengths, and compares the
  canonical JSON of everything published with the names, sizes and digests of every stored
  object. It fails without this change.
- A kept failing warehouse can be moved: its metadata never named the place it was in.
  To read one by hand with DuckDB, pass `allow_moved_paths = true`.
- Committed evidence that quotes a location or a size computed from metadata changes once,
  when it is regenerated: locations now start with `file:///tidewater/model/`.
- `tools/check_determinism.py` (ADR 0092) also reports `tempfile.mkdtemp`, `mkstemp`,
  `gettempdir`, `TemporaryDirectory`, `NamedTemporaryFile` and `os.getpid`. The allow-list
  names the places that create the real directory of a run, which is behind the fixed root,
  and the temporary file name of `LocalStore.put`, which is gone before `put` returns.
- Worlds in one process now use the same locations, and worlds of one seed the same file
  names. PyIceberg keeps the rows of manifest lists (path, length, counts) in a cache for
  the whole process, keyed by the manifest path alone; a row kept from another world would
  be written into the next manifest list with a wrong length and wrong counts. The two
  places where the model tier lets PyIceberg read manifests (its fast append in
  `compat.pyiceberg_fast_append`, its scan in the harness reader) empty that cache first
  with PyIceberg's public `clear_manifest_cache`. The manifest list is read again on every
  call whatever the cache holds, so this costs no read. Worlds of one process must not run
  in two threads at once; they do not today.
- The engine tier is not changed: its locations are `s3://` names of a warehouse created for
  the run.
