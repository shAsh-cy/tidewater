# 0041: Catalog proxy faults and stack process management

Status: accepted

## Context

The harness must show how an engine behaves when a commit fails, and when the outcome of a
commit is unknown to the client. Both have to be produced on demand against a real REST
catalog. The stack (PostgreSQL, versitygw, Lakekeeper) has to run without Docker or root,
next to other stacks on the same machine. Measured facts:

- DuckDB commits through `POST /catalog/v1/{prefix}/transactions/commit`; PyIceberg through
  `POST /catalog/v1/{prefix}/namespaces/{ns}/tables/{table}`.
- Lakekeeper without a configured base URI answers `/v1/config` with an `overrides.uri`
  built from the `Host` header the client used, so a client that starts on a proxy listener
  stays on it.
- Lakekeeper needs its metrics port set, or two instances on one machine collide.
- A warehouse can be deleted only after its namespaces are dropped.
- Bringing the three services up took about 12 seconds.

## Decision

`CatalogProxy` reuses the forwarding core of ADR 0040 with one listener per client and
three faults, armed per client and optionally per table, for a number of commits:

- `ambiguous-status`: the commit is forwarded and applied, the client receives a 503.
- `ambiguous-drop`: the commit is forwarded and applied, the client connection is closed
  without an answer.
- `definite-conflict`: the commit is not forwarded, the client receives a 409 in the
  catalog's error format.

A fault has fired only when that happened: for an ambiguous one the catalog answered the commit
with a 2xx status, for a conflict the client was sent the 409. A commit that did not arrive whole
or that the catalog refused leaves the fault armed for the next commit, and the client gets the
catalog's own answer.

A multi-table `transactions/commit` matches only a fault armed without a table, because
its body is not parsed. Faults aimed at a DuckDB client are therefore armed per client.

The proxy also replaces the storage endpoint the catalog advertises with the S3 proxy
listener of the client that asked. `Accept-Encoding` is not passed to the catalog, so the
answers arrive uncompressed and a byte replacement is enough.

`Stack` starts each service as a child process in its own session, on ports picked free at
run time and saved in `ports.json` under the state root. A pid file stores pid and process
start time, so a recycled pid is never signalled. `down()` sends the polite signal to the
process group, waits, then kills the group. With `tie_to_parent`, services run under
`setpriv --pdeathsig TERM` so they stop when the parent dies. `up()` is idempotent.
PostgreSQL runs with `fsync=off` and no unix socket; the data is disposable.

## Rejected alternatives

- Faults inside a fake catalog: would not exercise the engines' real REST clients against
  real catalog semantics.
- Killing the catalog process to make a commit ambiguous: slow, and not deterministic about
  whether the commit was applied.
- Docker Compose: forbidden by the project constraints.
- Fixed ports: collide when several stacks run on one machine.
- `preexec_fn` to tie children to the parent: unsafe with threads, flagged by the linter.

## Consequences

- An ambiguous fault is always "applied but unknown". The case "not applied and unknown"
  is not produced; the definite conflict covers "not applied".
- The endpoint rewrite buffers catalog answers in memory. They are small JSON documents.
- `setpriv` (util-linux) is needed for `tie_to_parent`; without it the option is refused.
- State roots are plain directories; removing one after `down()` removes everything.
