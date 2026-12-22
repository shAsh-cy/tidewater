import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Scenario } from "../generated/report";
import { published } from "../testing/harness";
import { fakeBrowser, type FakeBrowser } from "../water/testing/fakeBrowser";
import { attachBasin, type BasinState } from "./BasinView";
import { pack, paint, SKINS, type Pixels } from "./paint";
import { BasinPlan, GAP, isSmall, mergesAt, partitionNames } from "./plan";

const heal = published("scenarios/tidewater-fragment-and-heal.json", "scenario");
const pressure = published("scenarios/tidewater-merge-pressure.json", "scenario");
const MERGE = heal.frames.findIndex((_, i) => mergesAt(heal, i));
const SIZES = [
  [375, 110],
  [114, 87],
] as const;

function picture(plan: BasinPlan, frame: number, progress: number, time = 0): Uint32Array {
  const height = plan.names.length * (plan.basinHeight + GAP);
  const pixels: Pixels = { data: new Uint32Array(plan.width * height), width: plan.width, height };
  paint(pixels, plan.at(frame, progress), progress, time, SKINS.light);
  return pixels.data;
}

describe.each([heal, pressure])("the plan of $name", (scenario: Scenario) => {
  it.each(SIZES)(
    "draws every file to its bytes, inside its basin and clear of the others, at %i by %i",
    (w, h) => {
      const plan = new BasinPlan(scenario, w, h);
      scenario.frames.forEach((frame, index) => {
        plan.at(index, 1).forEach(({ blocks, height }, k) => {
          const files = frame.partitions.find((p) => p.partition === plan.names[k])?.files ?? [];
          expect(blocks).toHaveLength(files.length);
          for (const block of blocks) {
            const bytes = files.find((file) => file[0] === block.id)?.[1] ?? 0;
            // The width is the area over the height, to the nearest cell.
            expect(Math.abs(block.w - plan.area(bytes) / block.h)).toBeLessThanOrEqual(1);
            expect(block.x).toBeGreaterThanOrEqual(0);
            expect(block.x + block.w).toBeLessThanOrEqual(w);
            expect(block.y).toBeGreaterThanOrEqual(0);
            expect(block.y + block.h).toBeLessThanOrEqual(height);
            for (const other of blocks) {
              if (other === block) continue;
              const apart =
                block.x + block.w <= other.x ||
                other.x + other.w <= block.x ||
                block.y + block.h <= other.y ||
                other.y + other.h <= block.y;
              expect(apart).toBe(true);
            }
          }
        });
      });
    },
  );

  it("keeps a file in its place while other files are only added", () => {
    const plan = new BasinPlan(scenario, 375, 110);
    for (let index = 1; index < scenario.frames.length; index += 1) {
      const [before, after] = [plan.at(index - 1, 1), plan.at(index, 1)];
      before.forEach(({ blocks }, k) => {
        const now = after[k]?.blocks ?? [];
        if (blocks.some((block) => !now.some((b) => b.id === block.id))) return;
        for (const block of blocks) expect(now).toContainEqual(block);
      });
    }
  });
});

describe("the change between two frames", () => {
  const plan = new BasinPlan(heal, 375, 110);

  it("draws the small files together while the merged file appears", () => {
    const [half] = plan.at(MERGE, 0.5);
    const merged = half?.blocks.find((block) => !block.small);
    const small = half?.blocks.filter((block) => block.small) ?? [];
    expect(small).toHaveLength(15);
    expect(merged?.gone).toBeGreaterThan(0);
    expect(merged?.gone).toBeLessThan(1);
    for (const block of small) {
      expect(block.gone).toBeGreaterThan(0);
      expect(block.x + block.w).toBeLessThanOrEqual((merged?.x ?? 0) + (merged?.w ?? 0) + 20);
    }
    expect(plan.at(MERGE, 1)[0]?.blocks).toHaveLength(1);
  });

  it("lets a new file fall in and raises the water with the bytes", () => {
    const [start] = plan.at(1, 0);
    const [end] = plan.at(1, 1);
    expect(start?.blocks.filter((block) => block.falls)).toHaveLength(2);
    expect(end?.level).toBeGreaterThan(start?.level ?? 0);
    expect(end?.stir).toBe(0);
  });

  it("clears files that go without a successor", () => {
    const dropped = pressure.frames.findIndex((frame, i) => {
      return frame.partitions.length < (pressure.frames[i - 1]?.partitions.length ?? 0);
    });
    const basins = new BasinPlan(pressure, 375, 110).at(dropped, 0.5);
    expect(basins[0]?.blocks.every((block) => block.gone === 0.5 && !block.falls)).toBe(true);
  });

  it("paints the same pixels for the same frame, progress and time", () => {
    expect(picture(plan, MERGE, 0.4, 2)).toEqual(picture(plan, MERGE, 0.4, 2));
    expect(picture(plan, MERGE, 1)).not.toEqual(picture(plan, MERGE - 1, 1));
  });

  it("covers as many cells of a file as the plan says", () => {
    const [small, body, edge] = SKINS.light.good;
    const cells = picture(plan, MERGE, 1).filter((c) => c === small || c === body || c === edge).length;
    const wanted = plan.at(MERGE, 1).flatMap((basin) => basin.blocks);
    expect(cells).toBe(wanted.reduce((sum, block) => sum + block.w * block.h, 0));
  });
});

