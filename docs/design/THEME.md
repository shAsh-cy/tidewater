# Tidewater theme

One idea holds the site together: fragmented is restless and warm, healthy is calm and blue. The
landing page has the sea of `web/src/water/` (ADR 0126) and goes down from its surface to the deep
water of the footer. Colour, type and spacing are defined once, in `web/src/design/tokens.ts` and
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
6. The budgets are tested on the built site (`web/e2e/landing-budgets.spec.ts`, ADR 0128).

## Palette

`depth 1` to `depth 5` are the pages of the landing sections, from the surface to the deep.

<!-- palette:start -->

| Token | Light | Dark |
| --- | --- | --- |
| `bg` | `#e6f5ff` | `#062547` |
| `surface` | `#f6fcff` | `#0c3d70` |
| `surfaceRaised` | `#e0f2fd` | `#0a3563` |
| `border` | `#a9d6f3` | `#14497a` |
| `borderStrong` | `#3f7196` | `#6fa9d2` |
| `text` | `#052a52` | `#eaf7ff` |
| `textMuted` | `#2c5478` | `#a9cfe9` |
| `accent` | `#0b5798` | `#8fd0f6` |
| `accentText` | `#f4fbff` | `#04142b` |
| `focus` | `#052a52` | `#eaf7ff` |
| `sizeTiny` | `#d5652a` | `#ffe2c7` |
| `sizeSmall` | `#b8431a` | `#ff9e66` |
| `sizeNear` | `#0b4f8f` | `#5fa9e0` |
| `sizeOver` | `#042a52` | `#4a8fc9` |
| `sizeTinyMuted` | `#8a8179` | `#dcdad8` |
| `sizeSmallMuted` | `#6f6a66` | `#b3b0ae` |
| `sizeNearMuted` | `#4c5a68` | `#8f9ba6` |
| `sizeOverMuted` | `#2c3744` | `#7a8896` |
| `sedimentDark` | `#052a52` | `#041730` |
| `sedimentLight` | `#ffffff` | `#ffffff` |
| `good` | `#0a5cb0` | `#62bcf7` |
| `warning` | `#463700` | `#f0dc82` |
| `critical` | `#b8431a` | `#ff9e66` |
| `neutral` | `#5a5d62` | `#b4b2ae` |
| `userBg` | `#c3e6fb` | `#0b4f8f` |
| `userText` | `#052a52` | `#eaf7ff` |
| `seriesA` | `#08406f` | `#b9e3fb` |
| `seriesB` | `#2380c4` | `#4d9ad6` |
| `depth 1` | `#e6f5ff` | `#07305c` |
| `depth 2` | `#d5edfd` | `#062b54` |
| `depth 3` | `#c3e6fb` | `#06264b` |
| `depth 4` | `#b0ddf8` | `#052142` |
| `depth 5` | `#9dd5f6` | `#041c39` |

<!-- palette:end -->

### File size scale of the explorer

The time-lapse of the explorer colours a file by its size against the target, in four classes. The
two that are too small are orange, the class at about the target size and the one above it blue. Each
class is darker than the one before it. Partitions that are not highlighted use the muted set. The
time-lapse of the landing page has two classes, too small and well-sized, in the colours of the
files on the sea.

### Status colours

| Status      | Token      | Icon                     | Used for                                       |
| ----------- | ---------- | ------------------------ | ---------------------------------------------- |
| Pass        | `good`     | check                    | a cell that passed, a detected bug             |
| Finding     | `critical` | alert triangle           | a finding, a violation, a missed bug, an error |
| Unsupported | `warning`  | circle with a bar across | unsupported, observed, other violations        |
| Not run     | `neutral`  | circle with a dash       | not run, not exercised, notes                  |

The contrast script checks all six pairs of the four colours for full colour vision and under
simulated deuteranopia and protanopia (Machado, Oliveira and Fernandes 2009, severity 1.0), as
distance in OKLab times 100. The bound is 8 under simulation and 12 for full colour vision.
`seriesA` is for predicted and `seriesB` for measured values; both are blue and differ in lightness.

### Measured contrast

Printed by `node scripts/check-contrast.ts` in `web/`, which exits 1 on a failure.
`web/src/design/contrast.test.ts` runs the same checks. Text needs 4.5:1, graphics 3:1. "at most"
rows are upper bounds for decoration.

<!-- contrast:start -->

