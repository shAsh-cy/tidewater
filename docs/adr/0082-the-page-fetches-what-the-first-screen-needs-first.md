# 0082: The page fetches what the first screen needs first

Status: accepted

## Context

The latency audit found two things in the startup of the web app. The time-lapse asked for
`scenarios/<name>.json`, waited for the answer, and only then asked for
`scenarios/tidewater-<name>.json`, which is the name every published scenario has. And all six
top-level documents were fetched and validated at once with the scenario, on the main thread,
whatever view was open.

The evidence strip is on every view and checks the documents its numbers cite (`soak`, `matrix`,
`mutants`, `benchmarks`), so those documents cannot wait until their view is opened without the
strip losing that check.

## Decision

- **The name the harness writes is asked for first.** The page requests
  `scenarios/tidewater-<name>.json` and falls back to `scenarios/<name>.json` only when that is
  missing. For published evidence this is one request and no miss. The browser tests serve the
  sample scenarios under both names, so they take the same path as the published page.
- **Startup has two rounds.** The first round is the hero scenario, `summary`, `matrix` and the
  documents of the view that is open (`cost` and `benchmarks` for the cost view, `mutants` and
  `soak` for the injected-bugs view). The second round is the other documents, and it starts when
  the first has arrived. A document of the second round shows as loading until then, as it did
  while its request was in flight before.
- **The renderer lays a frame out once.** `TimelapseRenderer` keeps the layout of the frame it
  drew and computes a new one only for other partitions, another scale or another canvas size. A
  hover or a theme change draws again on the same layout. The partitions a frame changed come
  from the selector `heroChanged`, computed once per frame for the canvas and the labels.

## Rejected alternatives

- Asking for both names at once. Neither request waits, but one of the two always misses, and
  a static host answers a miss with 404, which the browser logs as an error on every load.
- Fetching a document only when its view is first opened. The strip would have to drop its check
  of the cited files, or show its numbers unchecked until a view is opened.
- Caching the box of the canvas between pointer moves. The box moves when a notice or the report
  banner appears, which is neither a resize of the canvas nor a scroll, so a cached box can point
  the hover at the wrong file. No budget measures pointer moves, so there is nothing to gain that
  can be shown.
