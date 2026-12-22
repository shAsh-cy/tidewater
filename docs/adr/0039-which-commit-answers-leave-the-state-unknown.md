# 0039: Which answers to a commit leave its state unknown

Status: accepted

## Context

The engine tier's `ambiguous-commit` fault applies a commit and answers it with an error. What a
correct client may conclude depends on which error it gets, so a result has to say which.

The REST catalog specification was read for this decision: Apache Iceberg 1.9.0,
`open-api/rest-catalog-open-api.yaml`, operation `updateTable`. Its responses say:

- 500: "An unknown server-side problem occurred; the commit state is unknown."
- 502: "A gateway or proxy received an invalid response from the upstream server; the
  commit state is unknown."
- 504: "A server-side gateway timeout occurred; the commit state is unknown."
- 503: the shared `ServiceUnavailableResponse`: "The service is not ready to handle the
  request. The client should wait and retry."

PyIceberg 0.12.0 follows this: on a table commit it maps 500, 502 and 504 to
`CommitStateUnknownException` (`pyiceberg/catalog/rest/__init__.py`) and 503 to
`ServiceUnavailableError` (`pyiceberg/catalog/rest/response.py`).

## Decision

- The fault's default status is 500. An `arm` operation may name another 5xx status.
- A commit fault has a meaning: `unknown` for an applied commit answered 500, 502 or 504 and
  for an applied commit whose connection is dropped; `failure` for an applied commit
  answered 503, which the specification lets a client treat as not applied.
- The scenario's faults also run one at a time (`scenarios.COMMIT_FAULTS`: applied-500,
  applied-504, applied-dropped, applied-503), each in a short scenario of its own: rewrite
  under the fault, write on, clean up after the grace window, read everything. The matrix
  cell lists per fault whether it fired, how many runs violated an invariant and which.
- A third-party finding needs a fault of meaning `unknown` and the same violation in three
  runs in a row from clean state. A violation that occurs only after 503 is published as
  `observed`, with the sentence that the specification lets the client treat the answer as
  a failed commit.
- A fault that did not fire makes the cell `not_exercised` (ADR 0037).

## Rejected alternatives

- Keeping 503 as the default and arguing that a careful client should treat every 5xx as
  unknown: that is an opinion about clients, and the specification says otherwise.
- Dropping 503: a catalog that applied a commit and answered 503 is a real situation
  (a proxy in front of the catalog).

## Consequences

- The catalog proxy answers the injected status with an error body whose type string is
  `ServiceUnavailableException` whatever the status (`stack/catalog_proxy.py`, not owned by
  the harness). Clients that classify by status are unaffected; a client that classifies by
  the body's type would see 500 as unavailable. This is noted for the stack's owner.
- The model tier does not use HTTP statuses. Its ambiguous faults raise the project's
  `AmbiguousCommitError` from the catalog wrapper; there the split is between applied, lost
  and late (ADR 0038).
