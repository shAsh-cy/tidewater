# Review rubric for the website

Written before the landing page, the explorer and the shell were built, and frozen while they are
reviewed. It replaces the rubric of the theme rounds; `docs/reviews/theme-round-*.md` cite that one,
which is in the history of this file.

## How a round works

1. A reviewer who built and tested none of it judges the built site: the screenshots, the film
   strips and the site itself in a browser.
2. Screenshots cover every page and state in `web/e2e/states.ts` at 1440x900, 1366x768, 820x1180
   and 390x844, in both themes, with reduced motion and without WebGL2 where the page has a canvas.
3. Film strips cover the burst, files landing, a pointer wake, a splash, a compaction in the
   time-lapse, and each step of the deleted-row comparison.
4. A finding cites a picture or the steps to see it, and exactly one item below. It is high, medium
   or low. A remark without an item is advice and does not count toward the exit.
5. There are at most three rounds. They end when no high or medium finding is open. What is open
   after the third is listed in `docs/STATUS.md` with the reason.

**High:** a reader is misled about data, or a page or state cannot be used. **Medium:** an item is
plainly not met in a way a reader would notice. **Low:** a blemish that leaves the item met.

Items marked (test) are checked by a named test as well. A finding is still possible where the test
missed something.

## F. The first screen

- **F1. A newcomer understands it.** From the first screen alone, someone who has never heard of
  Iceberg can say what the project does and what to press next. The reviewer writes down that
  sentence before reading further.
- **F2. Hero complete.** At all four sizes the headline, one explaining sentence, the files on the
  water and the main control are on the first screen, and nothing covers them.
- **F3. Not the weaker of the two.** Beside `design/tide-reference.html` at the same moment and size,
  the build is at least as good in composition, water, files, burst, headline and light. Differences
  are named.
- **F4. A site of its own.** No typeface, palette or page structure is shared with the owner's
  other projects. No row of statistic tiles, no grid of cards, no evidence strip above the hero.

## M. Motion

- **M1. Motion explains.** Fragmented is restless and warm, healthy is calm and blue. Each larger
  movement shows a change of state, and the eye can follow a file from before to after.
- **M2. Reduced motion.** With `prefers-reduced-motion` nothing moves by itself, and every change of
  state can still be understood (test).
- **M3. Pauses.** Nothing is drawn while the tab is hidden, the canvas is off the screen or covered
  (test).
- **M4. Fallback.** Without WebGL2, without float targets and after a lost context the page shows
  the gradient and the headline, and no control that does nothing (test).

## D. Data honesty

- **D1. Marks keep their meaning.** No mark that carries data is bent or resized for decoration.
  Volume or area is proportional to bytes (test).
- **D2. Generated statements.** Every sentence with a fact about data comes from the data on the
  page, and no fixed sentence can contradict a document (test: `web/src/honesty.test.tsx`).
- **D3. Numbers agree.** The same quantity has the same number everywhere, with its unit and a
  source the reader can open.
- **D4. Samples and own reports are labelled.** Sample data never looks like a result. A report of
  the reader is marked as such on every view.
- **D5. Missing is not zero.** A value that is absent, not measured, withheld or still loading says
  so. A pending finding reads "report pending", without a detail or a hint.
- **D6. Limits are told.** The page says what was not tested, where it says what was.

## R. Reading and use

- **R1. Contrast.** Text and controls pass WCAG AA in both themes, text over moving water against the
  lightest and the darkest colour that can appear behind it (test for fixed pairs).
- **R2. One meaning for orange.** Orange means "needs attention" everywhere and is used for nothing
  else. Status is also told by shape or text, and stays distinct under simulated deuteranopia and
  protanopia (test).
- **R3. Keyboard and screen reader.** Every control can be reached and used, focus is visible, the
  order makes sense, and the accessibility scan has no violation (test).
- **R4. Nothing clips.** No text or control is cut off, overlaps or scrolls sideways without saying
  so, at any size (test).
- **R5. Labels and units.** Every chart, axis, colour and control is labelled in plain words. A
  technical word is explained where it first appears.
- **R6. Every state is designed.** Loading, ready, empty, error with its reason, and own report.
- **R7. Addresses.** Every page and view has its address, and survives a reload, a shared link and
  the back button (test).
- **R8. Plain copy.** Factual, short, no pun on water, no marketing word.

## C. One design

- **C1. Tokens.** Colour, type and spacing come from `web/src/design/` and the ramps of the water.
  Every tone of the water is one of the eight steps, dithered with the one Bayer matrix.
- **C2. From the surface to the deep.** The page runs from light blue at the top to deep water at
  the footer. Sections meet at a dithered wave edge, with the right colour on both sides in both
  themes.
- **C3. No page is a stranger.** The explorer, the guide and every state belong to the same site as
  the landing page.
- **C4. Water steps back.** No effect sits on a number, a label or a mark, or competes with it.

## B. Budgets (test)

- **B1.** JavaScript before the first hero frame at most 110 KB gzip, of which the water engine at
  most 14 KB. Fonts at most 70 KB.
- **B2.** First hero frame within 1.0 s at 1366x768. Layout shift at most 0.02.
- **B3.** Hero frame cost with software rendering at most 1.1 times the reference on the same
  machine, measured by hand.
- **B4.** Time-lapse frame time at the 95th percentile under four times slower processing: target one
  refresh (16.7 ms), limit two (33.4 ms).
- **B5.** No new runtime dependency. Artwork is original. Fonts are self-hosted under an open licence.
