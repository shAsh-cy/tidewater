// The accessibility scan of the landing page in every state a reader can bring it to, and what a
// screen reader hears while the time-lapse plays.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { AxeResults } from "axe-core";
import { DESKTOP, PHONE, withoutWebGl } from "./support";

interface State {
  readonly name: string;
  readonly size?: { readonly width: number; readonly height: number };
  readonly prepare?: (page: Page) => Promise<void>;
  readonly arrange?: (page: Page) => Promise<void>;
}

const press = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).click();

const STATES: readonly State[] = [
  { name: "as it opens" },
  { name: "without WebGL2", prepare: withoutWebGl },
  { name: "with the files compacted", arrange: (page) => press(page, "Compact them") },
  {
    name: "at the last moment of the time-lapse",
    arrange: (page) => page.getByRole("slider", { name: "Moment" }).press("End"),
  },
  { name: "where the deleted row is back", arrange: (page) => press(page, "Does not check") },
  { name: "with the menu of a phone open", size: PHONE, arrange: (page) => press(page, "Menu") },
];

/** Takes the moving water away: the scan cannot tell a colour behind it and would skip all contrast. */
async function onPlainColour(page: Page): Promise<void> {
  await page.evaluate(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(
      ".water { display: none } .section::before, .section::after, .veil::before { content: none !important }",
    );
    document.adoptedStyleSheets.push(sheet);
  });
}

async function open(page: Page, colorScheme: "light" | "dark"): Promise<void> {
  await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.locator(".hero__files")).toBeVisible();
}

const scanContrast = (page: Page) => new AxeBuilder({ page }).include("main").withRules("color-contrast");

const targets = (results: AxeResults["violations"]) =>
  results.flatMap(({ nodes }) => nodes.map((node) => node.target.join(" ")));

for (const colorScheme of ["light", "dark"] as const) {
  for (const { name, size = DESKTOP, prepare, arrange } of STATES) {
    test(`the scan finds nothing in the ${colorScheme} theme ${name}`, async ({ page }) => {
      await page.setViewportSize(size);
      await prepare?.(page);
      await open(page, colorScheme);
      await arrange?.(page);
      const whole = await new AxeBuilder({ page }).analyze();
      expect(whole.violations.map(({ id, nodes }) => [id, nodes.map((node) => node.target)])).toEqual([]);
    });
  }

  test(`the text of the sections keeps its contrast in the ${colorScheme} theme`, async ({ page }) => {
    await open(page, colorScheme);
    await onPlainColour(page);
    for (const engine of ["Checks before it commits", "Does not check"]) {
      await press(page, engine);
      const { passes, violations } = await scanContrast(page)
        .exclude(".stage")
        .exclude(".square--critical")
        .analyze();
      expect(targets(violations)).toEqual([]);
      // The rule judged the text and did not pass over it.
      expect(targets(passes).length).toBeGreaterThan(60);
    }
  });
}

