// The landing page as built: complete at every size, usable without a pointer, without motion and
// without WebGL2, and at rest when nobody looks.
import { expect, test, type Page } from "@playwright/test";
import { DESKTOP, openHeld, PHONE, TABLET, WIDE, withoutWebGl } from "./support";

const SIZES = [WIDE, DESKTOP, TABLET, PHONE] as const;

const control = (page: Page) => page.locator(".hero__files button");

async function open(page: Page, address = "/"): Promise<void> {
  await page.goto(address);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}

/** Counts the animation frames the page runs in a while. */
function framesIn(page: Page, ms: number): Promise<number> {
  return page.evaluate(async (wait) => {
    const { count } = window as unknown as { count: { frames: number } };
    // What was asked for before may still run.
    await new Promise((done) => setTimeout(done, 400));
    const before = count.frames;
    await new Promise((done) => setTimeout(done, wait));
    return count.frames - before;
  }, ms);
}

async function countFrames(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const count = { frames: 0 };
    const original = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (callback) =>
      original((now) => {
        count.frames += 1;
        callback(now);
      });
    Object.assign(window, { count });
  });
}

test("the page loads without an error, a policy violation or a request for data", async ({ page }) => {
  const problems: string[] = [];
  const requests: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("request", (request) => requests.push(request.url()));
  await open(page);
  await expect(control(page)).toBeVisible();
  expect(problems).toEqual([]);
  const origin = new URL(page.url()).origin;
  expect(requests.filter((url) => !url.startsWith(origin) && !url.startsWith("data:"))).toEqual([]);
  expect(requests.filter((url) => url.includes("/evidence/"))).toEqual([]);
});

test("the built style sheet keeps the headline in its face, width and size", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await open(page);
  const style = await page.getByRole("heading", { level: 1 }).evaluate((h1) => {
    const { fontFamily, fontSize, fontStretch, fontWeight } = getComputedStyle(h1);
    return { fontFamily, size: Number.parseFloat(fontSize), fontStretch, fontWeight };
  });
  expect(style.fontFamily).toMatch(/^"?Anybody/);
  expect(style).toMatchObject({ fontStretch: "112.5%", fontWeight: "750" });
  expect(style.size).toBeGreaterThan(80);
  expect(await page.evaluate(() => document.fonts.check('750 20px "Anybody"'))).toBe(true);
});

for (const size of SIZES) {
  test(`the first screen is complete at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await open(page);
    await expect(control(page)).toBeVisible();
    const boxes = await page.evaluate(() =>
      [".site-header__row", ".hero__title", ".hero__lede", ".hero__files"].map((selector) => {
        const { left, top, right, bottom } =
          document.querySelector(selector)?.getBoundingClientRect() ?? new DOMRect();
        return { selector, left, top, right, bottom };
      }),
    );
    for (const [i, box] of boxes.entries()) {
      expect(box.left, box.selector).toBeGreaterThanOrEqual(0);
      expect(box.right, box.selector).toBeLessThanOrEqual(size.width);
      expect(box.bottom, box.selector).toBeLessThanOrEqual(size.height);
      for (const other of boxes.slice(i + 1)) {
        const apart =
          box.right <= other.left ||
          other.right <= box.left ||
          box.bottom <= other.top ||
          other.bottom <= box.top;
        expect(apart, `${box.selector} and ${other.selector}`).toBe(true);
      }
    }
  });

  test(`no word reaches past its box at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await open(page);
    const wide = await page.evaluate(() =>
      [...document.querySelectorAll("main :is(h2, h3, p, th, td, li, button, a), .stage :is(b, span)")]
        .filter((el) => el.clientWidth > 1 && !el.matches(".veil, .tw-visually-hidden"))
        .filter((el) => el.scrollWidth > el.clientWidth + 1)
        .map((el) => el.textContent),
    );
    expect(wide).toEqual([]);
  });
}

test("the files are compacted and broken up by keyboard", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  await expect(control(page)).toHaveText("Compact them");
  await control(page).focus();
  await page.keyboard.press("Enter");
  await expect(control(page)).toHaveText("Break them up");
  await expect(page.locator(".hero__files [role=status]")).toContainText("2 well-sized files");
  await page.keyboard.press("Space");
  await expect(control(page)).toHaveText("Compact them");
});

test("every control can be reached by keyboard and shows its focus", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  const wanted = await page.evaluate(
    () => [...document.querySelectorAll("a, button, input")].filter((el) => el.checkVisibility()).length,
  );
  const seen: string[] = [];
  let top = -1;
  for (let i = 0; i < wanted; i += 1) {
    await page.keyboard.press("Tab");
    const at = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement;
      const { outlineStyle, outlineWidth } = getComputedStyle(el);
      const order = [...document.querySelectorAll("a, button, input")].indexOf(el);
      return { order, ring: outlineStyle !== "none" && outlineWidth !== "0px", name: el.textContent };
    });
    expect(at.ring, at.name).toBe(true);
    // In the order of the document.
    expect(at.order).toBeGreaterThan(top);
    top = at.order;
    seen.push(at.name);
  }
  expect(seen).toHaveLength(wanted);
});

