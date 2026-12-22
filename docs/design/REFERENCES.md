# References: water, dither and liquid work

Date: 2026-12-21. Purpose: ideas for the Tidewater site. The approved look does not change.

## What was read

The text of each page was read. No demo was run, so remarks about motion come from the text.

Read:
1. Codrops, Bayer dithering guide (2025-07-30)
2. Maxime Heckel, dithering and retro shading (the text was cut off after the CRT curvature part)
3. Evan Wallace, WebGL Water (the short text on the demo page, and `water.js` in its repository)
4. Rune Skovbo Johansen, Surface-Stable Fractal Dithering
5. Codrops, Susurrus case study (2026-04-24)
6. shadcn.io, water shader component
7. Haze, live WebGL backgrounds (article on Hashnode, with comments)
8. Georg Hackenberg, GPU water simulation (2026-05-25)
9. Codrops, Building a Real-Time Dithering Shader (2025-06-04)
10. MDN, WebGL best practices

Could not open:
- Lucas Pope's Obra Dinn devlog, forums.tigsource.com topic 40832 (HTTP 403). Reference 4 describes it.
- InnoGames article on a mobile water shader, blog.innogames.com/?p=1753 (connection reset, two tries).
- Khronos wiki, HandlingContextLost (HTTP 403).

## What the engine already has

Listed so that nothing below is proposed twice:
- One texel per dither cell, scaled up with nearest sampling. An 8x8 Bayer matrix picks one of eight tones.
- Swells: 4 octaves in the vertex shader, 7 in the fragment shader. Fine octaves fade with distance.
- Ripples: 240x168 half-float field, fixed step of 1/60 s, at most 4 steps a frame, absorbing edges.
- Cells grow from 2 to 3 to 4 CSS px when the median of 45 frames is above 21 ms.
- Reduced motion: no loop, a settled frame drawn on scroll, input and click. A static background if WebGL2 setup fails.
- Not found by a text search of the page: any handling of `webglcontextlost` or `webglcontextrestored`.

## References

### 1. Codrops, Bayer dithering guide
https://tympanus.net/codrops/2025/07/30/interactive-webgl-backgrounds-a-quick-guide-to-bayer-dithering/

What works: one pass, one threshold function, cells snapped to a grid. Click rings live in a fixed-size uniform array. The author finds 8x8 and 16x16 nearly identical. The author claims under 0.2 ms at 4K; the summary showed no measurement.
Tidewater takes:
- Dither: stay at 8x8. There is no reason to pay for 16x16.
- Rings: keep the fixed array of 6. Overlapping rings there take the maximum. Ours add up, which suits heights; check that two close bursts do not over-whiten the foam.

### 2. Maxime Heckel, dithering and retro shading
https://blog.maximeheckel.com/posts/the-art-of-dithering-and-retro-shading-web

What works: it compares white noise, Bayer and blue noise thresholds, then treats palette size and pixel size as separate controls. Larger pixels make the dither pattern harder to see.
Tidewater takes:
- Adaptive cells: at 4 px the pattern may read as blocks, not tone. Judge the look at 3 and 4 px, not only at 2 px.
- Palette: one tone value and an ordered ramp per theme is enough. Keep contrast work in the ramp, not in the shaders.

### 3. Evan Wallace, WebGL Water
https://madebyevan.com/webgl-water/ and https://github.com/evanw/webgl-water

What works: a small height field (256x256, two textures that swap roles) drives the surface. Damping is 0.995 a step. Drops have a smooth cosine edge. A separate pass stores normals next to the height. Moving the sphere removes and restores water, so volume stays about constant. The space bar pauses.
Tidewater takes:
- Sea shader: store the ripple slope in the simulation texture. The sea shader could then read one texel in place of five. This needs an RGBA16F target and a slope step.
- Ripple step: keep drops smooth and near zero net volume. `tide.js` already uses such a profile; keep it for new drop types.
- Pause: offer a visible pause control. It serves people who have not set reduced motion.

### 4. Surface-Stable Fractal Dithering
https://runevision.com/tech/dither3d

What works: dots stick to surfaces while their screen size stays about constant. The page says the Obra Dinn sphere mapping is stable under camera rotation but not translation. Search excerpts say Pope changed the dither because it flickered when the camera moved.
Tidewater takes:
- Stable dither: keep the pattern fixed to the screen and limit what moves under it. The camera only drifts by small amounts, so surface mapping is not needed.
- Scroll: the scene moves under a fixed pattern while the page scrolls. Check this case by eye first. If it shimmers, try moving the scene in whole cells.
- Cell size: a change from 2 to 3 px redraws the whole pattern. Decide it early, then hold it.
- Uneven cells: at a device pixel ratio of 1.25, a 2 px cell is 2.5 device px, so cells differ in width. Consider rounding the cell to whole device pixels.

### 5. Codrops, Susurrus
https://tympanus.net/codrops/2026/04/24/susurrus-crafting-a-cozy-watercolor-world-with-three-js-and-shaders/

What works: the reflection is rendered at very low resolution and the painterly style hides it. There is one post-processing pass. Steps are left out when the camera cannot reveal them.
Tidewater takes:
- Sea shader: eight tones hide small errors in the same way. Spend precision only where it changes a tone.
- Fixed camera: remove work that only a free camera would need.

### 6. shadcn.io, water shader component
https://www.shadcn.io/shaders/water-shader

