import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FileBox, Scenario } from "../generated/report";
import { published } from "../testing/harness";
import { fakeBrowser, type FakeBrowser } from "../water/testing/fakeBrowser";
import { attachBasin, type BasinState } from "./BasinView";
import { pack, paint, SKINS, type Pixels } from "./paint";
import { BasinPlan, fullestFrame, GAP, mergesAt, partitionNames } from "./plan";
import { isSmall } from "./size";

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
        const places = (list: typeof blocks) => list.map(({ id, x, y, w, h }) => ({ id, x, y, w, h }));
        for (const place of places(blocks)) expect(places(now)).toContainEqual(place);
      });
    }
  });
});

/** Scenarios with one to three partitions and files from a byte to twenty targets, from a seed. */
function randomScenario(seed: number): Scenario {
  let state = seed * 7919 + 1;
  const random = (below: number) => {
    state = (state * 48271) % 2147483647;
    return state % below;
  };
  const target = 1000;
  const names = Array.from({ length: 1 + random(3) }, (_, k) => `part=${k}`);
  let id = 0;
  let parts = names.map((partition) => ({ partition, files: [] as FileBox[] }));
  const frames = Array.from({ length: 8 }, (_, index) => {
    const merges = index > 0 && random(4) === 0;
    parts = parts.map(({ partition, files }) => {
      const bytes = files.reduce((sum, file) => sum + file[1], 0);
      if (merges && files.length > 1) return { partition, files: [[(id += 1), bytes, 1, 0, 0]] };
      const size = () => 1 + random([10, 400, 2000, 20_000][random(4)] ?? 1);
      const added = Array.from({ length: random(6) }, (): FileBox => [(id += 1), size(), 1, 0, 0]);
      return { partition, files: [...files, ...added] };
    });
    return {
      ...heal.frames[0],
      partitions: parts,
      step: { op: merges ? "compact" : "append", outcome: "committed" },
    };
  });
  return { ...heal, target_file_size_bytes: target, frames } as unknown as Scenario;
}

describe("any scenario", () => {
  const seeds = Array.from({ length: 60 }, (_, seed) => seed);

  it("draws a file to its bytes to within one cell of width, and never past the basin", () => {
    for (const seed of seeds) {
      const scenario = randomScenario(seed);
      const plan = new BasinPlan(scenario, 375, 110);
      scenario.frames.forEach((frame, index) => {
        for (const [k, { blocks, height }] of plan.at(index, 1).entries()) {
          const files = frame.partitions[k]?.files ?? [];
          expect(blocks.map(({ id }) => id).sort()).toEqual(files.map(([id]) => id).sort());
          for (const block of blocks) {
            const bytes = files.find(([id]) => id === block.id)?.[1] ?? 0;
            expect(Math.abs(block.w - plan.area(bytes) / block.h)).toBeLessThanOrEqual(1);
            expect(block.x + block.w).toBeLessThanOrEqual(plan.width);
            expect(block.y + block.h).toBeLessThanOrEqual(height);
          }
        }
      });
    }
  });

  it("keeps the identity of every file during a change, and moves it from its old place to its new one", () => {
    for (const seed of seeds) {
      const scenario = randomScenario(seed);
      const plan = new BasinPlan(scenario, 375, 110);
      for (let index = 1; index < scenario.frames.length; index += 1) {
        const [was, now] = [plan.at(index - 1, 1), plan.at(index, 1)];
        for (const progress of [0, 0.3, 0.7, 0.99]) {
          plan.at(index, progress).forEach(({ blocks }, k) => {
            const [from, to] = [was[k]?.blocks ?? [], now[k]?.blocks ?? []];
            const ids = blocks.map(({ id }) => id);
            expect(new Set(ids).size).toBe(ids.length);
            expect(new Set(ids)).toEqual(new Set([...from, ...to].map(({ id }) => id)));
            for (const block of blocks) {
              const [a, b] = [from, to].map((all) => all.find(({ id }) => id === block.id));
              if (!a || !b) continue;
              expect(block.gone).toBe(0);
              expect(block.x).toBeGreaterThanOrEqual(Math.min(a.x, b.x));
              expect(block.x).toBeLessThanOrEqual(Math.max(a.x, b.x));
            }
          });
        }
      }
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

  it("leaves a basin without files dry", () => {
    const [, empty] = plan.at(0, 1);
    expect(empty?.blocks).toEqual([]);
    const [from, to] = [empty?.top ?? 0, (empty?.top ?? 0) + (empty?.height ?? 0)];
    for (const time of [0, 1, 2.5]) {
      const cells = picture(plan, 0, 1, time).slice(from * plan.width, to * plan.width);
      expect(cells.filter((cell) => cell !== SKINS.light.air)).toHaveLength(0);
    }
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

it("finds the first moment with the most files, and the start of a scenario without any", () => {
  const counts = heal.frames.map((frame) => frame.partitions.flatMap((p) => p.files).length);
  const fullest = fullestFrame(heal);
  expect(fullest).toBeGreaterThan(0);
  expect(counts.findIndex((n) => n === Math.max(...counts))).toBe(fullest);
  expect(fullestFrame({ ...heal, frames: [] })).toBe(0);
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