test("nothing is announced while the time-lapse plays by itself", async ({ page }) => {
  await page.addInitScript(() => {
    const said: string[] = [];
    Object.assign(window, { said });
    new MutationObserver((changes) => {
      for (const { target } of changes) {
        const element = target instanceof Element ? target : target.parentElement;
        const region = element?.closest("[role=status], [role=alert], [aria-live], output");
        if (region) said.push(region.textContent);
      }
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await page.goto("/");
  await expect(page.locator(".hero__files")).toBeVisible();
  await page.evaluate(() => {
    document.getElementById("lapse")?.scrollIntoView({ behavior: "instant" });
    (window as unknown as { said: string[] }).said.length = 0;
  });
  await expect(page.locator(".lapse__count")).toHaveText(/^[5-9] of/);
  expect(await page.evaluate(() => (window as unknown as { said: string[] }).said)).toEqual([]);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the place of the merged file has a readable name in the ${colorScheme} theme`, async ({ page }) => {
    await open(page, colorScheme);
    await onPlainColour(page);
    const { violations } = await new AxeBuilder({ page })
      .include(".stage")
      .withRules("color-contrast")
      .analyze();
    expect(targets(violations)).toEqual([]);
  });
}

test("the scan finds nothing in the explorer", async ({ page }) => {
  const found: Record<string, string[]> = {};
  for (const view of ["timelapse", "matrix", "cost", "teeth"]) {
    await page.goto(`/explore/#/${view}`);
    await expect(page.locator(`#view-panel-${view}`)).toBeVisible();
    const { violations } = await new AxeBuilder({ page }).analyze();
    if (violations.length > 0) found[view] = violations.map(({ id }) => id);
  }
  expect(found).toEqual({});
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the word for a finding can be read in the ${colorScheme} theme`, async ({ page }) => {
    await open(page, colorScheme);
    await onPlainColour(page);
    const { passes, violations } = await new AxeBuilder({ page })
      .include(".square--critical")
      .withRules("color-contrast")
      .analyze();
    expect(targets(violations)).toEqual([]);
    expect(targets(passes)).toHaveLength(1);
  });
}

test("in forced colours the chosen engine looks different from the other", async ({ page }) => {
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  await page.goto("/");
  const checks = page.getByRole("button", { name: "Checks before it commits" });
  await page.evaluate(() => document.fonts.ready);
  await expect(checks).toHaveAttribute("aria-pressed", "false");
  const other = await checks.screenshot();
  await checks.click();
  await expect(checks).toHaveAttribute("aria-pressed", "true");
  await checks.blur();
  await page.mouse.move(0, 0);
  expect((await checks.screenshot()).equals(other)).toBe(false);
});

/** Text that something hides, cuts off or pushes off the page, with the element on top of it. */
function hiddenText(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const seen = (el: Element) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    const cut = (el: Element, x: number, y: number) => {
      for (let box: Element | null = el; box; box = box.parentElement) {
        const { left, right, top, bottom } = box.getBoundingClientRect();
        if (getComputedStyle(box).overflowX !== "visible" && (x < left || x > right || y < top || y > bottom))
          return box.className;
      }
      return x < 0 || x > innerWidth ? "the edge of the page" : null;
    };
    const found: string[] = [];
    const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) {
      const { parentElement: el, textContent: text } = texts.currentNode;
      if (!el || !text?.trim() || !seen(el) || el.closest(".tw-visually-hidden")) continue;
      const range = document.createRange();
      range.selectNodeContents(texts.currentNode);
      for (const i of [...range.getClientRects()].keys()) {
        el.scrollIntoView({ block: "center", behavior: "instant" });
        const rect = range.getClientRects()[i];
        if (!rect || rect.width < 4) continue;
        const y = rect.top + rect.height / 2;
        for (const x of [rect.left + 2, rect.left + rect.width / 2, rect.right - 4]) {
          const top = document.elementsFromPoint(x, y).find(seen);
          const by = cut(el, x, y) ?? (top && !top.contains(el) && !el.contains(top) ? top.className : null);
          if (by !== null) found.push(`"${text.trim().slice(0, 40)}" by ${by}`);
        }
      }
    }
    return [...new Set(found)];
  });
}

for (const size of [DESKTOP, PHONE]) {
  test(`no text is covered or cut with the text spacing of WCAG 1.4.12 at ${size.width}`, async ({
    page,
  }) => {
    await page.setViewportSize(size);
    await open(page, "light");
    await page.evaluate(() => document.fonts.ready);
    expect(await hiddenText(page), "as designed").toEqual([]);
    await page.evaluate(() => {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(
        "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important } p { margin-bottom: 2em !important }",
      );
      document.adoptedStyleSheets.push(sheet);
    });
    const next = page.locator(".story__tank button");
    for (let step = 1; step <= 4; step += 1) {
      expect(await hiddenText(page), `step ${step} of the story`).toEqual([]);
      await next.click();
    }
  });
}