| Theme | Check | Pair | Measured | Required | Result |
|---|---|---|---|---|---|
| light | text contrast | text on bg | 12.93 | at least 4.50 | pass |
| light | text contrast | text on surface | 13.90 | at least 4.50 | pass |
| light | text contrast | text on surfaceRaised | 12.53 | at least 4.50 | pass |
| light | text contrast | textMuted on bg | 7.13 | at least 4.50 | pass |
| light | text contrast | textMuted on surface | 7.67 | at least 4.50 | pass |
| light | text contrast | textMuted on surfaceRaised | 6.91 | at least 4.50 | pass |
| light | text contrast | accent on bg | 6.67 | at least 4.50 | pass |
| light | text contrast | accent on surface | 7.17 | at least 4.50 | pass |
| light | text contrast | accent on surfaceRaised | 6.46 | at least 4.50 | pass |
| light | text contrast | accentText on accent | 7.10 | at least 4.50 | pass |
| light | text contrast | userText on userBg | 10.98 | at least 4.50 | pass |
| light | text contrast | good on surface | 6.40 | at least 4.50 | pass |
| light | text contrast | good on surfaceRaised | 5.77 | at least 4.50 | pass |
| light | text contrast | warning on surface | 11.23 | at least 4.50 | pass |
| light | text contrast | warning on surfaceRaised | 10.12 | at least 4.50 | pass |
| light | text contrast | critical on surface | 5.26 | at least 4.50 | pass |
| light | text contrast | critical on surfaceRaised | 4.74 | at least 4.50 | pass |
| light | text contrast | neutral on surface | 6.39 | at least 4.50 | pass |
| light | text contrast | neutral on surfaceRaised | 5.76 | at least 4.50 | pass |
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
| light | graphic contrast | borderStrong on bg | 4.70 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on surface | 5.05 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on surfaceRaised | 4.56 | at least 3.00 | pass |
| light | graphic contrast | focus on bg | 12.93 | at least 3.00 | pass |
| light | graphic contrast | focus on surface | 13.90 | at least 3.00 | pass |
| light | graphic contrast | focus on surfaceRaised | 12.53 | at least 3.00 | pass |
| light | graphic contrast | seriesA on surface | 10.28 | at least 3.00 | pass |
| light | graphic contrast | seriesA on surfaceRaised | 9.27 | at least 3.00 | pass |
| light | graphic contrast | seriesB on surface | 4.09 | at least 3.00 | pass |
| light | graphic contrast | seriesB on surfaceRaised | 3.69 | at least 3.00 | pass |
| light | graphic contrast | sizeTiny on surfaceRaised | 3.20 | at least 3.00 | pass |
| light | graphic contrast | sizeTiny on surface | 3.54 | at least 3.00 | pass |
| light | graphic contrast | sizeSmall on surfaceRaised | 4.74 | at least 3.00 | pass |
| light | graphic contrast | sizeSmall on surface | 5.26 | at least 3.00 | pass |
| light | graphic contrast | sizeNear on surfaceRaised | 7.23 | at least 3.00 | pass |
| light | graphic contrast | sizeNear on surface | 8.02 | at least 3.00 | pass |
| light | graphic contrast | sizeOver on surfaceRaised | 12.54 | at least 3.00 | pass |
| light | graphic contrast | sizeOver on surface | 13.91 | at least 3.00 | pass |
| light | graphic contrast | sizeTinyMuted on surfaceRaised | 3.33 | at least 3.00 | pass |
| light | graphic contrast | sizeTinyMuted on surface | 3.69 | at least 3.00 | pass |
| light | graphic contrast | sizeSmallMuted on surfaceRaised | 4.65 | at least 3.00 | pass |
| light | graphic contrast | sizeSmallMuted on surface | 5.16 | at least 3.00 | pass |
| light | graphic contrast | sizeNearMuted on surfaceRaised | 6.16 | at least 3.00 | pass |
| light | graphic contrast | sizeNearMuted on surface | 6.83 | at least 3.00 | pass |
| light | graphic contrast | sizeOverMuted on surfaceRaised | 10.53 | at least 3.00 | pass |
| light | graphic contrast | sizeOverMuted on surface | 11.68 | at least 3.00 | pass |
| light | decoration | backdrop wave on bg | 1.17 | at most 1.35 | pass |
| light | size scale | sizeTiny lighter than sizeSmall | 1.48 | at least 1.25 | pass |
| light | size scale | sizeSmall lighter than sizeNear | 1.52 | at least 1.25 | pass |
| light | size scale | sizeNear lighter than sizeOver | 1.73 | at least 1.25 | pass |
| light | size scale | sizeTinyMuted lighter than sizeSmallMuted | 1.40 | at least 1.25 | pass |
| light | size scale | sizeSmallMuted lighter than sizeNearMuted | 1.32 | at least 1.25 | pass |
| light | size scale | sizeNearMuted lighter than sizeOverMuted | 1.71 | at least 1.25 | pass |
| light | size scale | sizeTinyMuted has less color than sizeTiny | 1.62 | at most 15.76 | pass |
| light | size scale | sizeSmallMuted has less color than sizeSmall | 0.88 | at most 15.99 | pass |
| light | size scale | sizeNearMuted has less color than sizeNear | 2.88 | at most 12.28 | pass |
| light | size scale | sizeOverMuted has less color than sizeOver | 2.74 | at most 8.38 | pass |
| light | size scale | muted set has under half the color | 8.12 | at most 26.20 | pass |
| light | texture | surface line on sizeTiny | 3.92 | at least 3.00 | pass |
| light | texture | grain on sizeTiny | 1.70 | at least 1.60 | pass |
| light | texture | grain on sizeTiny stays quiet | 1.70 | at most 2.00 | pass |
| light | texture | surface line on sizeSmall | 5.45 | at least 3.00 | pass |
| light | texture | grain on sizeSmall | 1.71 | at least 1.60 | pass |
| light | texture | grain on sizeSmall stays quiet | 1.71 | at most 2.00 | pass |
| light | texture | surface line on sizeNear | 8.30 | at least 3.00 | pass |
| light | texture | grain on sizeNear | 1.71 | at least 1.60 | pass |
| light | texture | grain on sizeNear stays quiet | 1.71 | at most 2.00 | pass |
| light | texture | surface line on sizeOver | 14.40 | at least 3.00 | pass |
| light | texture | grain on sizeOver | 1.72 | at least 1.60 | pass |
| light | texture | grain on sizeOver stays quiet | 1.72 | at most 2.00 | pass |
| light | texture | surface line on sizeTinyMuted | 3.82 | at least 3.00 | pass |
| light | texture | grain on sizeTinyMuted | 1.36 | at least 1.30 | pass |
| light | texture | grain on sizeTinyMuted stays quiet | 1.36 | at most 2.00 | pass |
| light | texture | surface line on sizeSmallMuted | 5.34 | at least 3.00 | pass |
| light | texture | grain on sizeSmallMuted | 1.35 | at least 1.30 | pass |
| light | texture | grain on sizeSmallMuted stays quiet | 1.35 | at most 2.00 | pass |
| light | texture | surface line on sizeNearMuted | 7.07 | at least 3.00 | pass |
| light | texture | grain on sizeNearMuted | 1.35 | at least 1.30 | pass |
| light | texture | grain on sizeNearMuted stays quiet | 1.35 | at most 2.00 | pass |
| light | texture | surface line on sizeOverMuted | 12.09 | at least 3.00 | pass |
| light | texture | grain on sizeOverMuted | 1.36 | at least 1.30 | pass |
| light | texture | grain on sizeOverMuted stays quiet | 1.36 | at most 2.00 | pass |
| light | status colors apart | good and warning, full color vision | 25.87 | at least 12.00 | pass |
| light | status colors apart | good and warning, deuteranopia | 25.19 | at least 8.00 | pass |
| light | status colors apart | good and warning, protanopia | 26.95 | at least 8.00 | pass |
| light | status colors apart | good and critical, full color vision | 30.16 | at least 12.00 | pass |
| light | status colors apart | good and critical, deuteranopia | 27.56 | at least 8.00 | pass |
| light | status colors apart | good and critical, protanopia | 22.73 | at least 8.00 | pass |
| light | status colors apart | good and neutral, full color vision | 14.27 | at least 12.00 | pass |
| light | status colors apart | good and neutral, deuteranopia | 14.95 | at least 8.00 | pass |
| light | status colors apart | good and neutral, protanopia | 13.40 | at least 8.00 | pass |
| light | status colors apart | warning and critical, full color vision | 23.63 | at least 12.00 | pass |
| light | status colors apart | warning and critical, deuteranopia | 20.92 | at least 8.00 | pass |
| light | status colors apart | warning and critical, protanopia | 13.12 | at least 8.00 | pass |
| light | status colors apart | warning and neutral, full color vision | 15.56 | at least 12.00 | pass |
| light | status colors apart | warning and neutral, deuteranopia | 15.11 | at least 8.00 | pass |
| light | status colors apart | warning and neutral, protanopia | 16.58 | at least 8.00 | pass |
| light | status colors apart | critical and neutral, full color vision | 17.79 | at least 12.00 | pass |
| light | status colors apart | critical and neutral, deuteranopia | 14.06 | at least 8.00 | pass |
| light | status colors apart | critical and neutral, protanopia | 9.73 | at least 8.00 | pass |
| light | diverging pair apart | seriesA and seriesB, full color vision | 21.88 | at least 12.00 | pass |
| light | diverging pair apart | seriesA and seriesB, deuteranopia | 21.49 | at least 8.00 | pass |
| light | diverging pair apart | seriesA and seriesB, protanopia | 22.84 | at least 8.00 | pass |
| dark | text contrast | text on bg | 14.12 | at least 4.50 | pass |
| dark | text contrast | text on surface | 10.04 | at least 4.50 | pass |
| dark | text contrast | text on surfaceRaised | 11.31 | at least 4.50 | pass |
| dark | text contrast | textMuted on bg | 9.38 | at least 4.50 | pass |
| dark | text contrast | textMuted on surface | 6.67 | at least 4.50 | pass |
| dark | text contrast | textMuted on surfaceRaised | 7.51 | at least 4.50 | pass |
| dark | text contrast | accent on bg | 9.18 | at least 4.50 | pass |
| dark | text contrast | accent on surface | 6.53 | at least 4.50 | pass |
| dark | text contrast | accent on surfaceRaised | 7.36 | at least 4.50 | pass |
| dark | text contrast | accentText on accent | 10.98 | at least 4.50 | pass |
| dark | text contrast | userText on userBg | 7.61 | at least 4.50 | pass |
| dark | text contrast | good on surface | 5.25 | at least 4.50 | pass |
| dark | text contrast | good on surfaceRaised | 5.91 | at least 4.50 | pass |
| dark | text contrast | warning on surface | 7.96 | at least 4.50 | pass |
| dark | text contrast | warning on surfaceRaised | 8.97 | at least 4.50 | pass |
| dark | text contrast | critical on surface | 5.39 | at least 4.50 | pass |
| dark | text contrast | critical on surfaceRaised | 6.07 | at least 4.50 | pass |
| dark | text contrast | neutral on surface | 5.17 | at least 4.50 | pass |
| dark | text contrast | neutral on surfaceRaised | 5.83 | at least 4.50 | pass |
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
| dark | surface apart | surface on depth 1 | 1.21 | at least 1.20 | pass |
| dark | surface apart | surface on depth 2 | 1.29 | at least 1.20 | pass |
| dark | graphic contrast | borderStrong on bg | 6.07 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on surface | 4.32 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on surfaceRaised | 4.86 | at least 3.00 | pass |
| dark | graphic contrast | focus on bg | 14.12 | at least 3.00 | pass |
| dark | graphic contrast | focus on surface | 10.04 | at least 3.00 | pass |
| dark | graphic contrast | focus on surfaceRaised | 11.31 | at least 3.00 | pass |
| dark | graphic contrast | seriesA on surface | 8.06 | at least 3.00 | pass |
| dark | graphic contrast | seriesA on surfaceRaised | 9.07 | at least 3.00 | pass |
| dark | graphic contrast | seriesB on surface | 3.60 | at least 3.00 | pass |
| dark | graphic contrast | seriesB on surfaceRaised | 4.06 | at least 3.00 | pass |
| dark | graphic contrast | sizeTiny on surfaceRaised | 9.96 | at least 3.00 | pass |
| dark | graphic contrast | sizeTiny on surface | 8.84 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmall on surfaceRaised | 6.07 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmall on surface | 5.39 | at least 3.00 | pass |
| dark | graphic contrast | sizeNear on surfaceRaised | 4.84 | at least 3.00 | pass |
| dark | graphic contrast | sizeNear on surface | 4.30 | at least 3.00 | pass |
| dark | graphic contrast | sizeOver on surfaceRaised | 3.56 | at least 3.00 | pass |
| dark | graphic contrast | sizeOver on surface | 3.16 | at least 3.00 | pass |
| dark | graphic contrast | sizeTinyMuted on surfaceRaised | 8.85 | at least 3.00 | pass |
| dark | graphic contrast | sizeTinyMuted on surface | 7.86 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmallMuted on surfaceRaised | 5.72 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmallMuted on surface | 5.08 | at least 3.00 | pass |
| dark | graphic contrast | sizeNearMuted on surfaceRaised | 4.35 | at least 3.00 | pass |
| dark | graphic contrast | sizeNearMuted on surface | 3.86 | at least 3.00 | pass |
| dark | graphic contrast | sizeOverMuted on surfaceRaised | 3.40 | at least 3.00 | pass |
| dark | graphic contrast | sizeOverMuted on surface | 3.02 | at least 3.00 | pass |
| dark | decoration | backdrop wave on bg | 1.27 | at most 1.35 | pass |
| dark | size scale | sizeTiny lighter than sizeSmall | 1.64 | at least 1.25 | pass |
| dark | size scale | sizeSmall lighter than sizeNear | 1.25 | at least 1.25 | pass |
| dark | size scale | sizeNear lighter than sizeOver | 1.36 | at least 1.25 | pass |
| dark | size scale | sizeTinyMuted lighter than sizeSmallMuted | 1.55 | at least 1.25 | pass |
| dark | size scale | sizeSmallMuted lighter than sizeNearMuted | 1.31 | at least 1.25 | pass |
| dark | size scale | sizeNearMuted lighter than sizeOverMuted | 1.28 | at least 1.25 | pass |
| dark | size scale | sizeTinyMuted has less color than sizeTiny | 0.35 | at most 4.80 | pass |
| dark | size scale | sizeSmallMuted has less color than sizeSmall | 0.45 | at most 13.62 | pass |
| dark | size scale | sizeNearMuted has less color than sizeNear | 2.13 | at most 10.96 | pass |
| dark | size scale | sizeOverMuted has less color than sizeOver | 2.68 | at most 11.23 | pass |
| dark | size scale | muted set has under half the color | 5.60 | at most 20.31 | pass |
| dark | texture | surface line on sizeTiny | 14.49 | at least 3.00 | pass |
| dark | texture | grain on sizeTiny | 1.71 | at least 1.60 | pass |
| dark | texture | grain on sizeTiny stays quiet | 1.71 | at most 2.00 | pass |
| dark | texture | surface line on sizeSmall | 8.83 | at least 3.00 | pass |
| dark | texture | grain on sizeSmall | 1.70 | at least 1.60 | pass |
| dark | texture | grain on sizeSmall stays quiet | 1.70 | at most 2.00 | pass |
| dark | texture | surface line on sizeNear | 7.04 | at least 3.00 | pass |
| dark | texture | grain on sizeNear | 1.70 | at least 1.60 | pass |
| dark | texture | grain on sizeNear stays quiet | 1.70 | at most 2.00 | pass |
| dark | texture | surface line on sizeOver | 5.18 | at least 3.00 | pass |
| dark | texture | grain on sizeOver | 1.72 | at least 1.60 | pass |
| dark | texture | grain on sizeOver stays quiet | 1.72 | at most 2.00 | pass |
| dark | texture | surface line on sizeTinyMuted | 12.87 | at least 3.00 | pass |
| dark | texture | grain on sizeTinyMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeTinyMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | texture | surface line on sizeSmallMuted | 8.32 | at least 3.00 | pass |
| dark | texture | grain on sizeSmallMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeSmallMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | texture | surface line on sizeNearMuted | 6.33 | at least 3.00 | pass |
| dark | texture | grain on sizeNearMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeNearMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | texture | surface line on sizeOverMuted | 4.95 | at least 3.00 | pass |
| dark | texture | grain on sizeOverMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeOverMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | status colors apart | good and warning, full color vision | 25.62 | at least 12.00 | pass |
| dark | status colors apart | good and warning, deuteranopia | 26.69 | at least 8.00 | pass |
| dark | status colors apart | good and warning, protanopia | 22.37 | at least 8.00 | pass |
| dark | status colors apart | good and critical, full color vision | 25.75 | at least 12.00 | pass |
| dark | status colors apart | good and critical, deuteranopia | 22.72 | at least 8.00 | pass |
| dark | status colors apart | good and critical, protanopia | 19.78 | at least 8.00 | pass |
| dark | status colors apart | good and neutral, full color vision | 12.66 | at least 12.00 | pass |
| dark | status colors apart | good and neutral, deuteranopia | 11.87 | at least 8.00 | pass |
| dark | status colors apart | good and neutral, protanopia | 10.49 | at least 8.00 | pass |
| dark | status colors apart | warning and critical, full color vision | 14.63 | at least 12.00 | pass |
| dark | status colors apart | warning and critical, deuteranopia | 10.05 | at least 8.00 | pass |
| dark | status colors apart | warning and critical, protanopia | 14.78 | at least 8.00 | pass |
| dark | status colors apart | warning and neutral, full color vision | 16.66 | at least 12.00 | pass |
| dark | status colors apart | warning and neutral, deuteranopia | 17.12 | at least 8.00 | pass |
| dark | status colors apart | warning and neutral, protanopia | 15.99 | at least 8.00 | pass |
| dark | status colors apart | critical and neutral, full color vision | 13.33 | at least 12.00 | pass |
| dark | status colors apart | critical and neutral, deuteranopia | 11.09 | at least 8.00 | pass |
| dark | status colors apart | critical and neutral, protanopia | 9.37 | at least 8.00 | pass |
| dark | diverging pair apart | seriesA and seriesB, full color vision | 23.96 | at least 12.00 | pass |
| dark | diverging pair apart | seriesA and seriesB, deuteranopia | 24.66 | at least 8.00 | pass |
| dark | diverging pair apart | seriesA and seriesB, protanopia | 22.58 | at least 8.00 | pass |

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

