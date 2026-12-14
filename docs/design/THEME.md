# Tidewater theme

The web app looks like it belongs to something called Tidewater: tides, ripples, water,
shoreline. The theme lives in color, type, a few drawn motifs and a little motion. UI copy stays
plain: no label, sentence or narration uses a water word for anything but water in the picture
legend ("textured share", "mark below"), and none makes a pun.

Everything here is implemented through the tokens in `web/src/design/tokens.ts`, the components
in `web/src/design/components.tsx` and `web/src/design/water.tsx`, and the styles in
`web/src/design/`. The views use those and define no color of their own.

## Rules the theme keeps

1. Data encoding is untouched. Rectangle sizes, positions and colors on the time-lapse canvas
   encode what they did before. No data mark is bent, rippled or animated. Decoration is outside
   data marks, or is a transient ring that is drawn as an outline with no fill.
2. Text and UI pass WCAG AA in both themes. The four status colors stay apart under simulated
   deuteranopia and protanopia, and each status also has its own icon and its label.
3. Animation changes `transform` and `opacity` only. Every animation is off under
   `prefers-reduced-motion`. Loops pause while the tab is hidden, while the element is out of view,
   and while the time-lapse plays.
4. No runtime dependency was added. The theme is CSS, inline SVG components and the canvas
   renderer that was already there.
5. The performance budgets hold, with one more: the 95th-percentile frame time during time-lapse
   playback at 1366x768 under 4x CPU throttling is at most 33 ms. The `budgets` Playwright
   project prints the measured values. The frame time is compared in whole milliseconds: a
   frame that misses one refresh of a 60 Hz display measures 33.3 ms and is within the budget.
6. All artwork is original and drawn as SVG paths in `water.tsx`. Fonts are self-hosted under the
   SIL Open Font License.

## Palette

Two themes share one set of token names. The dark theme is "deep water": a near-black blue page,
navy surfaces, a sea-glass teal accent. The light theme is "shoreline": a pale sand page, white
surfaces, deep navy ink.

<!-- palette:start -->

| Token | Light (shoreline) | Dark (deep water) |
| --- | --- | --- |
| `bg` | `#f6f2e9` | `#071019` |
| `surface` | `#ffffff` | `#0d1b2a` |
| `surfaceRaised` | `#eef4f3` | `#16293b` |
| `border` | `#d0d8d6` | `#27405a` |
| `borderStrong` | `#667986` | `#7f98ae` |
| `text` | `#0b2239` | `#e6f0f5` |
| `textMuted` | `#41566a` | `#a3b8c8` |
| `accent` | `#0a6a6f` | `#5fd3c0` |
| `accentText` | `#ffffff` | `#04201f` |
| `focus` | `#0a6a6f` | `#8be4d4` |
| `sizeTiny` | `#73928f` | `#d5e6e2` |
| `sizeSmall` | `#3f8587` | `#8fcfc6` |
| `sizeNear` | `#0f6470` | `#2ea69c` |
| `sizeOver` | `#0b3558` | `#3a78c2` |
| `sizeTinyMuted` | `#77858e` | `#c3cbd1` |
| `sizeSmallMuted` | `#63717b` | `#a3aeb6` |
| `sizeNearMuted` | `#4b5963` | `#7d8c98` |
| `sizeOverMuted` | `#2f3b45` | `#63758a` |
| `sedimentDark` | `#0b2239` | `#071019` |
| `sedimentLight` | `#ffffff` | `#ffffff` |
| `good` | `#007a6b` | `#4fd8bb` |
| `warning` | `#6b4000` | `#f5cb4d` |
| `critical` | `#c43c2a` | `#ff8a70` |
| `neutral` | `#3d4a5c` | `#8b9aa8` |
| `userBg` | `#fdf0d5` | `#3d2c05` |
| `userText` | `#4a3000` | `#ffe2a6` |
| `seriesA` | `#1d5f8f` | `#6cb6e8` |
| `seriesB` | `#b07d1e` | `#e6d3a3` |

