// The budgets of the landing page, measured on the built site. Every value is printed.
import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";
import { expect, test, type Page } from "@playwright/test";
import { DESKTOP } from "./support";

const dist = fileURLToPath(new URL("../dist/", import.meta.url));
const KB = 1024;
/** The time of a task is twice what a frame needed. Four times slower it still fits into one refresh. */
const LIMITS = { scriptKb: 110, fontsKb: 70, firstFrameMs: 1000, shift: 0.02, taskMs: 3 } as const;

function report(name: string, actual: string, limit: string): void {
  console.log(`budget: landing: ${name}: ${actual} (limit ${limit})`);
}

/** Notes when the canvas first shows the headline, which is the first frame of the hero. */
async function watchFirstFrame(page: Page): Promise<void> {
  await page.addInitScript(() => {
    new MutationObserver((_, observer) => {
      if (!document.querySelector("h1[data-drawn]")) return;
      performance.mark("hero");
      observer.disconnect();
    }).observe(document, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["data-drawn"],
    });
  });
}

async function firstFrame(page: Page): Promise<number> {
  await page.goto("/");
  await page.waitForFunction(() => performance.getEntriesByName("hero").length > 0);
  return page.evaluate(() => performance.getEntriesByName("hero")[0]?.startTime ?? -1);
}

test.use({ viewport: DESKTOP });

test("JavaScript before the first frame of the hero", async ({ page }) => {
  const scripts = new Set<string>();
  page.on("response", (response) => {
    const { pathname } = new URL(response.url());
    if (pathname.endsWith(".js")) scripts.add(pathname.slice(1));
  });
  await watchFirstFrame(page);
  await firstFrame(page);
  const size = [...scripts].reduce(
    (sum, file) => sum + gzipSync(readFileSync(`${dist}${file}`)).length / KB,
    0,
  );
  report("JavaScript, gzip", `${size.toFixed(1)} KB in ${scripts.size} files`, `${LIMITS.scriptKb} KB`);
  expect(size).toBeGreaterThan(0);
  expect(size).toBeLessThanOrEqual(LIMITS.scriptKb);
});

test("fonts of the whole site", () => {
  const files = readdirSync(`${dist}assets`).filter((file) => /\.(woff2?|ttf|otf)$/.test(file));
  const size = files.reduce((sum, file) => sum + readFileSync(`${dist}assets/${file}`).length / KB, 0);
  report("fonts", `${size.toFixed(1)} KB in ${files.length} files`, `${LIMITS.fontsKb} KB`);
  expect(files).toHaveLength(2);
  expect(size).toBeLessThanOrEqual(LIMITS.fontsKb);
});

test("first frame of the hero and layout shift", async ({ page }) => {
  await watchFirstFrame(page);
  await page.addInitScript(() => {
    const total = { shift: 0 };
    Object.assign(window, { total });
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) total.shift += (entry as unknown as { value: number }).value;
    }).observe({ type: "layout-shift", buffered: true });
  });
  // Other processes share this machine, so the fastest of five fresh navigations counts.
  const times: number[] = [];
  for (let run = 0; run < 5; run += 1) times.push(await firstFrame(page));
  await page.waitForTimeout(1000);
  const shift = await page.evaluate(() => (window as unknown as { total: { shift: number } }).total.shift);
  const best = Math.min(...times);
  report(
    "first frame of the hero",
    `${best.toFixed(0)} ms, fastest of [${times.map((t) => t.toFixed(0)).join(", ")}]`,
    `${LIMITS.firstFrameMs} ms`,
  );
  report("layout shift", shift.toFixed(4), String(LIMITS.shift));
  expect(best).toBeLessThanOrEqual(LIMITS.firstFrameMs);
  expect(shift).toBeLessThanOrEqual(LIMITS.shift);
});

/**
 * The processor time the thread of the page spends on a frame of the time-lapse, in milliseconds.
 * Unlike the time between two frames it does not count the time in which other programs had the
 * processor, so it says the same on a loaded machine. A delay is added to every drawing on request.
 */
async function processorTime(page: Page, delay = 0): Promise<number> {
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
  await page.goto("/");
  await page.evaluate(() => {
    document.getElementById("lapse")?.scrollIntoView({ behavior: "instant" });
  });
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

test("processor time of a frame of the time-lapse", async ({ page }) => {
  const time = await processorTime(page);
  report("time-lapse processor time of a frame", `${time.toFixed(2)} ms`, `${LIMITS.taskMs} ms`);
  expect(time).toBeGreaterThan(0);
  expect(time).toBeLessThanOrEqual(LIMITS.taskMs);
});

test("the processor time tells a slower drawing from a loaded machine", async ({ page }) => {
  const time = await processorTime(page, 8);
  report(
    "the same with 8 ms added to each drawing",
    `${time.toFixed(2)} ms`,
    `more than ${LIMITS.taskMs} ms`,
  );
  expect(time).toBeGreaterThan(LIMITS.taskMs);
});