## Motifs of the explorer

These belong to the explorer until it is rebuilt.

| Motif            | Component                                         | Where                                                                                                       | Carries data      |
| ---------------- | ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- | ----------------- |
| Mark             | `Mark`, `Wordmark`                                | page header; the favicon is built from the same three paths (`faviconHref`)                                 | no                |
| Wave divider     | `WaveDivider` (a masked box; drift)               | top edge of the evidence strip (drifts), above each secondary section, above the footer                     | no                |
| Ripple           | `spawnRipple`, `installRipple` in `motion.ts`     | buttons, the theme toggle, tabs, matrix cells, the file button; the compaction ripple on the canvas overlay | no                |
| Tide gauge       | `TideGauge`                                       | evidence strip and time-lapse side panel                                                                    | yes: table health |
| Tide timeline    | `TideTimeline`                                    | the frame slider of the time-lapse                                                                          | yes               |
| Sediment texture | `TimelapseRenderer`                               | delete burden of a file on the canvas                                                                       | yes               |
| Loading shimmer  | `WaveShimmer` in the loading `StatePanel`         | every loading state                                                                                         | no                |
| Still water      | `StillWater` in the empty `StatePanel`            | every empty state                                                                                           | no                |
| Backdrop         | `Backdrop`                                        | along the bottom of the page, behind the footer                                                             | no                |

