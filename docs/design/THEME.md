# Tidewater theme

One idea holds the site together: fragmented is restless and warm, healthy is calm and blue. The
landing page has the sea of `web/src/water/` (ADR 0126) and goes down from its surface to the deep
water of the footer. Colours and type are defined once, in `web/src/design/tokens.ts` and
`web/src/design/base.css`; the ramps of the water are in `web/src/water/ramps.ts`. No other file
names a colour, with two exceptions in `web/src/story/story.css`: the dark ink on the pale faces of
the files, which is the same in both themes, and white on the blue ones.

UI copy is plain. No label or sentence uses a water word for anything but water, and none makes a pun.

## Rules

1. Data marks keep their meaning. The area of a block in the time-lapse and the volume of a file on
   the sea are proportional to bytes. No mark that carries data is bent for decoration.
2. Orange means "needs attention" and nothing else: files that are too small, a finding, a wrong
   result. Status is also told by an icon and in words.
3. Text and controls pass WCAG AA in both themes. Fixed pairs are checked by
   `web/scripts/check-contrast.ts`. Text on moving water is checked against every pixel behind it
   by `web/e2e/landing.spec.ts`. In the dark theme a panel has a contrast of at least 1.2 to the page
   around it.
4. Under `prefers-reduced-motion` nothing moves by itself, and every change of state is shown as a
   still picture. A button in the hero pauses the water for everyone else. Nothing is drawn while the tab is hidden or the drawing is off the screen.
5. No runtime dependency is added for the look, and the artwork is original.
6. The budgets are tested on the built site (`web/e2e/landing-budgets.spec.ts`, `web/e2e/budgets.spec.ts`, ADR 0128).

## Palette

`depth 1` to `depth 5` are the sections of a page, from the surface to the deep.

<!-- palette:start -->

| Token | Light | Dark |
| --- | --- | --- |
| `bg` | `#e6f5ff` | `#062547` |
| `surface` | `#f6fcff` | `#0c3d70` |
| `border` | `#a9d6f3` | `#14497a` |
| `borderStrong` | `#3f7196` | `#6fa9d2` |
| `text` | `#052a52` | `#eaf7ff` |
| `textMuted` | `#2c5478` | `#a9cfe9` |
| `accent` | `#0b5798` | `#8fd0f6` |
| `focus` | `#052a52` | `#eaf7ff` |
| `fill` | `#0b4f8f` | `#5fa9e0` |
| `critical` | `#b8431a` | `#ff9e66` |
| `userBg` | `#c3e6fb` | `#0b4f8f` |
| `userText` | `#052a52` | `#eaf7ff` |
| `depth 1` | `#e6f5ff` | `#07305c` |
| `depth 2` | `#d5edfd` | `#062b54` |
| `depth 3` | `#c3e6fb` | `#06264b` |
| `depth 4` | `#b0ddf8` | `#052142` |
| `depth 5` | `#9dd5f6` | `#041c39` |

<!-- palette:end -->

### What the colours of results mean

| Result                           | Colour             | Icon                           |
| -------------------------------- | ------------------ | ------------------------------ |
| Pass, a bug that was caught      | filled with `fill` | check                          |
| Finding, a miss, a wrong step    | `critical`         | alert triangle                 |
| Everything that is not a verdict | outline of `fill`  | an icon of its own, and a word |

Only a pass is a filled blue square without a word, so nothing else can be taken for one. A file in
the time-lapse has two colours, too small and well-sized, which are those of the files on the sea; a
notch at its top says that delete files apply to it. Predicted values are an outline and measured
values are filled, in one colour. The contrast script checks that `fill` and `critical` stay apart for
full colour vision and under simulated deuteranopia and protanopia (Machado, Oliveira and Fernandes
2009, severity 1.0), as distance in OKLab times 100, with a bound of 12 and of 8 under simulation.

### Measured contrast

Printed by `node scripts/check-contrast.ts` in `web/`, which exits 1 on a failure.
`web/src/design/contrast.test.ts` runs the same checks. Text needs 4.5:1, graphics 3:1.

