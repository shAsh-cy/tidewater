// What the budgets of all pages are measured with, on the built site.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";
import { expect, type Page } from "@playwright/test";

/** Where the built site is. A gate has a copy of its own. */
export const SITE = `${process.env.TIDEWATER_SITE_DIR ?? fileURLToPath(new URL("../dist", import.meta.url))}/`;
export const KB = 1024;
/** The time of a task is twice what a frame needed. Four times slower it still fits into one refresh. */
export const LIMITS = {
  scriptKb: 110,
  fontsKb: 70,
  dataKb: 150,
  firstFrameMs: 1000,
  shift: 0.02,
  taskMs: 3,
} as const;

export function report(name: string, actual: string, limit: string): void {
  console.log(`budget: ${name}: ${actual} (limit ${limit})`);
}

/** Collects the scripts a page fetches. The result says how large they are, compressed. */
export function watchScripts(page: Page): () => { readonly size: number; readonly files: number } {
  const scripts = new Set<string>();
  page.on("response", (response) => {
    const { pathname } = new URL(response.url());
    if (pathname.endsWith(".js")) scripts.add(pathname.slice(1));
  });
  return () => ({
    size: [...scripts].reduce((sum, file) => sum + gzipSync(readFileSync(`${SITE}${file}`)).length / KB, 0),
    files: scripts.size,
  });
}

/** Adds up how far the page moves while it loads. */
export async function watchShift(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const total = { shift: 0 };
    Object.assign(window, { total });
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) total.shift += (entry as unknown as { value: number }).value;
    }).observe({ type: "layout-shift", buffered: true });
  });
}

/** When the page has drawn, which it marks as "drawn", after the start of the visit. */
export async function firstFrame(page: Page, address: string): Promise<number> {
  await page.goto(address);
  await page.waitForFunction(() => performance.getEntriesByName("drawn").length > 0);
  return page.evaluate(() => performance.getEntriesByName("drawn")[0]?.startTime ?? -1);
}

/** Opens a page five times and judges its fastest first frame, since other programs share the machine. */
export async function judgeFirstFrames(page: Page, address: string, name: string): Promise<void> {
  await watchShift(page);
  const times: number[] = [];
  for (let run = 0; run < 5; run += 1) times.push(await firstFrame(page, address));
  await page.waitForTimeout(1000);
  const shift = await page.evaluate(() => (window as unknown as { total: { shift: number } }).total.shift);
  const best = Math.min(...times);
  const all = times.map((time) => time.toFixed(0)).join(", ");
  report(`${name}: first frame`, `${best.toFixed(0)} ms, fastest of [${all}]`, `${LIMITS.firstFrameMs} ms`);
  report(`${name}: layout shift`, shift.toFixed(4), String(LIMITS.shift));
  expect(best).toBeGreaterThan(0);
  expect(best).toBeLessThanOrEqual(LIMITS.firstFrameMs);
  expect(shift).toBeLessThanOrEqual(LIMITS.shift);
}

/**
 * The processor time the thread of the page spends on a frame of the time-lapse, in milliseconds.
 * Unlike the time between two frames it does not count the time in which other programs had the
 * processor, so it says the same on a loaded machine. A delay is added to every drawing on request.
 */
export async function processorTime(page: Page, address: string, delay = 0): Promise<number> {
  await page.addInitScript((ms) => {
    const { prototype } = CanvasRenderingContext2D;
    // eslint-disable-next-line @typescript-eslint/unbound-method -- called with its own this below
    const put = prototype.putImageData as (this: unknown, ...rest: unknown[]) => void;
    prototype.putImageData = function (this: unknown, ...rest: unknown[]) {
      const end = performance.now() + ms;
      while (performance.now() < end);
      put.apply(this, rest);
    };
  }, delay);
  const session = await page.context().newCDPSession(page);
  await session.send("Performance.enable", { timeDomain: "threadTicks" });
  const spent = async () => {
    const { metrics } = await session.send("Performance.getMetrics");
    return (metrics.find(({ name }) => name === "TaskDuration")?.value ?? 0) * 1000;
  };
  await page.goto(address);
  await page.locator(".lapse__basin").scrollIntoViewIfNeeded();
  await expect(page.locator(".lapse__count")).not.toHaveText(/^1 of/);
  await page.getByRole("slider", { name: "Moment" }).fill("0");
  await page.getByRole("button", { name: "Play", exact: true }).click();
  const before = await spent();
  const frames = await page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        let count = 0;
        const step = () => {
          count += 1;
          const playing = document.querySelector(".lapse__controls button")?.textContent === "Pause";
          if (playing) requestAnimationFrame(step);
          else resolve(count);
        };
        requestAnimationFrame(step);
      }),
  );
  return ((await spent()) - before) / frames;
}