**Mark.** Three stacked wave lines on a 32 px grid, stroked in the accent color, or in
the text color on the landing page. The wordmark sets "Tidewater" beside it in the display face. The favicon is the
same three paths, pale on a deep blue tile, written as a data URL by
`web/src/shell/favicon.ts`, so the mark has one definition.

**Wave divider.** A box 8 px tall in the strong border color at 55 percent opacity, cut to a
sine of 48 px wavelength and 2 px amplitude by a mask that repeats one wavelength, `aria-hidden`.
The line is exactly as wide as its box, so no drawing reaches past the box or the page and the
wave is never stretched. The wave on the evidence strip is one wavelength shorter than its box,
drifts right by one wavelength in 16 s and fades out at both ends, so it stays inside the box.

**Ripple.** One implementation. `installRipple` puts one `pointerdown` listener on the document;
a press on an element marked `data-ripple` adds a ring at the pointer position that grows to reach
the farthest corner of the control and fades. The ring is an outline in the text color of the
control. `spawnRipple` is the same primitive called directly for the compaction ripple.

**Tide gauge.** A vertical glass 16 by 40 px whose water level is the fraction, drawn to scale
from the bottom with a line at the surface. Beside it, as text: the label, the value with its
unit, and what the value is a share of. It shows table health: the share of data bytes in
well-sized files. "Well-sized" is the size class the legend calls "1/2 to 1.5 times target"
(`WELL_SIZED` in `web/src/hero/scale.ts`). In the time-lapse the legend marks that class with
the word ("1/2 to 1.5 times target (well-sized)") and gives the target size in its first line;
in the strip, which has no legend beside it, the tooltip of the note states the range with the
target size. The selectors `heroHealth` (the frame on screen, side panel) and `finalHealth`
(the last frame, evidence strip) compute it from the scenario document; the strip tile links to
that file. Nothing in the gauge moves. At 520 px and narrower the strip tile is short: the
glass, the label and the value sit in the title row of the strip, and the file the value was read
from is on a line of its own under them. A row of its own for the tile pushed the first data of
the cost view off the first screen of a phone; the line for the file is paid for by rows that
stand closer together. What the value is a share of is then in the side panel of the time-lapse
only. The other rows of the strip give the whole name of their file at every width.