<!-- palette:end -->

### File size scale

The time-lapse colors a file by its size against the target file size, in four classes. The scale
runs from foam to deep water in both themes: the smallest class is the palest and has the least
color, the class at about the target size is a saturated teal, and the class above it is navy
(a deep blue in the dark theme, where navy itself would not show on the navy track). Each class is
darker than the one before it in both themes, so the scale reads the same way in light and dark:
a fragmented table looks like foam and a healed one like deep water.

Bands that are not highlighted use the muted set: the same four lightness steps with under half
the color. Every fill of both sets has at least 3:1 against the band track and the legend surface,
and neighbors differ by at least 1.25:1.

### Status colors

| Status      | Token              | Icon                     | Used for                                       |
| ----------- | ------------------ | ------------------------ | ---------------------------------------------- |
| Pass        | `good`             | check                    | a cell that passed, a detected bug             |
| Finding     | `critical` (coral) | alert triangle           | a finding, a violation, a missed bug, an error |
| Unsupported | `warning`          | circle with a bar across | unsupported, observed, other violations        |
| Not run     | `neutral`          | circle with a dash       | not run, not exercised, notes                  |

A status is never shown by color alone: the badge carries the icon and the label, and the
statuses that share a tone have their own icons: an eye for observed, a circle with bars for not
exercised. In the control searches, runs that had no work have an empty ring and an operation with
no finished run has the circle with a dash; neither has the alert triangle, which is for findings.
In the engine comparison "not run" has the neutral badge and "failed" the critical one. The contrast script
checks all six pairs of the four colors for full color vision and under simulated deuteranopia and
protanopia (Machado, Oliveira and Fernandes 2009, severity 1.0), as distance in OKLab times 100.
The bound is 8 under simulation and 12 for full color vision.

### Predicted against measured

One diverging pair from the shoreline family: `seriesA` (water blue) for predicted and `seriesB`
(sand) for measured. Coral is kept for findings, so a measured bar never reads as a violation.

### Measured contrast

Generated by `node scripts/check-contrast.ts` in `web/`. The script exits 1 on any failure, and
`web/src/design/contrast.test.ts` runs the same checks in the unit tests, so the gate runs them.
Text needs 4.5:1, graphics 3:1. "at most" rows are upper bounds: the texture grain and the
backdrop wave must stay quiet.

<!-- contrast:start -->