it("packs a colour for the pixels of a canvas", () => {
  const bytes = new Uint8Array(new Uint32Array([pack("#102030")]).buffer);
  expect([...bytes]).toEqual([0x10, 0x20, 0x30, 255]);
});

it("names partitions in the order they appear, and tells small files by the target", () => {
  expect(partitionNames(heal)).toEqual(["ts_day=2025-12-01", "ts_day=2025-12-02"]);
  expect(isSmall([1, 90, 1, 0, 0], 200)).toBe(true);
  expect(isSmall([1, 100, 1, 0, 0], 200)).toBe(false);
});

describe("the view on a canvas", () => {
  let browser: FakeBrowser;
  let state: BasinState;
  let next: ReturnType<typeof vi.fn<() => void>>;
  let changed: () => void;
  let put: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    browser = fakeBrowser();
    vi.stubGlobal(
      "ImageData",
      class {
        readonly data: Uint8ClampedArray;
        constructor(
          readonly width: number,
          readonly height: number,
        ) {
          this.data = new Uint8ClampedArray(width * height * 4);
        }
      },
    );
    put = vi.fn();
    HTMLCanvasElement.prototype.getContext = (() => ({ putImageData: put })) as never;
    state = { frame: 0, playing: false, theme: "light", reducedMotion: false };
    next = vi.fn<() => void>();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function attach() {
    const canvas = document.createElement("canvas");
    const stop = attachBasin(canvas, {
      scenario: heal,
      read: () => state,
      subscribe: (listener) => {
        changed = listener;
        return () => {
          changed = () => undefined;
        };
      },
      next,
    });
    return { canvas, stop };
  }

  const set = (patch: Partial<BasinState>) => {
    state = { ...state, ...patch };
    changed();
  };

  it("draws only while it is on the screen and the tab is shown", () => {
    const { canvas, stop } = attach();
    expect(browser.pending()).toBe(0);
    browser.see(canvas, true);
    browser.frame();
    expect(put).toHaveBeenCalledTimes(1);
    browser.hide(true);
    expect(browser.pending()).toBe(0);
    browser.hide(false);
    expect(browser.pending()).toBe(1);
    browser.see(canvas, false);
    expect(browser.pending()).toBe(0);
    stop();
    expect(browser.observed()).toBe(0);
  });

  it("asks for the next frame once the change has been seen", () => {
    const { canvas } = attach();
    browser.see(canvas, true);
    set({ playing: true, frame: 1 });
    for (let i = 0; i < 10; i += 1) browser.frame(50);
    expect(next).not.toHaveBeenCalled();
    for (let i = 0; i < 3; i += 1) browser.frame(50);
    expect(next).toHaveBeenCalled();
  });

  it("draws one frame per change with reduced motion, and steps only while asked to play", () => {
    state = { ...state, reducedMotion: true };
    const { canvas } = attach();
    browser.see(canvas, true);
    browser.frame();
    expect(browser.pending()).toBe(0);
    set({ frame: 5 });
    browser.frame();
    expect(put).toHaveBeenCalledTimes(2);
    expect(browser.pending()).toBe(0);
    set({ playing: true });
    for (let i = 0; i < 18; i += 1) browser.frame(50);
    expect(next).toHaveBeenCalled();
  });
});
