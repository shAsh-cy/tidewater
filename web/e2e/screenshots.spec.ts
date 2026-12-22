// The screenshot set: every view and state at four viewports in both themes, written to
// docs/screenshots/ at the repository root. Titles carry @screenshots so the smoke gate can skip them.
// The states themselves are listed in states.ts. Motion is allowed in the main set; a second set
// repeats one state or more of each view under prefers-reduced-motion, with "reduced-motion" in the
// file name. Animation is stopped for the capture itself, so two runs give the same picture.
import { fileURLToPath } from "node:url";
import { test, type Page } from "@playwright/test";
import { SHOTS, type Shot } from "./states";
import { DESKTOP, PHONE, routePublished, TABLET, WIDE } from "./support";

// TIDEWATER_SCREENSHOT_DIR (an absolute path ending in a slash) sends the images elsewhere, for a
// look at work in progress that must not replace the reviewed set.
const outDir =
  process.env.TIDEWATER_SCREENSHOT_DIR ?? fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));
// A capture is a picture, not a check: one that fails on a loaded machine is taken again, so that a
// passing hour does not leave a hole in the set. A state that cannot be reached still fails.
test.describe.configure({ retries: 2 });

const VIEWPORTS = [WIDE, DESKTOP, TABLET, PHONE] as const;
const THEMES = ["light", "dark"] as const;
const REDUCED_MOTION_SHOTS: readonly string[] = [
  "landing-hero-fragmented",
  "landing-hero-compacted",
  "landing-story-unsafe",
  "timelapse-ready-healing",
  "timelapse-loading",
  "timelapse-empty-no-evidence",
  "matrix-ready",
  "matrix-loading",
  "cost-ready",
  "teeth-ready",
];

async function capture(page: Page, shot: Shot, file: string): Promise<void> {
  await routePublished(page, shot.overrides);
  await shot.prepare?.(page);
  await page.goto(shot.address);
  await shot.arrange(page);
  await page.evaluate(() => document.fonts.ready);
  // Park the pointer in a corner, so no control is captured in its hover state.
  await page.mouse.move(0, 0);
  // Drop keyboard focus too, so no capture differs from its siblings by a focus ring.
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  });
  await page.screenshot({
    path: `${outDir}${file}`,
    fullPage: shot.screenOnly !== true,
    animations: "disabled",
  });
}

for (const theme of THEMES) {
  for (const viewport of VIEWPORTS) {
    const size = `${viewport.width}x${viewport.height}`;
    test.describe(`@screenshots ${theme} ${size}`, () => {
      test.use({ viewport, colorScheme: theme, reducedMotion: "no-preference" });
      for (const shot of SHOTS) {
        test(shot.name, async ({ page }) => {
          await capture(page, shot, `${shot.name}-${size}-${theme}.png`);
        });
      }
    });
    test.describe(`@screenshots ${theme} ${size} reduced motion`, () => {
      test.use({ viewport, colorScheme: theme, reducedMotion: "reduce" });
      for (const shot of SHOTS.filter((s) => REDUCED_MOTION_SHOTS.includes(s.name))) {
        test(shot.name, async ({ page }) => {
          await capture(page, shot, `${shot.name}-reduced-motion-${size}-${theme}.png`);
        });
      }
    });
  }
}
