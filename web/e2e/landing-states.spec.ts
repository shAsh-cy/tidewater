// The landing page in the hands of a reader who is quick, resizes the window, zooms in, goes back and
// forth, and has settings of their own.
import { expect, test, type Page } from "@playwright/test";
import { DESKTOP } from "./support";

async function open(page: Page, address = "/"): Promise<void> {
  await page.goto(address);
  await expect(page.locator(".hero__files")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}

/** Problems the page reports while a test runs. */
function watch(page: Page): readonly string[] {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  return problems;
}

const moment = (page: Page) => page.getByRole("slider", { name: "Moment" });

/** The picture of a moment, once the time-lapse has drawn it. */
async function pictureOf(page: Page, frame: number): Promise<string> {
  await moment(page).fill(String(frame));
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  return page.locator(".lapse__basin").evaluate((canvas) => (canvas as HTMLCanvasElement).toDataURL());
}

test("a moment looks the same after playing, pausing, seeking, a new size and a new theme", async ({
  page,
}) => {
  const problems = watch(page);
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await open(page);
  await page.locator(".lapse__basin").scrollIntoViewIfNeeded();
  const clean = await pictureOf(page, 9);
  const play = page.locator(".lapse__controls button");
  for (let i = 0; i < 6; i += 1) await play.click();
  for (const frame of [18, 0, 17, 3]) {
    await moment(page).fill(String(frame));
    await play.click();
  }
  await page.setViewportSize({ width: 820, height: 1180 });
  await page.getByRole("button", { name: "Dark theme" }).click();
  await play.click();
  expect(await pictureOf(page, 9)).not.toBe(clean);
  await page.setViewportSize(DESKTOP);
  await page.getByRole("button", { name: "Light theme" }).click();
  await expect.poll(() => pictureOf(page, 9)).toBe(clean);
  await expect(page.locator(".lapse__count")).toHaveText("10 of 19");
  await expect(play).toHaveText("Play");
  expect(problems).toEqual([]);
});

test("the files on the water end where the last of many quick presses left them", async ({ page }) => {
  const problems = watch(page);
  // Without motion the page does not press the button itself.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  const button = page.locator(".hero__files button");
  await button.evaluate((el: HTMLButtonElement) => {
    for (let i = 0; i < 21; i += 1) el.click();
  });
  await expect(button).toHaveText("Break them up");
  await expect(page.locator(".hero__files strong")).toHaveText("2 well-sized files");
  expect(problems).toEqual([]);
});

test("back and forward lead between the landing page and a view of the explorer", async ({ page }) => {
  const problems = watch(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  await page.getByRole("link", { name: "Open it in the explorer" }).click();
  await expect(page).toHaveURL(/\/explore\/#\/timelapse$/);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: /Does table/ })).toBeVisible();
  await expect(page.locator(".hero__files button")).toHaveText("Compact them");
  await page.goForward();
  await expect(page.getByRole("slider", { name: /Frame/ })).toBeVisible();
  expect(problems).toEqual([]);
});

// 1366 by 768 at a zoom of 200 percent, a phone on its side, and a large screen.
for (const size of [
  { width: 683, height: 384 },
  { width: 844, height: 390 },
  { width: 1920, height: 1080 },
]) {
  test(`the page does not scroll sideways at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await open(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(size.width);
  });
}
