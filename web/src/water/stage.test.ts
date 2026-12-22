import { describe, expect, it } from "vitest";
import { createStage, EYE, screenAt, seaAt } from "./stage";

const headline = { left: 0, top: 60, right: 900, bottom: 400, baseline: 340, size: 86 };
const stage = createStage(1366, 768, headline);
const camera = { x: 0.2, y: EYE, horizon: stage.horizon };

describe("the stage", () => {
  it("puts the water line just under the baseline and the horizon behind the letters", () => {
    expect((1 - stage.line) * 768).toBeCloseTo(340 + 86 * 0.13);
    expect(stage.horizon).toBeGreaterThan(stage.line * 2 - 1);
  });

  it("uses a fixed line on a narrow screen and without a headline", () => {
    expect(createStage(390, 844, headline).line).toBe(0.455);
    expect(createStage(1366, 768, null).line).toBe(0.455);
  });

  it("finds the same pixel again for the point of the sea under it", () => {
    const point = seaAt(stage, camera, 300, 600);
    expect(point).not.toBeNull();
    const [x, y] = screenAt(stage, camera, point ?? [0, 1]);
    expect(x * 768).toBeCloseTo(300);
    expect((1 - y) * 768).toBeCloseTo(600);
  });

  it("finds no sea in the sky", () => {
    expect(seaAt(stage, camera, 300, 100)).toBeNull();
    expect(seaAt(stage, { ...camera, horizon: camera.horizon + 2 }, 300, 100)).not.toBeNull();
  });
});