test("the page has one h1, headings in order, landmarks and a name for every control", async ({ page }) => {
  await open(page);
  // It appears with the first frame of the water.
  await expect(control(page)).toBeVisible();
  const levels = await page
    .locator("h1, h2, h3")
    .evaluateAll((all) => all.map((h) => Number(h.tagName.slice(1))));
  expect(levels.filter((level) => level === 1)).toHaveLength(1);
  levels.forEach((level, i) => {
    expect(level - (levels[i - 1] ?? 0)).toBeLessThanOrEqual(1);
  });
  for (const role of ["banner", "main", "contentinfo"] as const)
    await expect(page.getByRole(role)).toHaveCount(1);
  for (const role of ["button", "link", "slider", "img", "region", "navigation"] as const) {
    const all = page.getByRole(role);
    const named = page.getByRole(role, { name: /\S/ });
    expect(await named.count(), role).toBe(await all.count());
  }
});

test("with reduced motion nothing moves by itself, and a frame looks the same however it is reached", async ({
  page,
}) => {
  await countFrames(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  expect(await framesIn(page, 600)).toBe(0);
  const basin = page.locator(".lapse__basin");
  await basin.scrollIntoViewIfNeeded();
  const slider = page.getByRole("slider", { name: "Moment" });
  const picture = async (frame: number) => {
    await slider.fill(String(frame));
    await page.evaluate(
      () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
    );
    return basin.evaluate((canvas) => (canvas as HTMLCanvasElement).toDataURL());
  };
  const forward = await picture(16);
  const last = await picture(18);
  expect(await picture(16)).toBe(forward);
  await picture(15);
  await slider.press("ArrowRight");
  expect(await picture(16)).toBe(forward);
  expect(last.length).toBeGreaterThan(1000);
  await expect(page.locator(".lapse__tell")).toContainText("Compaction replaced 30 small files");
});

test("nothing is drawn while neither the water nor the time-lapse is on the screen", async ({ page }) => {
  await countFrames(page);
  await open(page);
  expect(await framesIn(page, 600)).toBeGreaterThan(0);
  await page.evaluate(() => {
    document.getElementById("cost")?.scrollIntoView({ behavior: "instant" });
  });
  expect(await framesIn(page, 600)).toBe(0);
});

test("without WebGL2 the headline and the files are told in text", async ({ page }) => {
  await withoutWebGl(page);
  await open(page);
  await expect(page.locator(".hero__files")).toContainText(
    "30 small files, compacted into 2 well-sized files",
  );
  await expect(control(page)).toHaveCount(0);
  const h1 = page.getByRole("heading", { level: 1 });
  await expect(h1).not.toHaveAttribute("data-drawn");
  await expect(h1).toHaveCSS("color", "rgb(5, 42, 82)");
});

test("a lost context takes the control away and a restored one brings it back", async ({ page }) => {
  await open(page);
  const h1 = page.getByRole("heading", { level: 1 });
  await expect(h1).toHaveAttribute("data-drawn");
  await page.evaluate(() => {
    const gl = document.querySelector<HTMLCanvasElement>(".water canvas")?.getContext("webgl2");
    Object.assign(window, { lose: gl?.getExtension("WEBGL_lose_context") });
    (window as unknown as { lose: WEBGL_lose_context }).lose.loseContext();
  });
  await expect(control(page)).toHaveCount(0);
  await expect(h1).not.toHaveAttribute("data-drawn");
  await page.evaluate(() => {
    (window as unknown as { lose: WEBGL_lose_context }).lose.restoreContext();
  });
  await expect(control(page)).toBeVisible();
  await expect(h1).toHaveAttribute("data-drawn");
});

test("the story is told by keyboard, and only one engine brings the row back", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  const verdict = page.locator(".story__verdict");
  const next = page.locator(".story__tank button");
  await next.focus();
  for (const words of ["is deleted", "is still deleted", "is back, and nobody gets an error"]) {
    await page.keyboard.press("Enter");
    await expect(verdict).toContainText(`Row 1842 ${words}`);
  }
  await page.getByRole("button", { name: "Checks before it commits" }).press("Enter");
  await expect(verdict).toContainText("Row 1842 stays deleted");
  await next.press("Enter");
  await expect(verdict).toContainText("the table has one file");
  await next.press("Enter");
  await expect(verdict).toContainText("Row 1842 is in the table");
});