| Theme | Check | Pair | Measured | Required | Result |
|---|---|---|---|---|---|
| light | text contrast | text on bg | 14.43 | at least 4.50 | pass |
| light | text contrast | text on surface | 16.13 | at least 4.50 | pass |
| light | text contrast | text on surfaceRaised | 14.49 | at least 4.50 | pass |
| light | text contrast | textMuted on bg | 6.80 | at least 4.50 | pass |
| light | text contrast | textMuted on surface | 7.60 | at least 4.50 | pass |
| light | text contrast | textMuted on surfaceRaised | 6.83 | at least 4.50 | pass |
| light | text contrast | accent on bg | 5.69 | at least 4.50 | pass |
| light | text contrast | accent on surface | 6.36 | at least 4.50 | pass |
| light | text contrast | accent on surfaceRaised | 5.71 | at least 4.50 | pass |
| light | text contrast | accentText on accent | 6.36 | at least 4.50 | pass |
| light | text contrast | userText on userBg | 10.85 | at least 4.50 | pass |
| light | text contrast | good on surface | 5.26 | at least 4.50 | pass |
| light | text contrast | good on surfaceRaised | 4.72 | at least 4.50 | pass |
| light | text contrast | warning on surface | 8.90 | at least 4.50 | pass |
| light | text contrast | warning on surfaceRaised | 8.00 | at least 4.50 | pass |
| light | text contrast | critical on surface | 5.21 | at least 4.50 | pass |
| light | text contrast | critical on surfaceRaised | 4.69 | at least 4.50 | pass |
| light | text contrast | neutral on surface | 9.00 | at least 4.50 | pass |
| light | text contrast | neutral on surfaceRaised | 8.09 | at least 4.50 | pass |
| light | graphic contrast | borderStrong on bg | 4.05 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on surface | 4.52 | at least 3.00 | pass |
| light | graphic contrast | borderStrong on surfaceRaised | 4.06 | at least 3.00 | pass |
| light | graphic contrast | focus on bg | 5.69 | at least 3.00 | pass |
| light | graphic contrast | focus on surface | 6.36 | at least 3.00 | pass |
| light | graphic contrast | focus on surfaceRaised | 5.71 | at least 3.00 | pass |
| light | graphic contrast | seriesA on surface | 6.81 | at least 3.00 | pass |
| light | graphic contrast | seriesA on surfaceRaised | 6.12 | at least 3.00 | pass |
| light | graphic contrast | seriesB on surface | 3.62 | at least 3.00 | pass |
| light | graphic contrast | seriesB on surfaceRaised | 3.25 | at least 3.00 | pass |
| light | graphic contrast | sizeTiny on surfaceRaised | 3.03 | at least 3.00 | pass |
| light | graphic contrast | sizeTiny on surface | 3.37 | at least 3.00 | pass |
| light | graphic contrast | sizeSmall on surfaceRaised | 3.84 | at least 3.00 | pass |
| light | graphic contrast | sizeSmall on surface | 4.27 | at least 3.00 | pass |
| light | graphic contrast | sizeNear on surfaceRaised | 6.13 | at least 3.00 | pass |
| light | graphic contrast | sizeNear on surface | 6.82 | at least 3.00 | pass |
| light | graphic contrast | sizeOver on surfaceRaised | 11.34 | at least 3.00 | pass |
| light | graphic contrast | sizeOver on surface | 12.62 | at least 3.00 | pass |
| light | graphic contrast | sizeTinyMuted on surfaceRaised | 3.41 | at least 3.00 | pass |
| light | graphic contrast | sizeTinyMuted on surface | 3.80 | at least 3.00 | pass |
| light | graphic contrast | sizeSmallMuted on surfaceRaised | 4.52 | at least 3.00 | pass |
| light | graphic contrast | sizeSmallMuted on surface | 5.03 | at least 3.00 | pass |
| light | graphic contrast | sizeNearMuted on surfaceRaised | 6.49 | at least 3.00 | pass |
| light | graphic contrast | sizeNearMuted on surface | 7.22 | at least 3.00 | pass |
| light | graphic contrast | sizeOverMuted on surfaceRaised | 10.30 | at least 3.00 | pass |
| light | graphic contrast | sizeOverMuted on surface | 11.46 | at least 3.00 | pass |
| light | decoration | backdrop wave on bg | 1.14 | at most 1.35 | pass |
| light | size scale | sizeTiny lighter than sizeSmall | 1.27 | at least 1.25 | pass |
| light | size scale | sizeSmall lighter than sizeNear | 1.60 | at least 1.25 | pass |
| light | size scale | sizeNear lighter than sizeOver | 1.85 | at least 1.25 | pass |
| light | size scale | sizeTinyMuted lighter than sizeSmallMuted | 1.32 | at least 1.25 | pass |
| light | size scale | sizeSmallMuted lighter than sizeNearMuted | 1.44 | at least 1.25 | pass |
| light | size scale | sizeNearMuted lighter than sizeOverMuted | 1.59 | at least 1.25 | pass |
| light | size scale | sizeTinyMuted has less color than sizeTiny | 2.14 | at most 3.51 | pass |
| light | size scale | sizeSmallMuted has less color than sizeSmall | 2.30 | at most 7.03 | pass |
| light | size scale | sizeNearMuted has less color than sizeNear | 2.39 | at most 7.58 | pass |
| light | size scale | sizeOverMuted has less color than sizeOver | 2.37 | at most 7.68 | pass |
| light | size scale | muted set has under half the color | 9.20 | at most 12.90 | pass |
| light | texture | surface line on sizeTiny | 4.79 | at least 3.00 | pass |
| light | texture | grain on sizeTiny | 1.70 | at least 1.60 | pass |
| light | texture | grain on sizeTiny stays quiet | 1.70 | at most 2.00 | pass |
| light | texture | surface line on sizeSmall | 4.27 | at least 3.00 | pass |
| light | texture | grain on sizeSmall | 1.70 | at least 1.60 | pass |
| light | texture | grain on sizeSmall stays quiet | 1.70 | at most 2.00 | pass |
| light | texture | surface line on sizeNear | 6.82 | at least 3.00 | pass |
| light | texture | grain on sizeNear | 1.71 | at least 1.60 | pass |
| light | texture | grain on sizeNear stays quiet | 1.71 | at most 2.00 | pass |
| light | texture | surface line on sizeOver | 12.62 | at least 3.00 | pass |
| light | texture | grain on sizeOver | 1.71 | at least 1.60 | pass |
| light | texture | grain on sizeOver stays quiet | 1.71 | at most 2.00 | pass |
| light | texture | surface line on sizeTinyMuted | 4.25 | at least 3.00 | pass |
| light | texture | grain on sizeTinyMuted | 1.36 | at least 1.30 | pass |
| light | texture | grain on sizeTinyMuted stays quiet | 1.36 | at most 2.00 | pass |
| light | texture | surface line on sizeSmallMuted | 5.03 | at least 3.00 | pass |
| light | texture | grain on sizeSmallMuted | 1.35 | at least 1.30 | pass |
| light | texture | grain on sizeSmallMuted stays quiet | 1.35 | at most 2.00 | pass |
| light | texture | surface line on sizeNearMuted | 7.22 | at least 3.00 | pass |
| light | texture | grain on sizeNearMuted | 1.36 | at least 1.30 | pass |
| light | texture | grain on sizeNearMuted stays quiet | 1.36 | at most 2.00 | pass |
| light | texture | surface line on sizeOverMuted | 11.46 | at least 3.00 | pass |
| light | texture | grain on sizeOverMuted | 1.37 | at least 1.30 | pass |
| light | texture | grain on sizeOverMuted stays quiet | 1.37 | at most 2.00 | pass |
| light | status colors apart | good and warning, full color vision | 18.68 | at least 12.00 | pass |
| light | status colors apart | good and warning, deuteranopia | 13.46 | at least 8.00 | pass |
| light | status colors apart | good and warning, protanopia | 18.03 | at least 8.00 | pass |
| light | status colors apart | good and critical, full color vision | 26.33 | at least 12.00 | pass |
| light | status colors apart | good and critical, deuteranopia | 12.10 | at least 8.00 | pass |
| light | status colors apart | good and critical, protanopia | 10.54 | at least 8.00 | pass |
| light | status colors apart | good and neutral, full color vision | 14.68 | at least 12.00 | pass |
| light | status colors apart | good and neutral, deuteranopia | 11.83 | at least 8.00 | pass |
| light | status colors apart | good and neutral, protanopia | 14.50 | at least 8.00 | pass |
| light | status colors apart | warning and critical, full color vision | 18.23 | at least 12.00 | pass |
| light | status colors apart | warning and critical, deuteranopia | 14.83 | at least 8.00 | pass |
| light | status colors apart | warning and critical, protanopia | 8.05 | at least 8.00 | pass |
| light | status colors apart | warning and neutral, full color vision | 12.55 | at least 12.00 | pass |
| light | status colors apart | warning and neutral, deuteranopia | 12.28 | at least 8.00 | pass |
| light | status colors apart | warning and neutral, protanopia | 11.47 | at least 8.00 | pass |
| light | status colors apart | critical and neutral, full color vision | 25.00 | at least 12.00 | pass |
| light | status colors apart | critical and neutral, deuteranopia | 21.53 | at least 8.00 | pass |
| light | status colors apart | critical and neutral, protanopia | 11.50 | at least 8.00 | pass |
| light | diverging pair apart | seriesA and seriesB, full color vision | 27.10 | at least 12.00 | pass |
| light | diverging pair apart | seriesA and seriesB, deuteranopia | 27.90 | at least 8.00 | pass |
| light | diverging pair apart | seriesA and seriesB, protanopia | 22.63 | at least 8.00 | pass |
| dark | text contrast | text on bg | 16.54 | at least 4.50 | pass |
| dark | text contrast | text on surface | 15.03 | at least 4.50 | pass |
| dark | text contrast | text on surfaceRaised | 12.83 | at least 4.50 | pass |
| dark | text contrast | textMuted on bg | 9.34 | at least 4.50 | pass |
| dark | text contrast | textMuted on surface | 8.49 | at least 4.50 | pass |
| dark | text contrast | textMuted on surfaceRaised | 7.24 | at least 4.50 | pass |
| dark | text contrast | accent on bg | 10.54 | at least 4.50 | pass |
| dark | text contrast | accent on surface | 9.58 | at least 4.50 | pass |
| dark | text contrast | accent on surfaceRaised | 8.18 | at least 4.50 | pass |
| dark | text contrast | accentText on accent | 9.39 | at least 4.50 | pass |
| dark | text contrast | userText on userBg | 10.69 | at least 4.50 | pass |
| dark | text contrast | good on surface | 9.83 | at least 4.50 | pass |
| dark | text contrast | good on surfaceRaised | 8.39 | at least 4.50 | pass |
| dark | text contrast | warning on surface | 11.21 | at least 4.50 | pass |
| dark | text contrast | warning on surfaceRaised | 9.57 | at least 4.50 | pass |
| dark | text contrast | critical on surface | 7.56 | at least 4.50 | pass |
| dark | text contrast | critical on surfaceRaised | 6.45 | at least 4.50 | pass |
| dark | text contrast | neutral on surface | 6.03 | at least 4.50 | pass |
| dark | text contrast | neutral on surfaceRaised | 5.15 | at least 4.50 | pass |
| dark | graphic contrast | borderStrong on bg | 6.38 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on surface | 5.80 | at least 3.00 | pass |
| dark | graphic contrast | borderStrong on surfaceRaised | 4.95 | at least 3.00 | pass |
| dark | graphic contrast | focus on bg | 12.89 | at least 3.00 | pass |
| dark | graphic contrast | focus on surface | 11.72 | at least 3.00 | pass |
| dark | graphic contrast | focus on surfaceRaised | 10.00 | at least 3.00 | pass |
| dark | graphic contrast | seriesA on surface | 7.86 | at least 3.00 | pass |
| dark | graphic contrast | seriesA on surfaceRaised | 6.71 | at least 3.00 | pass |
| dark | graphic contrast | seriesB on surface | 11.77 | at least 3.00 | pass |
| dark | graphic contrast | seriesB on surfaceRaised | 10.05 | at least 3.00 | pass |
| dark | graphic contrast | sizeTiny on surfaceRaised | 11.49 | at least 3.00 | pass |
| dark | graphic contrast | sizeTiny on surface | 13.46 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmall on surfaceRaised | 8.42 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmall on surface | 9.86 | at least 3.00 | pass |
| dark | graphic contrast | sizeNear on surfaceRaised | 4.98 | at least 3.00 | pass |
| dark | graphic contrast | sizeNear on surface | 5.84 | at least 3.00 | pass |
| dark | graphic contrast | sizeOver on surfaceRaised | 3.28 | at least 3.00 | pass |
| dark | graphic contrast | sizeOver on surface | 3.85 | at least 3.00 | pass |
| dark | graphic contrast | sizeTinyMuted on surfaceRaised | 9.04 | at least 3.00 | pass |
| dark | graphic contrast | sizeTinyMuted on surface | 10.59 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmallMuted on surfaceRaised | 6.57 | at least 3.00 | pass |
| dark | graphic contrast | sizeSmallMuted on surface | 7.69 | at least 3.00 | pass |
| dark | graphic contrast | sizeNearMuted on surfaceRaised | 4.30 | at least 3.00 | pass |
| dark | graphic contrast | sizeNearMuted on surface | 5.03 | at least 3.00 | pass |
| dark | graphic contrast | sizeOverMuted on surfaceRaised | 3.14 | at least 3.00 | pass |
| dark | graphic contrast | sizeOverMuted on surface | 3.68 | at least 3.00 | pass |
| dark | decoration | backdrop wave on bg | 1.28 | at most 1.35 | pass |
| dark | size scale | sizeTiny lighter than sizeSmall | 1.36 | at least 1.25 | pass |
| dark | size scale | sizeSmall lighter than sizeNear | 1.69 | at least 1.25 | pass |
| dark | size scale | sizeNear lighter than sizeOver | 1.52 | at least 1.25 | pass |
| dark | size scale | sizeTinyMuted lighter than sizeSmallMuted | 1.38 | at least 1.25 | pass |
| dark | size scale | sizeSmallMuted lighter than sizeNearMuted | 1.53 | at least 1.25 | pass |
| dark | size scale | sizeNearMuted lighter than sizeOverMuted | 1.37 | at least 1.25 | pass |
| dark | size scale | sizeTinyMuted has less color than sizeTiny | 1.22 | at most 1.89 | pass |
| dark | size scale | sizeSmallMuted has less color than sizeSmall | 1.69 | at most 6.64 | pass |
| dark | size scale | sizeNearMuted has less color than sizeNear | 2.51 | at most 10.35 | pass |
| dark | size scale | sizeOverMuted has less color than sizeOver | 3.92 | at most 13.16 | pass |
| dark | size scale | muted set has under half the color | 9.33 | at most 16.02 | pass |
| dark | texture | surface line on sizeTiny | 14.81 | at least 3.00 | pass |
| dark | texture | grain on sizeTiny | 1.72 | at least 1.60 | pass |
| dark | texture | grain on sizeTiny stays quiet | 1.72 | at most 2.00 | pass |
| dark | texture | surface line on sizeSmall | 10.85 | at least 3.00 | pass |
| dark | texture | grain on sizeSmall | 1.70 | at least 1.60 | pass |
| dark | texture | grain on sizeSmall stays quiet | 1.70 | at most 2.00 | pass |
| dark | texture | surface line on sizeNear | 6.43 | at least 3.00 | pass |
| dark | texture | grain on sizeNear | 1.71 | at least 1.60 | pass |
| dark | texture | grain on sizeNear stays quiet | 1.71 | at most 2.00 | pass |
| dark | texture | surface line on sizeOver | 4.52 | at least 3.00 | pass |
| dark | texture | grain on sizeOver | 1.70 | at least 1.60 | pass |
| dark | texture | grain on sizeOver stays quiet | 1.70 | at most 2.00 | pass |
| dark | texture | surface line on sizeTinyMuted | 11.65 | at least 3.00 | pass |
| dark | texture | grain on sizeTinyMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeTinyMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | texture | surface line on sizeSmallMuted | 8.46 | at least 3.00 | pass |
| dark | texture | grain on sizeSmallMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeSmallMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | texture | surface line on sizeNearMuted | 5.54 | at least 3.00 | pass |
| dark | texture | grain on sizeNearMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeNearMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | texture | surface line on sizeOverMuted | 4.73 | at least 3.00 | pass |
| dark | texture | grain on sizeOverMuted | 1.35 | at least 1.30 | pass |
| dark | texture | grain on sizeOverMuted stays quiet | 1.35 | at most 2.00 | pass |
| dark | status colors apart | good and warning, full color vision | 19.51 | at least 12.00 | pass |
| dark | status colors apart | good and warning, deuteranopia | 16.40 | at least 8.00 | pass |
| dark | status colors apart | good and warning, protanopia | 13.00 | at least 8.00 | pass |
| dark | status colors apart | good and critical, full color vision | 26.24 | at least 12.00 | pass |
| dark | status colors apart | good and critical, deuteranopia | 9.75 | at least 8.00 | pass |
| dark | status colors apart | good and critical, protanopia | 15.73 | at least 8.00 | pass |
| dark | status colors apart | good and neutral, full color vision | 17.00 | at least 12.00 | pass |
| dark | status colors apart | good and neutral, deuteranopia | 12.36 | at least 8.00 | pass |
| dark | status colors apart | good and neutral, protanopia | 16.25 | at least 8.00 | pass |
| dark | status colors apart | warning and critical, full color vision | 17.19 | at least 12.00 | pass |
| dark | status colors apart | warning and critical, deuteranopia | 11.32 | at least 8.00 | pass |
| dark | status colors apart | warning and critical, protanopia | 16.76 | at least 8.00 | pass |
| dark | status colors apart | warning and neutral, full color vision | 24.75 | at least 12.00 | pass |
| dark | status colors apart | warning and neutral, deuteranopia | 25.75 | at least 8.00 | pass |
| dark | status colors apart | warning and neutral, protanopia | 22.82 | at least 8.00 | pass |
| dark | status colors apart | critical and neutral, full color vision | 18.75 | at least 12.00 | pass |
| dark | status colors apart | critical and neutral, deuteranopia | 14.95 | at least 8.00 | pass |
| dark | status colors apart | critical and neutral, protanopia | 8.69 | at least 8.00 | pass |
| dark | diverging pair apart | seriesA and seriesB, full color vision | 20.56 | at least 12.00 | pass |
| dark | diverging pair apart | seriesA and seriesB, deuteranopia | 21.28 | at least 8.00 | pass |
| dark | diverging pair apart | seriesA and seriesB, protanopia | 16.74 | at least 8.00 | pass |

