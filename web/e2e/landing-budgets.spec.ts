// The budgets of the landing page, measured on the built site. Every value is printed.
import { readdirSync, readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import {
  firstFrame,
  judgeFirstFrames,
  KB,
  LIMITS,
  processorTime,
  report,
  SITE,
  watchScripts,
} from "./measure";
import { DESKTOP } from "./support";

/** Notes when the canvas first shows the headline, which is the first frame of the hero. */
async function watchFirstFrame(page: Page): Promise<void> {
  await page.addInitScript(() => {
    new MutationObserver((_, observer) => {
      if (!document.querySelector("h1[data-drawn]")) return;
      performance.mark("drawn");
      observer.disconnect();
    }).observe(document, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["data-drawn"],
    });
  });
}

test.use({ viewport: DESKTOP });

test("JavaScript before the first frame of the hero", async ({ page }) => {
  const scripts = watchScripts(page);
  await watchFirstFrame(page);
  await firstFrame(page, "/");
  const { size, files } = scripts();
  report("landing: JavaScript, gzip", `${size.toFixed(1)} KB in ${files} files`, `${LIMITS.scriptKb} KB`);
  expect(size).toBeGreaterThan(0);
  expect(size).toBeLessThanOrEqual(LIMITS.scriptKb);
});

test("fonts of the whole site", () => {
  const files = readdirSync(`${SITE}assets`).filter((file) => /\.(woff2?|ttf|otf)$/.test(file));
  const size = files.reduce((sum, file) => sum + readFileSync(`${SITE}assets/${file}`).length / KB, 0);
  report("fonts", `${size.toFixed(1)} KB in ${files.length} files`, `${LIMITS.fontsKb} KB`);
  expect(files).toHaveLength(2);
  expect(size).toBeLessThanOrEqual(LIMITS.fontsKb);
});

test("first frame of the hero and layout shift", async ({ page }) => {
  await watchFirstFrame(page);
  await judgeFirstFrames(page, "/", "landing");
});

test("processor time of a frame of the time-lapse", async ({ page }) => {
  const time = await processorTime(page, "/");
  report(
    "landing: processor time of a frame of the time-lapse",
    `${time.toFixed(2)} ms`,
    `${LIMITS.taskMs} ms`,
  );
  expect(time).toBeGreaterThan(0);
  expect(time).toBeLessThanOrEqual(LIMITS.taskMs);
});

test("the processor time tells a slower drawing from a loaded machine", async ({ page }) => {
  const time = await processorTime(page, "/", 8);
  report(
    "the same with 8 ms added to each drawing",
    `${time.toFixed(2)} ms`,
    `more than ${LIMITS.taskMs} ms`,
  );
  expect(time).toBeGreaterThan(LIMITS.taskMs);
});