<!-- contrast:start -->

| Theme | Check | Pair | Measured | Required | Result |
|---|---|---|---|---|---|
| light | text contrast | text on bg | 12.93 | at least 4.50 | pass |
| light | text contrast | textMuted on bg | 7.13 | at least 4.50 | pass |
| light | text contrast | accent on bg | 6.67 | at least 4.50 | pass |
| light | text contrast | text on surface | 13.90 | at least 4.50 | pass |
| light | text contrast | textMuted on surface | 7.67 | at least 4.50 | pass |
| light | text contrast | accent on surface | 7.17 | at least 4.50 | pass |
| light | text contrast | text on depth 1 | 12.93 | at least 4.50 | pass |
| light | text contrast | textMuted on depth 1 | 7.13 | at least 4.50 | pass |
| light | text contrast | accent on depth 1 | 6.67 | at least 4.50 | pass |
| light | text contrast | text on depth 2 | 11.90 | at least 4.50 | pass |
| light | text contrast | textMuted on depth 2 | 6.56 | at least 4.50 | pass |
| light | text contrast | accent on depth 2 | 6.13 | at least 4.50 | pass |
| light | text contrast | text on depth 3 | 10.98 | at least 4.50 | pass |
| light | text contrast | textMuted on depth 3 | 6.06 | at least 4.50 | pass |
| light | text contrast | accent on depth 3 | 5.66 | at least 4.50 | pass |
| light | text contrast | text on depth 4 | 9.97 | at least 4.50 | pass |
| light | text contrast | textMuted on depth 4 | 5.50 | at least 4.50 | pass |
| light | text contrast | accent on depth 4 | 5.14 | at least 4.50 | pass |
| light | text contrast | text on depth 5 | 9.10 | at least 4.50 | pass |
| light | text contrast | textMuted on depth 5 | 5.02 | at least 4.50 | pass |
| light | text contrast | accent on depth 5 | 4.69 | at least 4.50 | pass |
| light | text contrast | userText on userBg | 10.98 | at least 4.50 | pass |
| light | graphic contrast | borderStrong on bg | 4.70 | at least 3.00 | pass |
| light | graphic contrast | focus on bg | 12.93 | at least 3.00 | pass |
| light | graphic contrast | fill on bg | 7.46 | at least 3.00 | pass |
| light | graphic contrast | critical on bg | 4.89 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on surface | 5.05 | at least 3.00 | pass |
| light | graphic contrast | focus on surface | 13.90 | at least 3.00 | pass |
| light | graphic contrast | fill on surface | 8.02 | at least 3.00 | pass |
| light | graphic contrast | critical on surface | 5.26 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on depth 1 | 4.70 | at least 3.00 | pass |
| light | graphic contrast | focus on depth 1 | 12.93 | at least 3.00 | pass |
| light | graphic contrast | fill on depth 1 | 7.46 | at least 3.00 | pass |
| light | graphic contrast | critical on depth 1 | 4.89 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on depth 2 | 4.33 | at least 3.00 | pass |
| light | graphic contrast | focus on depth 2 | 11.90 | at least 3.00 | pass |
| light | graphic contrast | fill on depth 2 | 6.86 | at least 3.00 | pass |
| light | graphic contrast | critical on depth 2 | 4.50 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on depth 3 | 3.99 | at least 3.00 | pass |
| light | graphic contrast | focus on depth 3 | 10.98 | at least 3.00 | pass |
| light | graphic contrast | fill on depth 3 | 6.34 | at least 3.00 | pass |
| light | graphic contrast | critical on depth 3 | 4.16 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on depth 4 | 3.62 | at least 3.00 | pass |
| light | graphic contrast | focus on depth 4 | 9.97 | at least 3.00 | pass |
| light | graphic contrast | fill on depth 4 | 5.75 | at least 3.00 | pass |
| light | graphic contrast | critical on depth 4 | 3.77 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on depth 5 | 3.31 | at least 3.00 | pass |
| light | graphic contrast | focus on depth 5 | 9.10 | at least 3.00 | pass |
| light | graphic contrast | fill on depth 5 | 5.25 | at least 3.00 | pass |
| light | graphic contrast | critical on depth 5 | 3.44 | at least 3.00 | pass |
| light | results apart | fill and critical, full color vision | 29.33 | at least 12.00 | pass |
| light | results apart | fill and critical, deuteranopia | 27.11 | at least 8.00 | pass |
| light | results apart | fill and critical, protanopia | 19.50 | at least 8.00 | pass |
| dark | text contrast | text on bg | 14.12 | at least 4.50 | pass |
| dark | text contrast | textMuted on bg | 9.38 | at least 4.50 | pass |
| dark | text contrast | accent on bg | 9.18 | at least 4.50 | pass |
| dark | text contrast | text on surface | 10.04 | at least 4.50 | pass |
| dark | text contrast | textMuted on surface | 6.67 | at least 4.50 | pass |
| dark | text contrast | accent on surface | 6.53 | at least 4.50 | pass |
| dark | text contrast | text on depth 1 | 12.13 | at least 4.50 | pass |
| dark | text contrast | textMuted on depth 1 | 8.06 | at least 4.50 | pass |
| dark | text contrast | accent on depth 1 | 7.89 | at least 4.50 | pass |
| dark | text contrast | text on depth 2 | 12.99 | at least 4.50 | pass |
| dark | text contrast | textMuted on depth 2 | 8.63 | at least 4.50 | pass |
| dark | text contrast | accent on depth 2 | 8.45 | at least 4.50 | pass |
| dark | text contrast | text on depth 3 | 13.88 | at least 4.50 | pass |
| dark | text contrast | textMuted on depth 3 | 9.22 | at least 4.50 | pass |
| dark | text contrast | accent on depth 3 | 9.03 | at least 4.50 | pass |
| dark | text contrast | text on depth 4 | 14.77 | at least 4.50 | pass |
| dark | text contrast | textMuted on depth 4 | 9.82 | at least 4.50 | pass |
| dark | text contrast | accent on depth 4 | 9.61 | at least 4.50 | pass |
| dark | text contrast | text on depth 5 | 15.64 | at least 4.50 | pass |
| dark | text contrast | textMuted on depth 5 | 10.39 | at least 4.50 | pass |
| dark | text contrast | accent on depth 5 | 10.18 | at least 4.50 | pass |
| dark | text contrast | userText on userBg | 7.61 | at least 4.50 | pass |
| dark | graphic contrast | borderStrong on bg | 6.07 | at least 3.00 | pass |
| dark | graphic contrast | focus on bg | 14.12 | at least 3.00 | pass |
| dark | graphic contrast | fill on bg | 6.04 | at least 3.00 | pass |
| dark | graphic contrast | critical on bg | 7.58 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on surface | 4.32 | at least 3.00 | pass |
| dark | graphic contrast | focus on surface | 10.04 | at least 3.00 | pass |
| dark | graphic contrast | fill on surface | 4.30 | at least 3.00 | pass |
| dark | graphic contrast | critical on surface | 5.39 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on depth 1 | 5.22 | at least 3.00 | pass |
| dark | graphic contrast | focus on depth 1 | 12.13 | at least 3.00 | pass |
| dark | graphic contrast | fill on depth 1 | 5.19 | at least 3.00 | pass |
| dark | graphic contrast | critical on depth 1 | 6.51 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on depth 2 | 5.59 | at least 3.00 | pass |
| dark | graphic contrast | focus on depth 2 | 12.99 | at least 3.00 | pass |
| dark | graphic contrast | fill on depth 2 | 5.56 | at least 3.00 | pass |
| dark | graphic contrast | critical on depth 2 | 6.98 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on depth 3 | 5.97 | at least 3.00 | pass |
| dark | graphic contrast | focus on depth 3 | 13.88 | at least 3.00 | pass |
| dark | graphic contrast | fill on depth 3 | 5.94 | at least 3.00 | pass |
| dark | graphic contrast | critical on depth 3 | 7.45 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on depth 4 | 6.36 | at least 3.00 | pass |
| dark | graphic contrast | focus on depth 4 | 14.77 | at least 3.00 | pass |
| dark | graphic contrast | fill on depth 4 | 6.32 | at least 3.00 | pass |
| dark | graphic contrast | critical on depth 4 | 7.93 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on depth 5 | 6.73 | at least 3.00 | pass |
| dark | graphic contrast | focus on depth 5 | 15.64 | at least 3.00 | pass |
| dark | graphic contrast | fill on depth 5 | 6.70 | at least 3.00 | pass |
| dark | graphic contrast | critical on depth 5 | 8.40 | at least 3.00 | pass |
| dark | surface apart | surface on depth 1 | 1.21 | at least 1.20 | pass |
| dark | surface apart | surface on depth 2 | 1.29 | at least 1.20 | pass |
| dark | surface apart | surface on depth 3 | 1.38 | at least 1.20 | pass |
| dark | surface apart | surface on depth 4 | 1.47 | at least 1.20 | pass |
| dark | surface apart | surface on depth 5 | 1.56 | at least 1.20 | pass |
| dark | results apart | fill and critical, full color vision | 25.65 | at least 12.00 | pass |
| dark | results apart | fill and critical, deuteranopia | 23.64 | at least 8.00 | pass |
| dark | results apart | fill and critical, protanopia | 18.14 | at least 8.00 | pass |