**Tide timeline.** The frame slider keeps its native range input, so arrow keys still step
through frames. Behind it: one tick per frame above the track; a longer, heavier mark below the
track at each frame where a compaction committed (the low-tide mark); and above the ticks a line
of the files the writers added in each frame, scaled to its peak (the swell). All three are read
from the frames (`web/src/hero/tide.ts`). The drawing has `role="img"` and a label that states
the peak and the compaction frames in words; the legend explains the line and the mark.

**Compaction ripple.** When playback advances onto a frame whose step is a committed compaction,
one ring expands over the canvas from the middle of a band the compaction changed (the highlighted
band if it changed, else the first). It is an outline 2 px wide with no fill, lasts 450 ms, and
is drawn in an overlay that takes no pointer events. No pixel of the picture is covered for
longer than the ring takes to pass it. It is not drawn when the user scrubs or under reduced
motion.

**Sediment texture.** The delete burden of a file is still the bottom share of its rectangle
equal to its share of deleted rows. The diagonal hatch is replaced by sediment: a 1 px line at
full strength along the top of the share (at least 3:1 against every fill; this is the quantity),
and under it rows of 2 px grains every 3 px, each row shifted against the last. The grain color
is the fill moved toward the ink until the two differ by 1.7:1 on the highlighted band and 1.35:1
on the others, so the texture is fine and quiet on every fill in both themes and quieter on muted
bands. The per-file numbers are in the file list of the side panel as before.

