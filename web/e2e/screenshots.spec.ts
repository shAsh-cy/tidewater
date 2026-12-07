// The screenshot set: every view and state at three viewports in both themes, written to
// docs/screenshots/ at the repository root. Titles carry @screenshots so the smoke gate can skip them.
// The states themselves are listed in states.ts.
import { fileURLToPath } from "node:url";
import { test } from "@playwright/test";
import { routePublished, SHOTS } from "./states";

// TIDEWATER_SCREENSHOT_DIR (an absolute path ending in a slash) sends the images elsewhere, for a
// look at work in progress that must not replace the reviewed set.
const outDir =
  process.env.TIDEWATER_SCREENSHOT_DIR ?? fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));
const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 390, height: 844 },
] as const;
const THEMES = ["light", "dark"] as const;

for (const theme of THEMES) {
  for (const viewport of VIEWPORTS) {
    const size = `${viewport.width}x${viewport.height}`;
    test.describe(`@screenshots ${theme} ${size}`, () => {
      test.use({ viewport, colorScheme: theme, reducedMotion: "reduce" });
      for (const shot of SHOTS) {
        test(shot.name, async ({ page }) => {
          await routePublished(page, shot.overrides);
          await page.goto(`/${shot.hash}`);
          await shot.arrange(page);
          await page.evaluate(() => document.fonts.ready);
          // Park the pointer in a corner, so no control is captured in its hover state.
          await page.mouse.move(0, 0);
          // Drop keyboard focus too, so no capture differs from its siblings by a focus ring.
          await page.evaluate(() => {
            if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
          });
          await page.screenshot({ path: `${outDir}${shot.name}-${size}-${theme}.png`, fullPage: true });
        });
      }
    });
  }
}
