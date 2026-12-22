// The accessibility scan of every state of the explorer, and of the guide, in both themes.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { SHOTS } from "./states";
import { DESKTOP, onPlainColour, PHONE, routePublished } from "./support";

for (const size of [DESKTOP, PHONE]) {
  test.describe(`the scan finds nothing at ${size.width}`, () => {
    test.use({ viewport: size, reducedMotion: "reduce", colorScheme: "light" });
    for (const shot of SHOTS.filter(({ address }) => address !== "/")) {
      test(shot.name, async ({ page }) => {
        await routePublished(page, shot.overrides);
        await shot.prepare?.(page);
        await page.goto(shot.address);
        await shot.arrange(page);
        await onPlainColour(page);
        for (const theme of ["light", "dark"]) {
          await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
          const { violations } = await new AxeBuilder({ page }).analyze();
          expect(
            violations.map(({ id, nodes }) => [id, nodes.map(({ target }) => target.join(" "))]),
            theme,
          ).toEqual([]);
          if (theme === "light") await page.getByRole("button", { name: "Dark theme" }).click();
        }
      });
    }
  });
}

test.describe("with forced colours", () => {
  test.beforeEach(async ({ page }) => {
    await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  });

  /** How each of the elements looks. Two that look the same give one entry. */
  async function looks(page: Page, selector: string): Promise<number> {
    await expect(page.locator(selector).first()).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    const shots = [];
    for (const one of await page.locator(selector).all())
      shots.push((await one.screenshot()).toString("base64"));
    return new Set(shots).size;
  }

  test("each kind of search has a mark of its own", async ({ page }) => {
    await page.goto("/explore/bugs/");
    expect(await looks(page, ".marks__key .mark")).toBe(3);
  });

  test("the open view looks unlike the same link on another view", async ({ page }) => {
    const cost = page.locator(".views").getByRole("link", { name: "Cost" });
    const look = async (address: string) => {
      await page.goto(address);
      await page.evaluate(() => document.fonts.ready);
      return (await cost.screenshot()).toString("base64");
    };
    expect(await look("/explore/cost/")).not.toBe(await look("/explore/matrix/"));
  });

  test("the key of the time-lapse keeps the colours of its picture, and two shapes", async ({ page }) => {
    await page.goto("/explore/");
    await expect(page.locator(".lapse__swatch").first()).toBeVisible();
    const swatches = await page.locator(".lapse__swatch--small, .lapse__swatch--good").evaluateAll((all) =>
      all.map((one) => {
        const { backgroundColor, height } = getComputedStyle(one, "::before");
        return { backgroundColor, height };
      }),
    );
    expect(new Set(swatches.map((one) => one.backgroundColor)).size).toBe(2);
    expect(new Set(swatches.map((one) => one.height)).size).toBe(2);
  });
});