**Loading.** The loading panel shows its title and three wave lines of different lengths that
fade in turn. No spinner, no pulsing icon.

**Empty.** The empty panel shows still water under a low sun (a half disc on a horizon line and
three flat lines below it) beside the plain reason and the next action.

**Backdrop.** Two layered wave shapes, 96 px tall, along the bottom of the page behind the
footer, in the border color at 50 percent opacity. Measured against the page color it is at
most 1.35:1. Static. It is at the end of the page, not fixed to the window, so it never lies
behind a picture or a table. There is no other background.

## Motion

| Motion                                   | Property                                  | Duration and easing                   | Loop | Reduced motion |
| ---------------------------------------- | ----------------------------------------- | ------------------------------------- | ---- | -------------- |
| Ripple (controls and compaction)         | `transform: scale`, `opacity`             | 450 ms, ease-out                      | no   | not created    |
| Wave divider drift (evidence strip only) | `transform: translateX` by one wavelength | 16 s, linear                          | yes  | still          |
| Loading shimmer                          | `opacity` 0.35 to 0.9                     | 2.4 s, ease-in-out, lines 0.4 s apart | yes  | still at 0.6   |
| Toggle thumb                             | `transform: translateX`                   | 120 ms, ease                          | no   | instant        |

- Each animated element is an HTML box or the root of an SVG, never a child of one, so the
  compositor runs it.
