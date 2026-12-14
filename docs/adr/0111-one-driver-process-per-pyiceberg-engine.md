# 0111: One driver process per PyIceberg engine object

Status: accepted

## Context

The PyIceberg adapter (ADR 0043) started one Python process for every request and one more
in `discover` to read the version. The latency audit (`docs/reviews/final-latency.md`, L4)
measured one launch that only answers a version request at a median of 3.92 s on the loaded
build machine. `discover` runs for every engine-tier world and again after every crashed or
failed run, so most of the wall time of a PyIceberg cell was interpreter start and imports,
and the benchmark charged that launch to the engine's operation.

Measured for this decision with one engine object on a local SQL catalog, `discover`
followed by four requests (compact, expire, compact, expire), five runs each, launches
counted by a wrapper around the interpreter:

| | median | minimum | maximum | launches per run | load average |
|---|---|---|---|---|---|
| a process per request | 17.65 s | 16.11 s | 20.95 s | 5 | 24.3 |
| one driver process | 3.23 s | 2.30 s | 4.20 s | 1 | 22.8 |

The two rows were measured one after the other on the same machine. The launch count does
not depend on the load; the times do. An earlier pair, taken at load 33 and 29, gave medians
of 25.17 s and 3.77 s with the same launch counts.

## Decision

- `pyiceberg_driver.py` serves requests until its stdin ends: one JSON object per line in,
  one per line out. The adapter keeps one driver per engine object in a
  `sandbox.SandboxedSession`, with the same scrubbed environment, working directory and
  process-group kill as `run_sandboxed`.
- The driver is started at the first request that needs it. A request that is refused or
  unsupported without PyIceberg starts nothing.
- Requests of one engine object that follow one another share the driver. A request that
  arrives while every driver of the object is busy gets a driver of its own, which stays for
  later requests. Two runs of one engine object therefore still run side by side, as they
  did with a process per request; the harness parks a run at its first write and may start
  another meanwhile.
- The version is asked once per sandbox and interpreter and kept in
  `<sandbox>/pyiceberg-version.json`. An engine object built on a sandbox that holds the
  answer starts no process in `discover`.
- A request still gets a fresh `load_catalog` and `load_table`, as it did.
- An error PyIceberg raises that no recipe handles ends that request and not the driver. The
  traceback goes to stderr, the driver answers `{"status": "crashed"}`, and the adapter
  reports it as it reported a driver that exited with status 1: failed, with the reason
  `exit 1; stdout: '' stderr: '<traceback tail>'`.
- A request that is not answered within the timeout kills the driver's process group and is
  reported as failed with `timed out`, as before. The next request starts a new driver.
- Each exchange returns only what the driver wrote to stderr during it. The driver's stderr
  is an unnamed file under the sandbox, and the driver flushes it before it answers.
- The driver is killed by `PyIcebergEngine.close()`, when the engine object is no longer
  referenced, and at interpreter exit; it also sees the end of its stdin if the parent dies.
- `PyIcebergEngine.warm_up()` starts the driver unless it runs, waits until PyIceberg and
  its Arrow I/O are imported, and returns the milliseconds that took. A comparison can call
  it first and report launch time apart from the time of an operation.

Zamboni and iceberg-go stay a process per request: they are command-line tools and that is
their interface.

## Rejected alternatives

- Keep a process per request and cache only the version. This removes one launch of five in
  the measurement above and leaves the rest.
- Let an unhandled error end the driver and start a new one for the next request. This is
  the old behaviour to the letter, and it pays a launch for every failed run, which is when
  the harness asks for the most runs.
- Import PyIceberg into the harness process. The adapter exists to run stock PyIceberg in
  its own environment, apart from the pinned copy the reference engine is built on.

## Consequences

- A PyIceberg cell of the engine tier starts one process per engine object that runs at
  least one request, instead of one per request plus one per object.
- The driver now lives across requests, so what PyIceberg caches in a process (its manifest
  cache, its file I/O objects) carries from one request to the next. That is how a
  long-running PyIceberg service behaves. Manifests are immutable, so a cached one equals the
  stored one for as long as it exists; a manifest that was deleted under the table can be
  served from the cache where a fresh process would have failed to read it.
- An idle driver holds the memory of an interpreter with PyIceberg and Arrow loaded until
  its engine object is dropped or closed.
- Line numbers in the traceback tail of a failed run changed with the driver, so reasons in
  regenerated evidence differ in those characters.
- `bench/engines.py` still times the first PyIceberg operation together with the launch
  until it calls `warm_up()` first.