test("the theme is kept on the next page and after a reload, and the way back works", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await open(page);
  await page.getByRole("button", { name: "Dark theme" }).click();
  await page.getByRole("link", { name: "Open the matrix" }).click();
  await expect(page.getByRole("heading", { name: "Every engine in every scenario" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: /Does table/ })).toBeVisible();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("the water stands still while the menu of a phone covers it", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await countFrames(page);
  await open(page);
  expect(await framesIn(page, 600)).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Menu" }).click();
  await page.waitForTimeout(200);
  expect(await framesIn(page, 600)).toBe(0);
  await page.keyboard.press("Escape");
  await expect.poll(() => framesIn(page, 300)).toBeGreaterThan(0);
});

test("the menu of a phone leads to the sections and closes", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  await page.getByRole("button", { name: "Menu" }).click();
  const menu = page.getByRole("navigation", { name: "Menu" });
  await expect(menu).toBeVisible();
  await menu.getByRole("link", { name: "Results" }).click();
  await expect(menu).toBeHidden();
  await expect(page.getByRole("heading", { name: "What the runs found" })).toBeInViewport();
});

/** The lowest contrast of a text colour with any pixel behind a box, with the text itself hidden. */
async function worstContrast(page: Page, selector: string): Promise<number> {
  const box = page.locator(selector);
  const ink = await box.evaluate((el) => getComputedStyle(el).color);
  const clip = await box.boundingBox();
  if (!clip) throw new Error(`${selector} has no box`);
  const hide = await page.addStyleTag({
    content: `${selector} * , ${selector} { color: transparent !important }`,
  });
  const image = await page.screenshot({ clip });
  await hide.evaluate((el) => {
    (el as Element).remove();
  });
  return page.evaluate(
    async ([data, color]) => {
      const picture = new Image();
      picture.src = `data:image/png;base64,${data}`;
      await picture.decode();
      const canvas = document.createElement("canvas");
      [canvas.width, canvas.height] = [picture.width, picture.height];
      const context = canvas.getContext("2d");
      if (!context) return 0;
      context.drawImage(picture, 0, 0);
      const { data: pixels } = context.getImageData(0, 0, canvas.width, canvas.height);
      const light = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
      const luminance = (r: number, g: number, b: number) =>
        0.2126 * light(r / 255) + 0.7152 * light(g / 255) + 0.0722 * light(b / 255);
      const [r = 0, g = 0, b = 0] = (color.match(/[\d.]+/g) ?? []).map(Number);
      const text = luminance(r, g, b);
      let worst = 21;
      for (let i = 0; i < pixels.length; i += 4) {
        const behind = luminance(pixels[i] ?? 0, pixels[i + 1] ?? 0, pixels[i + 2] ?? 0);
        worst = Math.min(worst, (Math.max(text, behind) + 0.05) / (Math.min(text, behind) + 0.05));
      }
      return worst;
    },
    [image.toString("base64"), ink] as const,
  );
}

for (const colorScheme of ["light", "dark"] as const) {
  for (const size of [DESKTOP, PHONE]) {
    test(`text over the water keeps its contrast in the ${colorScheme} theme at ${size.width}`, async ({
      page,
    }) => {
      // It draws many frames of water and reads them back, which takes minutes on a loaded machine.
      test.slow();
      await page.setViewportSize(size);
      await page.emulateMedia({ colorScheme });
      // An inline style sheet is how the text is hidden for the measurement.
      await page.route("/", async (route) => {
        const response = await route.fetch();
        await route.fulfill({
          response,
          body: (await response.text()).replace(/<meta\s+http-equiv[^>]*>/, ""),
        });
      });
      await openHeld(page);
      await control(page).click();
      const found: Record<string, number> = {};
      const measure = async (selector: string) => {
        found[selector] = Math.min(found[selector] ?? 21, await worstContrast(page, selector));
      };
      for (let i = 0; i < 3; i += 1) {
        await page.clock.runFor(400);
        await measure(".hero__lede > p:first-child");
        await measure(".hero__pause");
        if (size === DESKTOP) await measure(".site-header__nav");
      }
      await page.evaluate(() => {
        window.scrollTo({ top: document.body.scrollHeight, behavior: "instant" });
      });
      const water = page.locator(".water");
      await expect
        .poll(async () => {
          await page.clock.runFor(34);
          return water.getAttribute("data-view");
        })
        .toBe("deep");
      for (let i = 0; i < 2; i += 1) {
        await page.clock.runFor(400);
        await measure(".site-footer__line");
        await measure(".site-footer__links");
      }
      console.log(`contrast ${colorScheme} ${size.width}: ${JSON.stringify(found)}`);
      for (const [selector, contrast] of Object.entries(found))
        expect(contrast, selector).toBeGreaterThanOrEqual(4.5);
    });
  }
}
