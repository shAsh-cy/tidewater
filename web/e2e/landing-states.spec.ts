// The landing page in the hands of a reader who is quick, resizes the window, zooms in, goes back and
// forth, and has settings of their own.
import { expect, test, type Page } from "@playwright/test";
import { DESKTOP, openHeld, PHONE, untilDrawn, withoutWebGl } from "./support";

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
  await expect(page).toHaveURL(/\/explore\/$/);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: /Does table/ })).toBeVisible();
  await expect(page.locator(".hero__files button")).toHaveText("Compact them");
  await page.goForward();
  await expect(page.getByRole("slider", { name: "Moment" })).toBeVisible();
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

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("without JavaScript the page says what the project is and where to read on", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("body")).toContainText("Tidewater");
    await expect(page.getByRole("link").first()).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "Does table maintenance lose your data?",
    );
    await expect(page.locator(".hero__lede")).toContainText(
      "Tidewater is a command-line tool that runs on your computer",
    );
    await expect(page.getByRole("heading", { name: "What the runs found" })).toBeVisible();
    // Nothing is offered that only the script could answer.
    await expect(page.getByRole("button")).toHaveCount(4);
    for (const step of await page.getByRole("button").all()) await expect(step).toHaveText(/\w/);
  });

  for (const [colorScheme, ink] of [
    ["light", "rgb(5, 42, 82)"],
    ["dark", "rgb(234, 247, 255)"],
  ] as const) {
    test(`without JavaScript the page has the colours of the ${colorScheme} theme`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto("/");
      await expect(page.getByRole("heading", { level: 1 })).toHaveCSS("color", ink);
      await expect(page.locator(".water")).toHaveCSS("background-image", /linear-gradient\(rgb/);
    });
  }
});

for (const [address, heading] of [
  ["/#/matrix", "Every engine in every scenario"],
  ["/#/teeth", "Bugs planted on purpose"],
] as const) {
  test(`an old address of the explorer still opens its view: ${address}`, async ({ page }) => {
    await page.goto(address);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible({ timeout: 8000 });
  });
}

/** The share of the pixels of a line of the headline that have the colour of its letters. */
async function inkOf(page: Page, line: number): Promise<number> {
  const clip = await page.locator(".hero__title span").nth(line).boundingBox();
  if (!clip) throw new Error("the line has no box");
  const image = (await page.screenshot({ clip })).toString("base64");
  return page.evaluate(async (data) => {
    const picture = new Image();
    picture.src = `data:image/png;base64,${data}`;
    await picture.decode();
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [picture.width, picture.height];
    const context = canvas.getContext("2d");
    if (!context) return 0;
    context.drawImage(picture, 0, 0);
    const { data: pixels } = context.getImageData(0, 0, canvas.width, canvas.height);
    let ink = 0;
    // The ink of the light theme is #052a52. Nothing on the sea behind the letters is as dark.
    for (let i = 0; i < pixels.length; i += 4)
      if ((pixels[i] ?? 0) + (pixels[i + 1] ?? 0) + (pixels[i + 2] ?? 0) < 170) ink += 1;
    return ink / (pixels.length / 4);
  }, image);
}

// A phone on its side, and 1366 by 768 at a zoom of 400 percent.
for (const size of [
  { width: 844, height: 390 },
  { width: 341, height: 192 },
]) {
  test(`every line of the headline can be read at ${size.width}x${size.height}`, async ({
    page,
    browser,
    baseURL,
  }) => {
    const plain = await browser.newPage({ viewport: size, colorScheme: "light" });
    await withoutWebGl(plain);
    await plain.goto(baseURL ?? "/");
    await plain.evaluate(() => document.fonts.ready);
    await page.setViewportSize(size);
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await open(page);
    await expect(page.locator("h1")).toHaveAttribute("data-drawn");
    for (const line of [0, 1, 2]) {
      const share = (await inkOf(page, line)) / (await inkOf(plain, line));
      expect(share, `line ${line + 1}`).toBeGreaterThan(0.8);
    }
    await plain.close();
  });
}

for (const size of [DESKTOP, PHONE]) {
  test(`the compaction that plays by itself leaves the headline readable at ${size.width}`, async ({
    page,
  }) => {
    // Every frame is drawn in software, sixty for a second of the page.
    test.setTimeout(240_000);
    await page.setViewportSize(size);
    await page.emulateMedia({ colorScheme: "light" });
    await openHeld(page);
    const panel = page.locator(".hero__files strong");
    const lines = [0, 1, 2];
    const before = await Promise.all(lines.map((line) => inkOf(page, line)));
    await page.clock.fastForward(5500);
    await expect(panel).toHaveText("30 small files");
    await page.clock.fastForward(600);
    await expect(panel).toHaveText("2 well-sized files");
    // While the files burst, while the ring spreads and while the merged files come up.
    for (const ms of [100, 300, 300, 400]) {
      await page.clock.runFor(ms);
      for (const line of lines)
        expect((await inkOf(page, line)) / (before[line] ?? 1), `line ${line + 1}`).toBeGreaterThan(0.9);
    }
  });
}

test("the page does not scroll sideways at 320 pixels, which is 1280 at a zoom of 400 percent", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test("the text is there before the script, and stays where it is when the script takes over", async ({
  page,
}) => {
  const problems = watch(page);
  let release: (() => void) | undefined;
  const held = new Promise<void>((done) => {
    release = done;
  });
  await page.route("**/*.js", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/", { waitUntil: "commit" });
  const parts = page.locator(".site-header__home, .hero__title span, .hero__lede > p");
  await expect(parts.last()).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  const places = () =>
    parts.evaluateAll((all) =>
      all.map((el) => {
        const { x, y, width, height } = el.getBoundingClientRect();
        return [x, y, width, height].map(Math.round);
      }),
    );
  const before = await places();
  release?.();
  await expect(page.locator("h1")).toHaveAttribute("data-drawn");
  expect(await places()).toEqual(before);
  // React says so when the page of the build is not the one it would have drawn.
  expect(problems).toEqual([]);
});

test("the water is paused by keyboard, stays so for the visit, and starts nothing by itself", async ({
  page,
}) => {
  await openHeld(page);
  const pause = page.getByRole("button", { name: "Pause the water" });
  const resume = page.getByRole("button", { name: "Resume the water" });
  const picture = () => page.screenshot({ clip: { x: 0, y: 380, width: 1366, height: 200 } });
  const moving = await picture();
  await page.clock.runFor(500);
  expect((await picture()).equals(moving)).toBe(false);
  await pause.press("Enter");
  await expect(resume).toBeFocused();
  await page.clock.runFor(100);
  const still = await picture();
  await page.clock.runFor(7000);
  expect((await picture()).equals(still)).toBe(true);
  await expect(page.locator(".hero__files strong")).toHaveText("30 small files");
  await page.reload();
  await untilDrawn(page);
  await expect(resume).toBeVisible();
  await resume.press("Space");
  await expect(pause).toBeVisible();
});
