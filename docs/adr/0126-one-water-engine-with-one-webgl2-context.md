# 0126: One water engine with one WebGL2 context

Status: accepted

## Context

The site shows a sea behind the hero and deep water behind the footer. The reference design draws
them with a script that has no answer to a lost context or a slow machine. Browsers limit the
number of live contexts, and React may mount a component twice.

## Decision

- One `Water` object outside React owns one canvas and one context. Mounting moves the canvas into
  the element of the page; unmounting pauses it. React touches it through one hook, `useRenderer`,
  a ref callback with a cleanup.
- Time is an argument. Ripple steps are 1/60 s and randomness is seeded, so the same input gives
  the same pixels and any moment can be tested.
- Cells start at 2 px. When the median of 45 frame times is above 21 ms they become 3 and then
  4 px. Above 40 ms at 4 px the animation stops, and a frame is drawn only when something changes.
- No frame is requested while the tab is hidden, while neither hero nor footer is on the screen, or
  while the page says that something covers the canvas (`setCovered`). The engine cannot see an
  overlay by itself without work in every frame.
- Without WebGL2 or float targets, and after a lost context, the page shows a gradient and the text
  of the real `h1`. A restored context builds everything again. The text is transparent only in
  frames in which the canvas draws the headline.
- The Bayer rule and the colour ramps are defined once, for shaders, 2D canvas and CSS.
- The volume of a box is proportional to the bytes of its file, with one scale for all boxes.

## Rejected alternatives

- A context for each view: contexts are limited, and the ripple field and shaders would exist twice.
- A graphics library: larger than the whole engine.
- Reading the Bayer matrix from an array in the shader: 438 against 390 ms of processor time per
  frame, medians of seven runs with software rendering on a loaded machine.
- Fewer swells for distant water: about 4 percent faster, and the picture changes.

## Consequences

- A second animated scene joins this engine or uses a 2D canvas.
- The engine is limited to 14,000 bytes gzip (`web/e2e/water-budget.spec.ts`) and is close to it.
  An addition needs a simplification first.
- The canvas draws the headline with the `font-stretch` of the design only.
- The cost was measured with software rendering against the reference, by hand. The suite guards the
  number of draw calls, not the time of a frame. The cost on a real GPU is not measured.
- `make e2e` runs the water specs on a page of their own (`web/src/water/testing/`), and the gate
  passes only when they ran.
