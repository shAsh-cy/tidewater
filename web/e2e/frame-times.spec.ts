// The time between two frames of both time-lapses with the processor four times slower. It counts the
// time in which other programs had the processor, so it judges the page only on a quiet machine and
// runs on request: TIDEWATER_FRAME_TIMES=1 npx playwright test --project=frame-times (docs/adr/0128).
import { expect, test, type Page } from "@playwright/test";
import { DESKTOP, routeEvidence } from "./support";

/** Two refreshes of a 60 Hz display. */
const LIMIT_MS = 33.4;
/** For the rounding of the clock. */
const ROUNDING_MS = 0.1;

/** Slows the processor down, plays until the button says something else than Pause, and judges the frames. */
async function judge(page: Page, name: string, button: string): Promise<void> {
  const session = await page.context().newCDPSession(page);
  await session.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  const times = await page.evaluate(
    (selector) =>
      new Promise<number[]>((resolve) => {
        const all: number[] = [];
        let last = performance.now();
        const playing = () => [...document.querySelectorAll(selector)].some((b) => b.textContent === "Pause");
        const step = (now: number) => {
          all.push(now - last);
          last = now;
          if (playing()) requestAnimationFrame(step);
          else resolve(all);
        };
        requestAnimationFrame(step);
      }),
    button,
  );
  times.sort((a, b) => a - b);
  const at = (share: number) => (times[Math.ceil(times.length * share) - 1] ?? 0).toFixed(1);
  console.log(
    `budget: frame time of ${name}, 95th percentile: ${at(0.95)} ms over ${times.length} frames (median ${at(0.5)} ms, limit ${LIMIT_MS} ms, target 16.7 ms)`,
  );
  expect(times.length).toBeGreaterThan(100);
  expect(Number(at(0.95))).toBeLessThanOrEqual(LIMIT_MS + ROUNDING_MS);
}

test.use({ viewport: DESKTOP });
test.setTimeout(240_000);

test("the time-lapse of the landing page", async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => {
    document.getElementById("lapse")?.scrollIntoView({ behavior: "instant" });
  });
  // From the first moment to the last, after the start of the page, which has budgets of its own.
  await expect(page.locator(".lapse__count")).not.toHaveText(/^1 of/);
  await page.getByRole("slider", { name: "Moment" }).fill("0");
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await judge(page, "the landing page", ".lapse__controls button");
});

// The sample scenario is the heavier one, with 61 frames and up to 283 files.
for (const [what, samples] of [
  ["the published evidence", false],
  ["the sample evidence", true],
] as const) {
  test(`the time-lapse of the explorer on ${what}`, async ({ page }) => {
    if (samples) await routeEvidence(page);
    await page.goto("/explore/");
    await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
    await judge(page, `the explorer on ${what}`, ".lapse__controls button");
  });
}
