# 0060: Web rendering approach: canvas renderer class, squarified bands, one store

Status: accepted

## Context

The hero view draws a few hundred data files per frame, about 60 frames per scenario, and must
show its first frame within 1.0 s at 1366x768 with at most 110 KB of gzip JavaScript. The page
has a strict Content Security Policy (`style-src 'self'`, no inline script or style), no chart
library, and the project rules ask for renderers as plain classes, state in one external store,
and `useEffect` only for things outside React.

Measured on the sample `fragment-and-heal` fixture (8 partitions, 61 frames, peak 283 files),
with `npm run e2e` on the development machine while other jobs were running: entry script
79.1 KB gzip (Vite's own report says 81.9 KB), 96.3 KB gzip including the validator chunk
fetched before the first frame, scenario data 6.1 KB brotli, first frame 136 ms after
navigation start (fastest of five navigations: 372, 282, 218, 178, 136 ms).

## Decision

Rendering

- `web/src/hero/layout.ts` holds the geometry as pure functions: `squarify` (the squarified
  treemap of Bruls, Huizing and van Wijk), `layoutBands` and `hitTest`. No canvas, so it is
  unit-tested directly, including against the worked example in the paper.
- `web/src/hero/TimelapseRenderer.ts` is a plain class. It receives the part of the 2D context
  it uses (`DrawContext`) and a callback for the first drawn frame, so tests pass a recorder.
  It keeps the last layout for hit testing. It draws no text: partition labels, legend, totals
  and narration are DOM elements, which keeps them accessible and themeable.
- Each partition gets one horizontal band of equal height. A band is filled from the left in
  proportion to the partition's bytes against the largest partition seen in any frame of the
  scenario, and files are squarified inside the filled part. One byte therefore covers the same
  area in every band and every frame, so growth and healing are comparable by eye.
- Color is the file's size class against the target size (four classes, one hue, ordered by
  contrast against the surface in both themes). Delete burden is a hatch over the bottom share
  of the rectangle equal to deleted rows over rows, drawn as a dark and a light line so it
  shows on every fill. The focused partition is drawn at full strength with an outline; the
  others use a muted set of the same four classes (see ADR 0063, which replaced the earlier
  38 percent opacity).
- `HeroCanvas.tsx` is the only place with a `useEffect`: it creates the renderer, a
  `ResizeObserver`, pointer listeners and a store subscription, and redraws only when the
  frame, focus, hovered file or theme changed. The canvas is absolutely positioned inside a box
  so its backing-store size never feeds back into layout. The first draw calls
  `performance.mark("tidewater:hero-first-frame")`, which is what the budget test reads.
- Lanes, payback curve, bars and sparkline are SVG rendered by React. Charts that must stay
  readable at 390 px use `preserveAspectRatio="none"` for marks with HTML axis labels around
  them, or a fixed scale inside a sideways scroller (lanes).

State

- One store (`web/src/state/store.ts`), read through `useStore(selector)`. Selectors return
  primitives or references held in the state. Transitions are pure functions in
  `state/actions.ts`; derived reads are in `state/selectors.ts`.
- Each report document is a `Resource`: loading, ready, missing or error. `evidence` holds the
  fetched files; `user` holds a dropped report. Views read `activeData(state)`, so the "your
  report" state is the same code path as published evidence.
- Side effects live in `app/controller.ts` (fetch, validation, file reading) and
  `app/bootstrap.ts` (theme, hash routing, drop target, playback timer). Both get their
  dependencies passed in from `main.tsx`.
- Playback is a `Player` class on an injected timer that dispatches `tick`. It stops on the
  last frame. Under `prefers-reduced-motion` the time-lapse starts paused.

Styling

- Tokens live once, in `design/tokens.ts`. `applyTheme` writes them as CSS custom properties
  through the CSSOM (`style.setProperty`), which `style-src 'self'` allows; the smoke test
  fails on any console error, including a policy violation. The renderer reads the same object.
  A unit test checks WCAG AA contrast for every text and graphic pair in both themes.
- No component sets an inline style. Tables stack into labelled cards under 760 px using
  `data-label` attributes.

Validation

- `gen-validator.mjs` precompiles one validator per document kind instead of the root `oneOf`,
  so a rejected file reports the failing path ("at /frames: must be array"). The validators are
  a separate chunk loaded in parallel with the first fetch.
- Views other than the hero are lazy chunks.

## Rejected alternatives

- Equal-width bands with files squarified across the whole band: a partition with 10 MB would
  look as full as one with 400 MB, and compaction would not change the filled area.
- SVG or DOM rectangles for the hero: several hundred nodes re-created per frame, and no cheap
  hatch clipping.
- Reading colors from computed styles in the renderer: jsdom does not resolve custom properties
  from stylesheets, so tests would need a fallback path that production never takes.
- Tokens written twice (CSS and TypeScript): two sources to keep in step.
- Validating with the root schema: Ajv reports "must match exactly one schema in oneOf", which
  does not tell the user what is wrong with the file.
- A chart library: ruled out by the plan and by the script budget.

## Consequences

- The layout re-sorts files by size each frame, so a rectangle can move between frames when a
  neighbour changes. Acceptable for a time-lapse at this scale; revisit if scenarios grow.
- Theme colors exist only after the script runs. The page has no content before that either.
- The first-frame budget test takes the fastest of five navigations because the machine is
  shared; every sample is printed.
