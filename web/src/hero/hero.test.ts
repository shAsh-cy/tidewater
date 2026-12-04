import { describe, expect, it, vi } from "vitest";
import { palettes } from "../design/tokens";
import type { FileBox, PartitionState } from "../generated/report";
import { selectScenario, setScenario } from "../state/actions";
import { createStore, initialState, type AppState } from "../state/store";
import { fixture } from "../testing/harness";
import { recordingContext } from "../testing/setup";
import { ready } from "../data/dataset";
import { BAND_GAP, hitTest, layoutBands, maxPartitionBytes, squarify, type Rect } from "./layout";
import { FRAME_INTERVAL_MS, Player } from "./Player";
import { SIZE_CLASSES, sizeClass, sizeColor } from "./scale";
import { TimelapseRenderer, type Scene } from "./TimelapseRenderer";

const area = (r: Rect) => r.w * r.h;

describe("squarify", () => {
  const box: Rect = { x: 10, y: 20, w: 600, h: 400 };

  it("gives each value an area in proportion and fills the rectangle", () => {
    const values = [6, 6, 4, 3, 2, 2, 1];
    const rects = squarify(values, box);
    const total = values.reduce((a, b) => a + b, 0);
    rects.forEach((r, i) => {
      expect(area(r)).toBeCloseTo((area(box) * (values[i] ?? 0)) / total, 6);
      expect(r.x).toBeGreaterThanOrEqual(box.x - 1e-9);
      expect(r.y).toBeGreaterThanOrEqual(box.y - 1e-9);
      expect(r.x + r.w).toBeLessThanOrEqual(box.x + box.w + 1e-6);
      expect(r.y + r.h).toBeLessThanOrEqual(box.y + box.h + 1e-6);
    });
  });

  it("reproduces the layout of the published example", () => {
    // Bruls, Huizing and van Wijk: areas 6 6 4 3 2 2 1 in a 6 by 4 rectangle.
    const rects = squarify([6, 6, 4, 3, 2, 2, 1], { x: 0, y: 0, w: 6, h: 4 });
    expect(rects[0]).toEqual({ x: 0, y: 0, w: 3, h: 2 });
    expect(rects[1]).toEqual({ x: 0, y: 2, w: 3, h: 2 });
    expect(rects[2]?.x).toBeCloseTo(3);
    expect(rects[2]?.w).toBeCloseTo(12 / 7);
  });

  it("does not overlap rectangles", () => {
    const rects = squarify([9, 7, 5, 5, 3, 2, 1, 1], box);
    rects.forEach((a, i) => {
      for (const b of rects.slice(i + 1)) {
        const overlapW = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        const overlapH = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        expect(overlapW <= 1e-6 || overlapH <= 1e-6).toBe(true);
      }
    });
  });

  it("returns empty rectangles for values that are not positive and for empty input", () => {
    expect(squarify([], box)).toEqual([]);
    expect(squarify([0, 0], box).every((r) => area(r) === 0)).toBe(true);
    expect(squarify([5], { ...box, w: 0 })[0]).toMatchObject({ w: 0, h: 0 });
    const mixed = squarify([4, 0, 2], box);
    expect(mixed.map(area)[1]).toBe(0);
    expect(mixed.map(area).reduce((a, b) => a + b, 0)).toBeCloseTo(area(box), 6);
  });
});

const MB = 1024 * 1024;
const partitions: PartitionState[] = [
  {
    partition: "p=a",
    files: [
      [1, 10 * MB, 100, 0, 0],
      [2, 30 * MB, 300, 150, 1],
    ],
  },
  { partition: "p=b", files: [[3, 20 * MB, 200, 0, 0]] },
  { partition: "p=c", files: [] },
];

describe("layoutBands", () => {
  const layout = layoutBands(partitions, 400, 200 + 2 * BAND_GAP, 40 * MB);

  it("gives every partition an equal band", () => {
    expect(layout.map((b) => b.band.h)).toEqual([200 / 3, 200 / 3, 200 / 3]);
    expect(layout[1]?.band.y).toBeCloseTo(200 / 3 + BAND_GAP);
  });

  it("fills each band in proportion to its bytes on one scale", () => {
    const filled = (index: number) => (layout[index]?.files ?? []).reduce((sum, f) => sum + area(f), 0);
    expect(filled(0)).toBeCloseTo(400 * (200 / 3), 6);
    expect(filled(1)).toBeCloseTo(filled(0) / 2, 6);
    expect(layout[2]?.files).toEqual([]);
  });

  it("orders files by size, then id", () => {
    expect(layout[0]?.files.map((f) => f.file[0])).toEqual([2, 1]);
  });

  it("handles no partitions and a zero scale", () => {
    expect(layoutBands([], 400, 200, 1)).toEqual([]);
    expect(layoutBands(partitions, 400, 200, 0)[0]?.files.every((f) => area(f) === 0)).toBe(true);
  });

  it("finds the file under a point", () => {
    const big = layout[0]?.files[0];
    expect(hitTest(layout, (big?.x ?? 0) + 1, (big?.y ?? 0) + 1)).toEqual({
      partition: "p=a",
      file: big?.file,
    });
    expect(hitTest(layout, 399, (layout[1]?.band.y ?? 0) + 5)).toBeNull();
    expect(hitTest(layout, 10, 10_000)).toBeNull();
  });

  it("finds the largest partition across a scenario", () => {
    const scenario = fixture("scenarios/append-only.json", "scenario");
    const last = scenario.frames.at(-1)?.partitions ?? [];
    const sizes = last.map((p) => p.files.reduce((sum, f) => sum + f[1], 0));
    expect(maxPartitionBytes(scenario)).toBe(Math.max(...sizes));
  });
});