<!-- contrast:end -->

## Type

| Role    | Face                    | Size and line                        | Use                               |
| ------- | ----------------------- | ------------------------------------ | --------------------------------- |
| Display | Instrument Serif 400    | 28/32 px, 22/28 px                   | the wordmark, the title of a view |
| Text    | Inter Variable          | 12/16, 13/20, 15/24, 18/28, 24/32 px | everything else                   |
| Code    | JetBrains Mono Variable | 0.92 em                              | file names, ids, commands         |

The type scale and the 4 px spacing grid are unchanged. The display face is narrow and light, so a
view title is set at 22 px on the 28 px line the 18 px title had; no layout moved.

### Font files

| File                                                                | Source                                                                                                                                                   | License                                                                                          | SHA-256                                                            |
| ------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------ |
| `web/src/design/fonts/InstrumentSerif-Regular.woff2` (27,440 bytes) | `https://github.com/Instrument/instrument-serif`, commit `65c0ef225f386a3c7e87570a4aa9cc0262c2fd81`, file `fonts/webfonts/InstrumentSerif-Regular.woff2` | SIL Open Font License 1.1 (`web/src/design/fonts/InstrumentSerif-OFL.txt`, from the same commit) | `ca21b99b0d6b88a0dc34cebfe48104611e5c7f8f92746bed26c37aa470174322` |
| Inter Variable, Latin subset                                        | npm package `@fontsource-variable/inter` 5.3.0 (already a dependency)                                                                                    | SIL Open Font License 1.1                                                                        | pinned by `web/package-lock.json`                                  |
| JetBrains Mono Variable, Latin subset                               | npm package `@fontsource-variable/jetbrains-mono` 5.3.0 (already a dependency)                                                                           | SIL Open Font License 1.1                                                                        | pinned by `web/package-lock.json`                                  |

The display font is used as published, not subset or renamed. It is fetched by CSS with
`font-display: swap`, so it is outside the JavaScript budget and does not delay the first frame.

## Motifs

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

**Mark.** Three stacked wave lines on a 32 px grid, the middle one in opposite phase, stroked in
the accent color. The wordmark sets "Tidewater" beside it in the display face. The favicon is the
same three paths in sea-glass teal on a deep-water tile, written as a data URL by
`app/bootstrap.ts`, so the mark has one definition.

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
- While the time-lapse plays, the root element carries `data-playing` (`app/bootstrap.ts`) and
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
