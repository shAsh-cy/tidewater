import { expect, it } from "vitest";
import {
  applyTheme,
  contrast,
  mix,
  palettes,
  SEDIMENT_CONTRAST,
  sedimentGrain,
  sedimentInk,
  type Theme,
} from "./tokens";

// Every color pair of both themes is checked in contrast.test.ts, which runs scripts/check-contrast.ts.

it("computes known contrast ratios", () => {
  expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrast("#ffffff", "#ffffff")).toBe(1);
});

it("mixes two colors per channel", () => {
  expect(mix("#000000", "#ffffff", 0)).toBe("#000000");
  expect(mix("#000000", "#ffffff", 1)).toBe("#ffffff");
  expect(mix("#102030", "#304050", 0.5)).toBe("#203040");
});

it("writes the theme as custom properties", () => {
  const root = document.createElement("div");
  applyTheme(root, "dark");
  expect(root.dataset.theme).toBe("dark");
  expect(root.style.getPropertyValue("--tw-surface-raised")).toBe(palettes.dark.surfaceRaised);
  expect(root.style.getPropertyValue("--tw-space-3")).toBe("12px");
  expect(root.style.getPropertyValue("--tw-font-md")).toBe("15px");
});

it("picks the texture ink that shows better on a fill, and a grain at the wanted contrast", () => {
  for (const theme of ["light", "dark"] as Theme[]) {
    const p = palettes[theme];
    const other = (color: string) => (color === p.sedimentDark ? p.sedimentLight : p.sedimentDark);
    for (const fill of [p.sizeTiny, p.sizeSmall, p.sizeNear, p.sizeOver]) {
      const ink = sedimentInk(p, fill);
      expect(contrast(ink, fill)).toBeGreaterThanOrEqual(contrast(other(ink), fill));
      // The bisection ends just above the wanted contrast; one step of an 8-bit channel is the slack.
      expect(contrast(sedimentGrain(p, fill), fill)).toBeGreaterThanOrEqual(SEDIMENT_CONTRAST.focused - 0.03);
      expect(contrast(sedimentGrain(p, fill), fill)).toBeLessThan(SEDIMENT_CONTRAST.focused + 0.1);
      expect(contrast(sedimentGrain(p, fill, true), fill)).toBeLessThan(SEDIMENT_CONTRAST.muted + 0.1);
    }
  }
  const root = document.createElement("div");
  applyTheme(root, "light");
  const small = palettes.light.sizeSmall;
  expect(root.style.getPropertyValue("--tw-sediment-line")).toBe(sedimentInk(palettes.light, small));
  expect(root.style.getPropertyValue("--tw-sediment-grain")).toBe(sedimentGrain(palettes.light, small));
});