- `base.css` turns every animation and transition off under `prefers-reduced-motion: reduce`. The
  ripple is also not created then (the store holds the preference), and the time-lapse starts
  paused as before.
- `installLoopGuard` in `motion.ts` sets `data-page-hidden` on the root element while the tab is
  hidden, and `data-offscreen` on every element marked `data-loop` while an
  `IntersectionObserver` reports it out of view. CSS pauses the animation under either.
- While the time-lapse plays, the root element carries `data-playing` (`web/src/shell/favicon.ts`) and
  the one decorative loop (the strip wave) rests. The picture is then the one thing
  that moves. Measured at 1366x768 under 4x CPU throttling, the loops of an earlier draft (strip wave and a wave on the gauge) running beside playback
  put the 95th-percentile frame time at 50 to 67 ms; resting, it meets the 33 ms budget. The
  loading shimmer is not paused by this, since a scenario can load while playback is on.
- The time-lapse itself steps every 600 ms as before, and each step now runs at the start of an
  animation frame (`frameAlignedTimers` in `web/src/hero/Player.ts`), so the page update and
  the canvas draw of a step share one frame. Nothing on the canvas animates.

## Open review items

<!-- open:start -->

The low findings of review round 10 (`docs/reviews/ui-round-10.md`), each with what the theme did
to it.

