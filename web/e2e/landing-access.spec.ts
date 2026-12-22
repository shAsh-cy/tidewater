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
