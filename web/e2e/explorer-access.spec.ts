// The accessibility scan of every state of the explorer, and of the guide, in both themes.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { SHOTS } from "./states";
import { DESKTOP, onPlainColour, PHONE, routePublished } from "./support";

for (const size of [DESKTOP, PHONE]) {
  test.describe(`the scan finds nothing at ${size.width}`, () => {
    test.use({ viewport: size, reducedMotion: "reduce", colorScheme: "light" });
    for (const shot of SHOTS.filter(({ address }) => address !== "/")) {
      test(shot.name, async ({ page }) => {
        await routePublished(page, shot.overrides);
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
