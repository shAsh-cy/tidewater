# 0098: The gate of an engine-tier run parks only that run

Status: superseded by 0129. The facts below still hold; the shared listener, the quiet wait and the
counted repeat holds are gone.

## Context

In the engine tier a maintenance run is a process of a third-party engine. The harness
parks it at its first write with a hold of the S3 proxy and releases it later, so that two
runs overlap (`two-maintainers`). A hold parks one request, and the proxy tells requests
apart by listener. Both engine processes of a run use the `engine` listener, so a hold
cannot tell which process sent a request.

A run of `two-maintainers` on Zamboni 0.8.1 reported I8 ("compact reported validation but
committed snapshot(s) it does not report"). Instrumented runs showed what happened:

1. The first process uploads four files at once. The first upload was parked at the hold
   of the first run. A second upload of the same process arrived within 0.15 s after the
   hold of the second run was set and was parked there.
2. The harness took the second run for parked. The second process had not sent anything
   yet; when it did, no hold was left, so it compacted and committed unheld.
3. On its release the first process still had an upload parked at the other hold. Its
   client sent the upload again after 10 s, the commit was refused with 409, and the
   process reported a validation failure, which was true.
4. The harness counts every snapshot that appears while a run is observed as that run's.
   The snapshot of the second process was counted as the first run's, hence I8.

Three of four runs went this way. Zamboni did nothing wrong in them. The same hold code
was in place when the cell was last published as a pass; whether the second hold catches an
upload of the first process depends on how soon the second run is launched, and the harness
has become faster between two steps since.

The same runs showed two more ways for a request to reach a hold that is not its run's:
a client repeats a parked request (a delete after 3 s), and a hold that its run never
reached (the run had nothing to write) stays set after the run has ended.

## Decision

`harness/engine_world.py`:

- `Gate` is the set of holds of one run: one for the first write and `REPEAT_HOLDS` for
  repeats of the request parked there (same method and target). They are set before the
  holds of any later run, and the proxy takes the first hold that matches, so a repeat is
  parked at its own run's gate. A gate matches nothing once its run has ended or was
  released.
- A launch returns only when the engine listener has been silent for `QUIET_S` (1 s, at
  most 30 s) after the run parked (`wait_until_quiet`). The other uploads of the parked
  engine pass before the gate of the next run is set.
- `GatedRun.passed_its_gate` is true when a run ended while a request was still parked at
  its gate. That request was not its own. The world checks every run in flight before it
  attributes anything, and raises `EnvironmentProblemError`: the cell is then "not run"
  with that reason, not a violation of an invariant by the engine.
- Closing a world opens the gates of the runs still in flight.

The waiting for silence is a matter of time and can in principle be too short on a very
slow machine. The check of `passed_its_gate` is what keeps such a run from being judged.

### Not done

One listener per maintainer would let the proxy tell the processes apart, and the gate
would need no waiting. The listeners are set in `stack/config.py`, and the label `engine`
is used for fault arming, request tallies and the journal; that change is larger and not
in the harness alone.

## Consequences

- `two-maintainers` on Zamboni: 6 of 6 instrumented runs pass after the change, with the
  outcomes of the run published before (first run committed, second run validation, expiry
  committed, orphan cleanup nothing to do).
- Every gated launch takes about a second longer.
- A parked request and its repeats are all forwarded on release. They are the same request,
  so the store ends in the same state.
