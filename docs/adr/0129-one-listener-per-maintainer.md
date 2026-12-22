# 0129: One proxy listener per maintainer

Status: accepted

## Context

In the engine tier a run of a third-party engine is parked at its first write by a hold of the
S3 proxy (ADR 0040), so that two runs overlap. The proxy tells requests apart by listener, and
both maintainers of a run used the listener `engine`. ADR 0098 kept them apart with time: a
launch returned only when that listener had been silent for a second. On a slow machine a second
can be too short, and every gated launch paid for it. The label `engine` also decided whose a
request was in the tallies, in the journal and for a commit fault: the maintainer that was
driven last, or whichever committed first.

## Decision

- Each maintainer has a listener of its own on the S3 proxy and on the catalog proxy, labelled
  like the maintainer (`engine0`, `engine1`). `Stack.open_client` opens both, or neither when one
  cannot listen, on ports the system chooses when they are bound. The endpoint of the pair is
  what the engine is configured with, and what the catalog advertises to it.
- A maintainer drives one process at a time; a second launch while a run is in flight is refused.
  When a run has ended, `hang_up` cuts every connection made to its listeners, those the system
  has queued and the proxy has not accepted among them, waits for the requests that were being
  served, and only then serves the port again. The port stays bound meanwhile. So a request on a
  listener is of the process that runs now, and a hold belongs to one process.
- `Hold` parks the first matching request and every repeat of it (same method and target). It
  ends once: released (what is parked is forwarded), discarded (it is dropped without reaching
  the store, and is not counted), abandoned or expired. The end of a run, `hang_up`, closing a
  listener and stopping the proxy discard.
- A hold watches the connections of what it parks. A request whose client closed its connection
  is dropped. When the last client has left and does not repeat the request within 5 s, it has
  given up and may be doing something else, and the hold is abandoned. A release between a
  client's leaving and its repeat waits for one of the two. Zamboni repeats after 0.2 to 0.9 s.
  The limit of a hold runs once, from its first request, however often that is repeated.
- A run that was parked and ended or went on without a release was not held: the cell is
  `not_run`, as in ADR 0098, and the reason names the maintainer, how it left, what became of
  it and the last maintenance steps.
- A violation seen in an earlier run of such a cell is told in its reason, with the number of
  runs. The cell carries the invariant, so for another engine the writer withholds all of it
  (ADR 0125).
- A record of the S3 proxy has the store's own status, and the status the client was sent apart
  from it. A request the store carried out is on record, in the tallies and in the journal also
  when its client was cut off or left before the answer. The catalog's record has both as well.
- A request whose client left before its end does not reach the store: the end of a connection
  ends no request head and no chunked body.
- A step is read when the requests under way at that moment are on record. A store that does not
  answer them within 30 s is an environment problem, and the cell is `not_run`.
- Request tallies, deletes and commit faults go by the listener. A fault is aimed at the
  maintainer the operation names and is cleared when a run of that maintainer ends.
- Closing a world discards the holds, closes the maintainers' listeners, waits for the runs in
  flight, which can only fail from then on, stops the drivers that outlive a run, also when a
  listener could not be closed, cuts the
  connections of the harness's own readers and writers and drops the warehouse. An interrupted
  run ends the same way.
- The quiet wait is removed. `tests/harness/test_held_runs.py` fails when one of the modules
  involved sleeps, and when a launch waits for a parked engine that goes on sending.

The listener `engine` stays for the benchmarks and the smoke check, which drive one engine.

## Rejected alternatives

- A shorter quiet wait, or a wait for fewer requests: still a matter of time.
- A new pair of ports for every launch: an adapter is built with its endpoint and asks the tool
  for its version, so each launch would start one more process.
- Closing the port and binding it again after a run: another program can take it in between.
- Telling processes apart by the source port or by a header: the proxy would have to trust or
  look up something outside the request's connection.

## Consequences

- A launch returns as soon as its run is parked. The end of a run costs about 0.1 s, the time the
  two listeners need to stop accepting (median 49 ms for one, 40 measurements).
- How long a run can stay parked is up to its client. Zamboni 0.8.1 gave up a parked delete
  after 12 s and a parked upload after 30 to 38 s, PyIceberg 0.12.0 an upload after 29 s: their
  S3 client ends a request when no data flows and repeats it a few times. iceberg-go
  0.8.0 still waited after 240 s (one to three measurements each). On a slow machine the other
  run can take longer than that to start, and the cell is then `not_run`. `two-maintainers` on
  Zamboni ended so in 1 of 25 runs, and in 1 of 10 with the shared listener, at a load average
  of 20 to 30. The runs do not show which request was given up, nor that the rate changed.
- A request timeout of 600 s for Zamboni kept a parked delete waiting for the 120 s it was
  watched, but a parked upload was still given up after 32 s (one measurement each). It is no
  full remedy and changes the client under test, so it is left out.
- The other uploads of a parked engine may arrive at any moment. They pass, and they are counted
  for the maintainer that sent them, also while the other one is driven.
- A client that gives a request up, keeps its connection open and goes on cannot be told from one
  that waits. PyIceberg keeps the connection open, but the failed upload ends its run.
- Published documents keep their form: the journal always named `engine0` and `engine1`.