<!-- contrast:end -->

## Type

| Role    | Face                                        | Use                                           |
| ------- | ------------------------------------------- | --------------------------------------------- |
| Display | Anybody, weight 750, width 112.5 percent    | the name, headlines, the one number of a view |
| Text    | Hanken Grotesk, weights 400 to 700          | everything else                               |
| Code    | the monospaced face of the reader's machine | commands, file names, ids                     |

The canvas draws the headline with the width of the display face only (`web/src/water/headline.ts`).
A rule that sets the size of a headline must not repeat its family, weight and width: the minifier
folds them into a shorthand that browsers reject. A browser test reads the built style sheet.

### Font files

Both are the Latin subsets that Google Fonts serves, unchanged, under the SIL Open Font License 1.1.
The licence is beside each file in `web/src/design/fonts/`.

| File                           | Bytes  | Source                                                 | SHA-256                                                            |
| ------------------------------ | ------ | ------------------------------------------------------ | ------------------------------------------------------------------ |
| `Anybody-Display.woff2`        | 24,344 | Google Fonts, Anybody v13, `wdth` 112.5 and `wght` 750 | `4726a6eedfae14421216d1b64894179670a1a8a208fc6f691fa3fcefbb6060b2` |
| `HankenGrotesk-Variable.woff2` | 34,704 | Google Fonts, Hanken Grotesk v12, `wght` 400 to 700    | `e9201eddf1d41d0b62253295d869ce3cf65768f7102b797f02c7f8c876b4a9d5` |

## Shared parts

**Shell.** Every page has the header, the menu of the phone and the footer of `web/src/shell/`, and the
sections of one page are cut apart by the same dithered edge, each a little deeper than the one before.

**Mark.** Three stacked wave lines on a 32 px grid in the text colour. The favicon is the same three
paths, pale on a deep blue tile, written as a data URL by `web/src/shell/favicon.ts`, so the mark has
one definition.

**Basin.** The time-lapse of the landing page and of the explorer is one drawing (`web/src/basin/`). The
water of a partition stands at its bytes, a file is a block whose area is its bytes to within one cell,
and a moment looks the same however the reader came to it.

**Steps.** The story of the landing page and a run of the matrix are one component
(`web/src/story/Stepped.tsx`): the steps as a list, and beside it the picture of the step that is shown.

**Your report.** A bar over the views says whose data is shown. A live run of the reader's own machine
has an orange border, its time and its commit, so that it is never taken for the published evidence.

## Motion

Only the sea, the files on it and the time-lapse move. `base.css` turns every animation and transition
off under `prefers-reduced-motion: reduce`, and the time-lapse then starts paused.
