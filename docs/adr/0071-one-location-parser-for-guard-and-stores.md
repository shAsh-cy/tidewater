# 0071: One location parser for the guard and the stores, and what the guard refuses

Status: accepted

## Context

The deletion proof decides reachability by comparing normalized location strings. A store
turns a string into an object by its own rule. The security review (H3) showed what happens
when the two rules differ: `file:///t/data/x.parquet/` normalized to a string that no
snapshot references, so it was "unreachable", while `pathlib` dropped the trailing slash and
`LocalStore` looked up and unlinked the live `x.parquet`. The quality review (M7) found the
cause in the structure: `store.local.local_fs_path`, `store.decorators._clock_key` and
`iceberg.paths.normalize_location` were three parsers. For `file://localhost/a/b` they gave
`/a/b`, `/localhost/a/b` and `file:///a/b`; for `file:///a//b` they gave `/a//b`, `/a//b`
and `file:///a/b`. The second difference also made `VirtualClockStore` lose virtual creation
times, so grace decisions in the model tier could depend on real file times.

The review also listed spellings that pass today because both stores treat them as literal
characters, and that a decoding gateway would turn into the same defect (L3), and a
symbolic link to a directory inside a local table that redirects a delete (L2).

## Decision

- `tidewater.store.location.parse_location` is the only parser. It is pure. It lives in
  `store` because `store` is the lowest layer that needs it and `iceberg` may import `store`.
  `normalize_location`, `local_fs_path` and the clock store's key are built on it. Local
  paths have repeated slashes collapsed by the parser, for every caller alike. Object-store
  keys are kept byte for byte.
- `PathGuard.check` refuses, in addition to `..`, `.`, another authority and a location
  outside the table: a location that ends with a slash, one that holds a control character,
  and one that holds a percent-encoded dot, slash or backslash (`%2e`, `%2f`, `%5c` in
  either case). The rule is `iceberg.paths.unsafe_spelling`.
- `LocalStore` refuses, for every object call, a path that `pathlib` would rewrite (a
  trailing slash or a `.` segment), with `PermanentStoreError`.
- `LocalStore.delete` deletes only when the directory holding the file resolves to its own
  spelling below the store root (`resolves_in_place`). The root is the warehouse given at
  construction (`cli.wiring.build_store` passes it); without one, or for a path outside it,
  no directory on the whole path may be a link. Deleting a link to a file removes the link.
- The proof compares the location the store reports in `ObjectInfo.path` with the location
  it proved unreachable and rejects the delete when they differ
  (`engine.proof.same_object`).
- Property tests (`tests/iceberg/test_guard_with_stores.py`) pair the guard with each
  store's mapping: for every two spellings the guard accepts, they compare equal exactly
  when `LocalStore`, `VirtualClockStore` and `S3Store.split_s3_location` map them to one
  object.

## Rejected alternatives

- Put the new refusals into `normalize_location`. It is also applied to listings and to
  every path of the reachable set; refusing there would turn one odd object name in a bucket
  into a failed listing. Only locations about to be read, written or deleted on behalf of a
  table go through the guard.
- Refuse empty segments inside object-store keys (`a//b`). Such keys are legal and tables
  written with a trailing slash in the warehouse setting have them. Both sides treat them as
  literal, which the property test pins; the residual risk of a gateway that collapses them
  is stated in the threat model.
- Resolve links with `realpath` and compare against the table location in the proof. The
  proof has no filesystem; the store has no table. A root at the store is the smallest
  contract that lets a warehouse sit behind a link without letting a link inside it steer a
  delete.
- Have `LocalStore.head` report the resolved path. It would make every delete fail on a
  warehouse behind a link.

## Consequences

- A table whose metadata names a file with a trailing slash, a control character or an
  encoded separator cannot have that file read, written or deleted by Tidewater; the
  operation ends as a safety abort naming the path.
- `LocalStore.list` answers in the `file://` form when the prefix is spelled with
  `localhost` or repeated slashes; plain spellings keep the form that was asked.
- A local warehouse whose tables are reached through a link below the configured warehouse
  directory can be read and written but not cleaned up. The error says why.
- `bench/` and the harness construct `LocalStore()` without a root and get the strict rule.
