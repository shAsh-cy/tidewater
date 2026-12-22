import { describe, expect, it, vi } from "vitest";
import { luminance } from "../design/tokens";
import { canvasContext } from "../testing/setup";
import { applyWaterColors, edgeMask } from "./css";
import { EDGE, edgeCell } from "./dither";
import { rgb, unit, WATER } from "./ramps";

describe("the ramps", () => {
  it.each(["light", "dark"] as const)("get darker at every step in the %s theme", (theme) => {
    const light = WATER[theme].ramp.map(luminance);
    expect(light).toHaveLength(8);
    expect(light).toEqual([...light].sort((a, b) => b - a));
  });

  it("give a colour to canvas code from 0 to 255 and to shaders from 0 to 1", () => {
    expect(rgb("#ff8000")).toEqual([255, 128, 0]);
    expect(unit("#ff0033")).toEqual([1, 0, 0.2]);
  });

  it("reach style sheets as custom properties", () => {
    const element = document.createElement("div");
    applyWaterColors(element, "dark");
    expect(element.style.getPropertyValue("--water-tone-7")).toBe("#041730");
    expect(element.style.getPropertyValue("--water-warm-1")).toBe("#ff9e66");
    expect(element.style.getPropertyValue("--water-deep-0")).toBe("#d9f1ff");
    expect(element.style.getPropertyValue("--water-ink")).toBe("#eaf7ff");
  });

  it("replace the colours of the other theme when the theme changes", () => {
    const element = document.createElement("div");
    applyWaterColors(element, "dark");
    applyWaterColors(element, "light");
    const fresh = document.createElement("div");
    applyWaterColors(fresh, "light");
    expect(element.style.cssText).toBe(fresh.style.cssText);
    expect(fresh.style).toHaveLength(15);
  });
});

describe("the edge as a mask", () => {
  it("fills one pixel for each cell of the lower section and holds no colour of its own", () => {
    vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:image/png;base64,AA");
    expect(edgeMask()).toBe("url(data:image/png;base64,AA)");
    const cells = Array.from({ length: EDGE.columns * EDGE.rows }, (_, i) => [
      i % EDGE.columns,
      Math.floor(i / EDGE.columns),
    ]);
    expect(canvasContext.fillRect.mock.calls).toEqual(
      cells.filter(([x = 0, y = 0]) => edgeCell(x, y)).map(([x, y]) => [x, y, 1, 1]),
    );
    expect(canvasContext.fillStyle).toBe("");
    vi.restoreAllMocks();
  });
});
