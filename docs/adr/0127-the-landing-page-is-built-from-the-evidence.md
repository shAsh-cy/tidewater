# 0127: The landing page is a page of its own, built from the evidence

Status: accepted

## Context

The site had one page, which fetched its evidence and showed numbers to readers who already knew
the subject. The new site has a landing page that explains the project, an explorer and a guide.
The landing page has to show its first frame within a second, and every number on it has to come
from the evidence.

## Decision

- `/` is the landing page and `/explore/` the app that was there before, as two entries of one Vite
  build. The explorer keeps its addresses after the `#`, and an old address such as `/#/matrix` leads
  to the same view under `/explore/`. The pages share the React chunk, the tokens, the
  faces and the theme, which is remembered in the storage of the browser.
- The build reads the evidence for the landing page (`web/scripts/landing-evidence.ts`), checks it
  against the report schema and puts the part that is shown into the script. The page makes no
  request for data, so it has no loading and no error state, and it cannot show numbers of another
  build. A file that does not match the schema ends the build. A file that is not there leaves a
  sentence that names the command which writes it.
- The build renders the page to HTML (`web/scripts/prerender.ts`) from the components that run in the
  browser, and React takes those elements over. A reader on a slow network, or without JavaScript,
  has all the text and the links. The colours of both themes are a style sheet that the build writes
  with the functions that write them in the browser. Controls that need the script are hidden without it.
- The files stay in small pieces for six seconds after the first frame, and then the compaction plays
  once by itself, without the shock that breaks the headline up. It does not play for a reader who
  has pressed the button, scrolled on, gone to another tab, paused the water or asked for less motion.
  A press in the second after it starts does not undo it.
- A button in the hero pauses the water and the basins (WCAG 2.2.2) and is remembered for the visit.
- Counts, sums and sentences are computed in `web/src/landing/facts.ts`. A sentence that is true only
  for some documents is written only when the document says so.
- Only what changes is in the store of the page. The evidence is passed down as properties. Each page
  binds its own store to one `useStore` (`web/src/state/external.ts`).
- The time-lapse is drawn on a 2D canvas by `web/src/basin/`, outside React. Its picture is a function
  of the scenario, the frame and the progress of the change to it. The same cells hold a byte of any
  file; the width of a block is rounded to a whole cell.
- The story of the deleted row is a list of steps (`web/src/story/`) and one set of elements that
  change their place by transitions. It is labelled as an example and names no engine.
- The sections go from the page colour at the surface to the one above the footer in five steps
  (`DEPTHS`). Each reaches into the one before it with the dithered edge of the water.
- Text that stands on moving water has a soft field of the page colour behind it. A browser test
  measures the contrast against every pixel behind the text.

## Rejected alternatives

- Fetching the evidence as the explorer does: one request and the validators (20 KB) before the
  files on the water could be shown, and states for loading and failure in every section.
- A copy of the headline and the first sentence in `index.html`: two texts that could differ.
- Writing the facts to a generated file: it could be older than the evidence.
- View transitions for the story: a step could not be interrupted, and Firefox and older browsers
  would show no movement.
- A second WebGL2 context for the time-lapse: see ADR 0126.

## Consequences

- New evidence needs a new build before the landing page shows it. `make demo` and `make report`
  followed by a build do that.
- The published scenario is part of the script: about 2 KB of it, gzipped.
- A reader who has chosen the theme that the system does not ask for sees the other one until the
  script runs. The Content Security Policy allows no script in the page that could set it earlier.
- What the store holds at first has to be what the build renders, or React draws the page again.
- The links to the source and to the documents lead to the public repository. They work once it is
  published.
