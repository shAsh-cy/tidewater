# 0104: Requests stay sequential in this pass

Status: accepted

## Context

Every object-store request of the engine is issued after the previous one has returned:
manifests in `load_view` and in the reachability walk, one HEAD and one DELETE per path
in the deletion proof and the deleter, input files in compaction. The latency audit (M8)
measured `load_view` on the plan benchmark's table with 20 ms added to each GET: the
median went from 1.78 s to 4.01 s for 81 GETs. Repeated on this branch (five runs each,
load average 27): 0.750 s (min 0.625, max 1.079) without the delay and 2.714 s (min 2.539,
max 3.266) with it, again 81 GETs. Against a remote store the wall time of a metadata read
is the number of requests times the round trip.

The same pass removed the repeated requests (ADR 0100, 0101, 0103), which is where most
of the requests were: a compaction of 32 groups went from 3201 GETs to 286.

The model tier of the harness records the order of requests, injects a fault at "the nth
request that matches", and interleaves other writers between phases. Its evidence
documents are byte-identical between runs because that order is fixed.

## Decision

Requests stay sequential in this pass. No thread pool is added to `store`, `iceberg` or
`engine`.

## Rejected alternatives

- Fetch manifests with a thread pool inside `MetadataReader`. With eight workers the 81
  requests of the measurement above would take about 11 round trips instead of 81. But
  the order in which requests reach the store would no longer be fixed, so "the nth GET
  of a manifest" would name a different object from run to run, and the fault scenarios
  and their evidence would stop being reproducible. Making the pool deterministic (issue
  in order, gather in order, a pool of one in the model tier) is a design of its own:
  the injected `Clock` and the fault policy sit below the pool, the meter's scopes are
  per thread, and a fault raised in one worker has to cancel the others without leaving
  a half-counted request. That design has not been made or measured.
- A multi-object delete on `ObjectStore`. It changes the protocol in `core`, every store
  and every double, and the deletion proof's rule that each object is looked at with HEAD
  immediately before its own delete.

## Consequences

- Wall time against a remote store remains proportional to the request count, which is
  now linear in groups and files. The 2.0 s that 20 ms per request add to one `load_view`
  of 81 manifests is the cost that stays.
- The finding is open. The next step is a design for ordered concurrent fetches with a
  serial mode for the model tier, measured against a store with real latency (the engine
  tier's S3 gateway), before any code.
