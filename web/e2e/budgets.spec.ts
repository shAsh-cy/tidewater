// Measures the UI performance budgets against the built site and prints the actual values.
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { expect, test, type Page } from "@playwright/test";
import { fixturesDir, routeEvidence } from "./support";

const distDir = `${process.env.TIDEWATER_SITE_DIR ?? fileURLToPath(new URL("../dist", import.meta.url))}/`;
const KB = 1024;
const JS_BUDGET_KB = 110;
const HERO_DATA_BUDGET_KB = 150;
const FIRST_FRAME_BUDGET_MS = 1000;
const HERO_FILE = "scenarios/fragment-and-heal.json";
const FIRST_FRAME_MARK = "tidewater:hero-first-frame";

function gzipKb(path: string): number {
  return gzipSync(readFileSync(path)).length / KB;
}

function brotliKb(path: string): number {
  return brotliCompressSync(readFileSync(path)).length / KB;
}

function report(name: string, actual: string, budget: string): void {
  console.log(`budget: ${name}: ${actual} (budget ${budget})`);
}

test("initial JavaScript stays within the budget", () => {
  const html = readFileSync(`${distDir}explore/index.html`, "utf8");
  const initial = [...html.matchAll(/(?:src|href)="\/?(assets\/[^"]+\.js)"/g)].map((m) => m[1] ?? "");
  expect(initial.length).toBeGreaterThan(0);
  const initialKb = initial.reduce((sum, file) => sum + gzipKb(`${distDir}${file}`), 0);
  report(
    "initial JavaScript, gzip",
    `${initialKb.toFixed(1)} KB in ${initial.length} file(s)`,
    `${JS_BUDGET_KB} KB`,
  );
  expect(initialKb).toBeLessThanOrEqual(JS_BUDGET_KB);
});

test("JavaScript needed for the first hero frame stays within the budget", async ({ page }) => {
  // Stricter reading of the budget: everything fetched before the first frame, validator chunk included.
  const scripts = new Set<string>();
  page.on("response", (response) => {
    const path = new URL(response.url()).pathname;
    if (path.endsWith(".js")) scripts.add(path.replace(/^\//, ""));
  });
  await routeEvidence(page);
  await page.goto("/explore/");
  await page.waitForFunction((mark) => performance.getEntriesByName(mark).length > 0, FIRST_FRAME_MARK);
  const totalKb = [...scripts].reduce((sum, file) => sum + gzipKb(`${distDir}${file}`), 0);
  report(
    "JavaScript before first hero frame, gzip",
    `${totalKb.toFixed(1)} KB in ${scripts.size} file(s)`,
    `${JS_BUDGET_KB} KB`,
  );
  expect(totalKb).toBeLessThanOrEqual(JS_BUDGET_KB);
});

/**
 * The scenario file the page shows first, as the build published it: the plain name, or the name
 * with the reference engine as a prefix, which is what the harness writes. Null before any
 * evidence has been generated.
 */
function publishedHeroFile(): string | null {
  const candidates = [HERO_FILE, HERO_FILE.replace("scenarios/", "scenarios/tidewater-")];
  return candidates.find((file) => existsSync(`${distDir}evidence/${file}`)) ?? null;
}

test("hero scenario data stays within the budget", () => {
  const sampleKb = brotliKb(`${fixturesDir}${HERO_FILE}`);
  report(
    "hero scenario data (sample fixture), brotli",
    `${sampleKb.toFixed(1)} KB`,
    `${HERO_DATA_BUDGET_KB} KB`,
  );
  expect(sampleKb).toBeLessThanOrEqual(HERO_DATA_BUDGET_KB);
  const published = publishedHeroFile();
  if (published === null) {
    console.log("budget: hero scenario data, brotli: no published scenario in the build, not measured");
    return;
  }
  const publishedKb = brotliKb(`${distDir}evidence/${published}`);
  report(
    "hero scenario data, brotli",
    `${publishedKb.toFixed(1)} KB in evidence/${published}`,
    `${HERO_DATA_BUDGET_KB} KB`,
  );
  expect(publishedKb).toBeLessThanOrEqual(HERO_DATA_BUDGET_KB);
});

async function firstFrameMs(page: Page): Promise<number> {
  await page.goto("/explore/");
  await page.waitForFunction((mark) => performance.getEntriesByName(mark).length > 0, FIRST_FRAME_MARK);
  return page.evaluate((mark) => performance.getEntriesByName(mark)[0]?.startTime ?? -1, FIRST_FRAME_MARK);
}

test("the first hero frame is painted within the budget at 1366x768", async ({ page }) => {
  // Other processes share this machine, so one sample can be several times too slow. The budget is
  // checked against the fastest of five fresh navigations, and every sample is printed.
  await page.setViewportSize({ width: 1366, height: 768 });
  // With published evidence in the build the page is timed as it is served; without it, on the samples.
  const published = publishedHeroFile() !== null;
  if (!published) await routeEvidence(page);
  const samples: number[] = [];
  for (let run = 0; run < 5; run += 1) samples.push(await firstFrameMs(page));
  const best = Math.min(...samples);
  report(
    "first painted hero frame at 1366x768",
    `${best.toFixed(0)} ms after navigation start on ${published ? "the published evidence" : "the sample fixtures"}, fastest of [${samples.map((s) => s.toFixed(0)).join(", ")}] ms`,
    `${FIRST_FRAME_BUDGET_MS} ms`,
  );
  expect(best).toBeGreaterThan(0);
  expect(best).toBeLessThanOrEqual(FIRST_FRAME_BUDGET_MS);
});
