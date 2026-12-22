// The budgets of the explorer, measured on the built site. Every value is printed.
import { readFileSync } from "node:fs";
import { brotliCompressSync } from "node:zlib";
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
import { DESKTOP, fixturesDir, routeEvidence } from "./support";

const ADDRESS = "/explore/";

/** Notes when the basin is first drawn, which is the first frame of the time-lapse. */
async function watchFirstFrame(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const { prototype } = CanvasRenderingContext2D;
    // eslint-disable-next-line @typescript-eslint/unbound-method -- called with its own this below
    const put = prototype.putImageData as (this: unknown, ...rest: unknown[]) => void;
    prototype.putImageData = function (this: unknown, ...rest: unknown[]) {
      put.apply(this, rest);
      if (performance.getEntriesByName("drawn").length === 0) performance.mark("drawn");
    };
  });
}

test.use({ viewport: DESKTOP });

test("JavaScript before the first frame of the time-lapse", async ({ page }) => {
  const scripts = watchScripts(page);
  await watchFirstFrame(page);
  await firstFrame(page, ADDRESS);
  const { size, files } = scripts();
  report("explorer: JavaScript, gzip", `${size.toFixed(1)} KB in ${files} files`, `${LIMITS.scriptKb} KB`);
  expect(size).toBeGreaterThan(0);
  expect(size).toBeLessThanOrEqual(LIMITS.scriptKb);
});

for (const [what, file] of [
  ["the published scenario", `${SITE}evidence/scenarios/tidewater-fragment-and-heal.json`],
  ["the sample scenario", `${fixturesDir}scenarios/fragment-and-heal.json`],
] as const) {
  test(`the data of ${what}`, () => {
    const size = brotliCompressSync(readFileSync(file)).length / KB;
    report(`explorer: ${what}, brotli`, `${size.toFixed(1)} KB`, `${LIMITS.dataKb} KB`);
    expect(size).toBeLessThanOrEqual(LIMITS.dataKb);
  });
}

test("first frame of the time-lapse and layout shift", async ({ page }) => {
  await watchFirstFrame(page);
  await judgeFirstFrames(page, ADDRESS, "explorer");
});

// The sample scenario is the heavier one, with 61 frames and up to 283 files.
for (const [what, samples] of [
  ["the published evidence", false],
  ["the sample evidence", true],
] as const) {
  test(`processor time of a frame of the time-lapse on ${what}`, async ({ page }) => {
    if (samples) await routeEvidence(page);
    const time = await processorTime(page, ADDRESS);
    report(`explorer: processor time of a frame on ${what}`, `${time.toFixed(2)} ms`, `${LIMITS.taskMs} ms`);
    expect(time).toBeGreaterThan(0);
    expect(time).toBeLessThanOrEqual(LIMITS.taskMs);
  });
}