describe("size scale", () => {
  it("classifies files against the target", () => {
    const target = 128 * MB;
    expect(sizeClass(4 * MB, target)).toBe("tiny");
    expect(sizeClass(16 * MB, target)).toBe("small");
    expect(sizeClass(64 * MB, target)).toBe("near");
    expect(sizeClass(128 * MB, target)).toBe("near");
    expect(sizeClass(192 * MB, target)).toBe("over");
    expect(sizeClass(10, 0)).toBe("tiny");
  });

  it("has a distinct color and label per class", () => {
    const colors = SIZE_CLASSES.map((c) => sizeColor(palettes.light, c.id));
    expect(new Set(colors).size).toBe(4);
    expect(new Set(SIZE_CLASSES.map((c) => c.label)).size).toBe(4);
  });
});

function scene(overrides: Partial<Scene> = {}): Scene {
  return {
    partitions,
    focus: "p=a",
    hoverFileId: null,
    targetBytes: 32 * MB,
    maxBytes: 40 * MB,
    palette: palettes.light,
    ...overrides,
  };
}

describe("TimelapseRenderer", () => {
  function make() {
    const ctx = recordingContext();
    const first = vi.fn();
    const renderer = new TimelapseRenderer(ctx, first);
    renderer.resize(400, 212, 2);
    return { ctx, first, renderer };
  }

  it("draws a band background and one rectangle per file", () => {
    const { ctx, renderer } = make();
    renderer.draw(scene());
    expect(ctx.setTransform).toHaveBeenCalledWith(2, 0, 0, 2, 0, 0);
    expect(ctx.clearRect).toHaveBeenCalledWith(0, 0, 400, 212);
    expect(ctx.fillRect).toHaveBeenCalledTimes(3 + 3);
  });

  it("hatches files with deleted rows and outlines the focused band", () => {
    const { ctx, renderer } = make();
    renderer.draw(scene());
    expect(ctx.clip).toHaveBeenCalledTimes(1);
    const hatchClip = ctx.rect.mock.calls[0] as number[];
    const file2 = 200 / 3;
    expect(hatchClip[3]).toBeCloseTo((file2 - 1) * 0.5, 1);
    expect(ctx.strokeRect).toHaveBeenCalledTimes(1);
  });

  it("skips the hatch on slivers", () => {
    const { ctx, renderer } = make();
    const sliver: FileBox = [9, 1, 10, 5, 1];
    renderer.draw(scene({ partitions: [{ partition: "p=a", files: [sliver] }], maxBytes: 4000 }));
    expect(ctx.clip).not.toHaveBeenCalled();
  });

  it("outlines the hovered file and draws no focus outline without a focus", () => {
    const { ctx, renderer } = make();
    renderer.draw(scene({ focus: null, hoverFileId: 3 }));
    expect(ctx.strokeRect).toHaveBeenCalledTimes(1);
  });

  it("reports the first drawn frame once", () => {
    const { first, renderer } = make();
    renderer.draw(scene({ partitions: [] }));
    expect(first).not.toHaveBeenCalled();
    renderer.draw(scene());
    renderer.draw(scene());
    expect(first).toHaveBeenCalledTimes(1);
  });

  it("does not report a frame drawn at zero size", () => {
    const first = vi.fn();
    const renderer = new TimelapseRenderer(recordingContext(), first);
    renderer.draw(scene());
    expect(first).not.toHaveBeenCalled();
  });

  it("maps points to files and partitions", () => {
    const { renderer } = make();
    renderer.draw(scene());
    expect(renderer.fileAt(5, 5)?.file[0]).toBe(2);
    expect(renderer.fileAt(5, 5000)).toBeNull();
    expect(renderer.partitionAt(100)).toBe("p=b");
    expect(renderer.partitionAt(-5)).toBeNull();
  });
});

describe("Player", () => {
  function setup() {
    const scenario = fixture("scenarios/append-only.json", "scenario");
    const store = createStore<AppState>(initialState);
    store.update(selectScenario("append-only"));
    let callback: (() => void) | null = null;
    const timers = {
      setInterval: vi.fn((fn: () => void) => {
        callback = fn;
        return 7;
      }),
      clearInterval: vi.fn(() => {
        callback = null;
      }),
    };
    const detach = new Player(store, timers).attach();
    return { scenario, store, timers, detach, tickNow: () => callback?.() };
  }

  it("ticks while playing and stops on the last frame", () => {
    const { scenario, store, timers, tickNow } = setup();
    expect(timers.setInterval).toHaveBeenCalledWith(expect.any(Function), FRAME_INTERVAL_MS);
    store.update(setScenario("append-only", ready(scenario)));
    scenario.frames.forEach(() => {
      tickNow();
    });
    expect(store.getSnapshot().hero).toMatchObject({ frame: scenario.frames.length - 1, playing: false });
    expect(timers.clearInterval).toHaveBeenCalledWith(7);
    expect(timers.setInterval).toHaveBeenCalledTimes(1);
  });

  it("clears its timer when detached", () => {
    const { timers, detach } = setup();
    detach();
    expect(timers.clearInterval).toHaveBeenCalledTimes(1);
    detach();
    expect(timers.clearInterval).toHaveBeenCalledTimes(1);
  });
});