What works: with reduced motion it draws one still frame and stops. It pauses off screen. It has a render scale setting. A gradient in the same blues shows before the first frame and when the API is missing. The canvas is hidden from assistive technology and passes clicks through. The page gives contrast numbers for white text, about 8:1 on typical water and about 2.7:1 on bright patches, and suggests a scrim.
Tidewater takes:
- Still frame: choose the moment on purpose, with files visible and no burst in progress. Keep it the same on each load.
- Fallback: use the same ramp colours, so that a late or failed start does not shift the page.
- Headline over canvas: measure contrast against the brightest and darkest tone that can sit behind the text, in both themes. Keep small text off the foam and the moon glint, or on a solid panel.
- Semantics: the real `h1` stays in the DOM for readers and search. The canvas is hidden from assistive technology.

### 7. Haze, live WebGL backgrounds
https://hashnode.com/posts/how-i-built-haze-live-webgl-backgrounds/6afca0be9211f92892dd65d2

What works: the pixel ratio is capped at 1.5. Rendering stops when the tab is hidden or the background is off screen. A reader asks in the comments for a still frame under reduced motion.
Tidewater takes:
- Pause: stop the simulation as well as the drawing when the hero is off screen. On return, continue from the same time and do not catch up.
- Pixel ratio: the sea does not depend on it, since cells are in CSS px. Only the headline pass does. A lower cap there is a cheap option on phones.

### 8. Georg Hackenberg, GPU water simulation
https://hackenberg.tech/posts/2026_05_25_gpu_water_simulation_delta_dynamics/

What works: outflow per step is capped, very small differences are ignored, and depth is clamped to avoid NaN values. It steps once per rendered frame. It reports 0.4 to 0.8 ms for the GPU pass, without naming the hardware.
Tidewater takes:
- Ripple step: keep our fixed 1/60 s step. One step per frame would tie wave speed to the display rate.
- Stability margin: by our own calculation, the 9-point stencil in `tide.js` is stable up to a factor of 0.75. It uses 0.42. Pin that limit in a test or a comment before anyone tunes wave speed.
- Bad values: keep the height clamp. Test with many drops at one point and with a long pause.

### 9. Codrops, Building a Real-Time Dithering Shader
https://tympanus.net/codrops/2025/06/04/building-a-real-time-dithering-shader/

What works: a 4x4 ordered pattern as a separate pass, with an early exit for near-black and near-white. Cell size and pixelation are separate settings. Tidewater takes nothing new for the look. It confirms that a screen-fixed threshold is the common choice.

### 10. MDN, WebGL best practices
https://developer.mozilla.org/en-US/docs/Web/API/WebGL_API/WebGL_best_practices

What works: concrete advice. Move work to the vertex shader. Render to a smaller buffer. Handle `webglcontextlost`. Compile all shaders, then link all, then check status. Avoid calls that force a sync.
Tidewater takes:
- Lost context: on loss, prevent the default, stop the loop and show the static background. On restore, rebuild every GPU object, clear the ripples and draw. Test with `WEBGL_lose_context`. Only the need to handle the event comes from MDN; the steps are general WebGL knowledge.
- Start-up: `Program` checks each shader right after compiling it. Issue all seven programs first and read the status last.

## What we do not take

- Three.js, React or a post-processing library. The engine is raw WebGL2.
- Surface-mapped dither, blue noise, 16x16 matrices or animated dither. They change the approved look.
- Ray-traced reflection, refraction and caustics in the pool style. The cost is too high for software rendering.
- CRT, VHS, Kuwahara or other full-screen filters.
- WebGPU as a requirement.
- Performance claims from these pages. Tidewater publishes only what it measures.
- Any code, shader or artwork from these pages.

## Techniques to try for the sea shader cost

The given baseline is about 66 ms a frame at 1366x768 with 2 px cells, in software rendering. It was not measured again here. That buffer has about 262,000 cells. None of the steps below has been timed. Apply one at a time, time each, and compare still frames with the reference.

Should keep the picture the same:
1. Constant wave tables. Swell direction, wavenumber and speed depend only on the octave. Today each cell computes 14 sines and cosines for directions that never change. Use constants.
2. Per-frame values as uniforms. The phase of each octave and the moon direction are the same for all cells.
3. Draw the sea before the sky. The sky, with its cloud noise, now runs for every cell and the sea then covers much of it. With the depth test, covered sky cells are skipped. Check the strip at the horizon.
4. Skip idle rings. The loop runs over 6 slots for every cell and vertex. Pass a count of live rings.

Small change, check by eye:
5. Fewer octaves far away. By calculation, octave 7 moves the tone by about 0.02 of a step at a distance of 20 units. Fade it to zero before skipping it, so no line shows. Dropping only the last octaves leaves the earlier ones unchanged. The gain is limited, since near water fills most of the sea area.
6. Ripple slope in the simulation texture (reference 3): one read in place of five.
7. Skip the caustic veins where their distance fade makes them smaller than a fraction of a tone.

Larger change, only if the others fall short:
8. Low octaves from the vertex shader. It already computes 4 octaves. Pass their slope and the shifted position on, and add only 3 octaves per cell. Watch for mesh lines in the near water.
9. Draw the sea at half the frame rate in software rendering. It needs care, since boxes would drift from the water.

If the target is still missed, larger cells remain the direct lever: 3 px cells have 44 percent of the cells of 2 px. A single still frame is the last step for machines that stay slow at 4 px.