Fixed by the theme:

| Finding                                                             | What changed                                                                                                                                                                                                                       |
| ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L1, mobile matrix intro makes a claim the desktop does not          | The short intro now reads "Where it ran, the harness checked the invariants after every step; a cell that did not run says why."                                                                                                   |
| L2, bar scale unlabelled on mobile                                  | The "full width" label is no longer hidden at 520 px and below.                                                                                                                                                                    |
| L5, dark legend swatches too close                                  | New size scale. In both themes each class is darker than the one before, neighbors differ by at least 1.25:1, and the contrast script checks it for the focused and the muted set.                                                 |
| L6, dark skeleton bars barely visible                               | The skeleton is gone. Loading shows three wave lines in the muted text color, 4.5:1 or more on the panel in both themes.                                                                                                           |
| L8, hatching on muted bands competes with the highlighted band      | The sediment grain is held to 1.35:1 against its fill on muted bands and 1.7:1 on the highlighted band.                                                                                                                            |
| L24, missed row marked only by its pill                             | A missed row has a coral bar at its left edge: on the first cell of a table row, and on the card where rows are stacked. |

Not fixed, with the reason:

| Finding                                                             | Reason                                                                                                                                                                                                                             |
| ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L3, writer named two ways in one step list                          | Wording of the narration and of the harness documents. Outside a visual theme.                                                                                                                                                     |
| L4 and L10, raw parser or validator text as the error reason        | Needs a wording layer over two error sources, with tests per message. Not a theme change.                                                                                                                                          |
| L7, hero has almost no margin to the fold in two states | The margins are as they were. The tide timeline adds 12 px to the slider row and the legend one row; the sparkline gave 8 px back, and the picture now yields height when a notice or the report banner is shown. Measured at 1366x768: the hero ends at 758 px with no maintenance and at 762 px with an opened report, against 760 and 763 before. |
| L9, mobile time-lapse layout                                        | Five layout changes at 390 px (narration box, frame counter, label prefix, control position, touch wording). The theme left the mobile layout of the time-lapse as it was.                                                         |
| L11, rejected report shows only the rejection card                  | Behavior of the report loader, not appearance.                                                                                                                                                                                     |
| L12, engine pill and narration disagree                             | Needs a second field in the scenario document (who wrote, who maintained). The schema is not owned by the web app.                                                                                                                 |
| L13, semi-raw narration                                             | Narration wording. The data-honesty test pins what each sentence states, so a rewrite can now be checked, but it is a copy change.                                                                                                 |
| L14, "2.02 x floor" gives no sign the target was missed             | A new statement on a tile, to be derived from `benchmarks.json` and tested. Not part of the theme.                                                                                                                                 |
| L15, mobile strip omissions and ragged "unavailable" row            | On mobile, table health sits in the title row of the strip without its note; since review round 1 of the theme it names its source file there, and every row gives the whole file name. The omitted clause and the two-line layout of an unavailable row are unchanged. |
| L16, strip shows final numbers while the body is loading            | Loading state of the strip per view, a data-flow change.                                                                                                                                                                           |
| L17 to L19, matrix column fit, note wording, playback position      | Layout and wording of the matrix view. The theme changed its colors and icons only.                                                                                                                                                |
| L20 and L21, cost table wrapping at 1366 and raw cost text          | Wording and column rules of the cost view.                                                                                                                                                                                         |
| L22, very long mobile pages with no jump links                      | A navigation feature.                                                                                                                                                                                                              |
| L23, "other violation" segment hard to see in the light theme | Not improved. The light warning color became darker (`#6b4000`) so that it passes 4.5:1 as text; it is 18.7 from the pass color for full color vision and 13.5 under deuteranopia, but the segment is one twentieth of a short strip. A pattern on the segment is the fix and is not done. |
| L25, soak tiles rely on the label for the unit                      | Wording of five tiles and their tests.                                                                                                                                                                                             |
| L26, "at least 1 search" repeats on every detected row              | A change to the columns of a table.                                                                                                                                                                                                |

<!-- open:end -->
