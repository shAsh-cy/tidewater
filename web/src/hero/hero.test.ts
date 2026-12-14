import { describe, expect, it, vi } from "vitest";
import { palettes, sedimentGrain, sedimentInk } from "../design/tokens";
import type { FileBox, PartitionState } from "../generated/report";
import { selectScenario, setScenario } from "../state/actions";
import { heroChanged } from "../state/selectors";
import { createStore, initialState, type AppState } from "../state/store";
import { fixture } from "../testing/harness";
import { recordingContext } from "../testing/setup";
import { ready } from "../data/dataset";
import {
  BAND_GAP,
  BAND_GUTTER,
  changedPartitions,
  hitTest,
  layoutBands,
  MAX_BAND_HEIGHT,
  maxPartitionBytes,
  scaleBytes,
  scenarioFacts,
  squarify,
  type Rect,
} from "./layout";
import { FRAME_INTERVAL_MS, frameAlignedTimers, Player } from "./Player";
import { SIZE_CLASSES, sizeClass, sizeColor } from "./scale";
import { TimelapseRenderer, type Scene } from "./TimelapseRenderer";

const area = (r: Rect) => r.w * r.h;

describe("squarify", () => {
  const box: Rect = { x: 10, y: 20, w: 600, h: 400 };

  it("gives each value an area in proportion and fills the rectangle", () => {
    const values = [6, 6, 4, 3, 2, 2, 1];
    const rects = squarify(values, box);
    const total = values.reduce((a, b) => a + b, 0);
    expect(rects).toHaveLength(values.length);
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
    expect(rects).toHaveLength(8);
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
  const layout = layoutBands(partitions, 400 + BAND_GUTTER, 120 + 2 * BAND_GAP, 40 * MB);

  it("gives every partition an equal band to the right of the gutter", () => {
    expect(layout.map((b) => b.band.h)).toEqual([40, 40, 40]);
    expect(layout.map((b) => b.band.x)).toEqual([BAND_GUTTER, BAND_GUTTER, BAND_GUTTER]);
    expect(layout.map((b) => b.band.w)).toEqual([400, 400, 400]);
    expect(layout[1]?.band.y).toBeCloseTo(40 + BAND_GAP);
  });

  it("never draws a band taller than the cap, however much room there is", () => {
    const roomy = layoutBands(partitions, 400, 900, 40 * MB);
    expect(roomy.map((b) => b.band.h)).toEqual([MAX_BAND_HEIGHT, MAX_BAND_HEIGHT, MAX_BAND_HEIGHT]);
    expect(roomy[2]?.band.y).toBe(2 * (MAX_BAND_HEIGHT + BAND_GAP));
  });

  it("fills each band in proportion to its bytes on one scale", () => {
    const filled = (index: number) => (layout[index]?.files ?? []).reduce((sum, f) => sum + area(f), 0);
    expect(filled(0)).toBeCloseTo(400 * 40, 6);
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
    // The target sets the scale when it is above the data but within twice of it.
    const largest = Math.max(...sizes);
    const withTarget = (target: number) => scaleBytes({ ...scenario, target_file_size_bytes: target });
    expect(withTarget(largest / 2)).toBe(largest);
    expect(withTarget(largest * 1.5)).toBe(largest * 1.5);
    expect(withTarget(largest * 2)).toBe(largest * 2);
    expect(withTarget(largest * 2 + 1)).toBe(largest);
  });
});

describe("changedPartitions", () => {
  const scenario = fixture("scenarios/fragment-and-heal.json", "scenario");

  it("names every partition of the first frame that holds a file", () => {
    const first = scenario.frames[0]?.partitions ?? [];
    expect(changedPartitions(scenario, 0)).toEqual(
      first.filter((p) => p.files.length > 0).map((p) => p.partition),
    );
  });

  it("names exactly the partitions whose files differ from the frame before", () => {
    expect(scenario.frames).toHaveLength(61);
    scenario.frames.forEach((frame, index) => {
      if (index === 0) return;
      const before = new Map(scenario.frames[index - 1]?.partitions.map((p) => [p.partition, p.files]));
      const expected = frame.partitions
        .filter((p) => JSON.stringify(p.files) !== JSON.stringify(before.get(p.partition) ?? []))
        .map((p) => p.partition);
      expect(changedPartitions(scenario, index)).toEqual(expected);
    });
  });

  it("marks the partition the narrated step names, in most frames of the sample", () => {
    const named = scenario.frames.filter((f) => f.step.partition);
    const agreeing = named.filter((f) =>
      changedPartitions(scenario, scenario.frames.indexOf(f)).includes(f.step.partition ?? ""),
    );
    expect(named.length).toBeGreaterThan(0);
    expect(agreeing.length).toBe(named.length);
  });

  it("returns nothing for a frame that does not exist", () => {
    expect(changedPartitions(scenario, 10_000)).toEqual([]);
  });
});

describe("scenarioFacts", () => {
  const scenario = fixture("scenarios/fragment-and-heal.json", "scenario");

  it("states what the scenario fixes for every frame", () => {
    const facts = scenarioFacts(scenario);
    expect(facts.maxBytes).toBe(scaleBytes(scenario));
    expect(facts.bands).toBe(Math.max(...scenario.frames.map((f) => f.partitions.length)));
    expect(facts.hasMaintenance).toBe(true);
    const counts = scenario.frames.map((f) => f.partitions.reduce((sum, p) => sum + p.files.length, 0));
    expect(facts.spark.peak).toBe(Math.max(...counts));
    const points = facts.spark.points.split(" ");
    expect(points).toHaveLength(scenario.frames.length);
    expect(points[0]?.startsWith("0.00,")).toBe(true);
    expect(points.at(-1)?.startsWith("100.00,")).toBe(true);
    // The frame with the most files touches the top of the drawing, two units under its edge.
    expect(points[counts.indexOf(facts.spark.peak)]?.endsWith(",2.00")).toBe(true);
  });

  it("computes them once per scenario object", () => {
    expect(scenarioFacts(scenario)).toBe(scenarioFacts(scenario));
    const copy = { ...scenario };
    expect(scenarioFacts(copy)).not.toBe(scenarioFacts(scenario));
    expect(scenarioFacts(copy)).toEqual(scenarioFacts(scenario));
  });

  it("gives a scenario without frames one band, no maintenance and a flat line", () => {
    expect(scenarioFacts({ ...scenario, frames: [] })).toEqual({
      maxBytes: 0,
      bands: 1,
      hasMaintenance: false,
      spark: { points: "", peak: 1 },
    });
  });
});

describe("heroChanged", () => {
  const scenario = fixture("scenarios/fragment-and-heal.json", "scenario");

  function stateAt(frame: number): AppState {
    const store = createStore<AppState>(initialState);
    store.update(setScenario("fragment-and-heal", ready(scenario, "scenarios/fragment-and-heal.json")));
    const state = store.getSnapshot();
    return { ...state, hero: { ...state.hero, frame } };
  }

  it("names the partitions the frame on screen changed, as the layout module computes them", () => {
    expect(scenario.frames.length).toBeGreaterThan(5);
    for (const frame of [0, 1, 5, scenario.frames.length - 1]) {
      expect(heroChanged(stateAt(frame))).toEqual(changedPartitions(scenario, frame));
    }
  });

  it("returns the same list for the same scenario and frame, so a reader is not told it changed", () => {
    const first = heroChanged(stateAt(3));
    expect(heroChanged(stateAt(3))).toBe(first);
    expect(heroChanged(stateAt(4))).not.toBe(first);
  });

  it("is empty, and the same empty list, without a scenario", () => {
    expect(heroChanged(initialState)).toEqual([]);
    expect(heroChanged(initialState)).toBe(heroChanged(initialState));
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

  it("has a muted color per class for partitions that are not highlighted", () => {
    for (const theme of [palettes.light, palettes.dark]) {
      const muted = SIZE_CLASSES.map((c) => sizeColor(theme, c.id, true));
      expect(muted).toEqual([
        theme.sizeTinyMuted,
        theme.sizeSmallMuted,
        theme.sizeNearMuted,
        theme.sizeOverMuted,
      ]);
      expect(new Set([...muted, ...SIZE_CLASSES.map((c) => sizeColor(theme, c.id))]).size).toBe(8);
    }
  });
});

function scene(overrides: Partial<Scene> = {}): Scene {
  return {
    partitions,
    focus: "p=a",
    changed: [],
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
    renderer.resize(400 + BAND_GUTTER, 132, 2);
    return { ctx, first, renderer };
  }

  it("lays a frame out again after a resize, and not for a draw that only changes the hover", () => {
    const { renderer } = make();
    renderer.draw(scene());
    const before = renderer.bandCenter("p=a");
    renderer.draw(scene({ hoverFileId: 1 }));
    expect(renderer.bandCenter("p=a")).toEqual(before);
    renderer.resize(800 + BAND_GUTTER, 132, 2);
    renderer.draw(scene());
    expect(renderer.bandCenter("p=a")?.x).toBeCloseTo(BAND_GUTTER + 400);
    expect(renderer.bandCenter("p=a")?.x).not.toBe(before?.x);
    // Other partitions, or another scale, are another layout.
    renderer.draw(scene({ partitions: partitions.slice(0, 1) }));
    expect(renderer.bandCenter("p=b")).toBeNull();
    renderer.draw(scene({ maxBytes: 80 * MB }));
    expect(renderer.bandCenter("p=b")).not.toBeNull();
  });

  it("draws a band background and one rectangle per file", () => {
    const { ctx, renderer } = make();
    renderer.draw(scene());
    expect(ctx.setTransform).toHaveBeenCalledWith(2, 0, 0, 2, 0, 0);
    expect(ctx.clearRect).toHaveBeenCalledWith(0, 0, 400 + BAND_GUTTER, 132);
    expect(ctx.fillRect).toHaveBeenCalledTimes(3 + 3);
  });

  it("marks each partition the frame changed with a bar in the gutter", () => {
    const { ctx, renderer } = make();
    renderer.draw(scene({ changed: ["p=b", "p=c"] }));
    expect(ctx.fillRect).toHaveBeenCalledTimes(3 + 3 + 2);
    const bars = ctx.fillRect.mock.calls.filter((call) => call[0] === 0);
    expect(bars).toEqual([
      [0, 40 + BAND_GAP, BAND_GUTTER - 3, 40],
      [0, 2 * (40 + BAND_GAP), BAND_GUTTER - 3, 40],
    ]);
  });

  it("draws the delete burden as sediment and outlines the focused band", () => {
    const { ctx, renderer } = make();
    const styles: string[] = [];
    ctx.stroke.mockImplementation(() => {
      styles.push(ctx.strokeStyle);
    });
    renderer.draw(scene());
    // Two strokes of grains, one shifted against the other, then the line at the top of the share.
    expect(ctx.stroke).toHaveBeenCalledTimes(3);
    expect(ctx.setLineDash.mock.calls).toEqual([[[2, 2]], [[]]]);
    const file2 = 40;
    const line = ctx.moveTo.mock.calls.at(-1) as number[];
    // File 2 has half of its rows deleted, so the line sits at half of its height.
    expect(line[1]).toBeCloseTo(0.5 + (file2 - 1) * 0.5 + 0.5, 1);
    const rows = ctx.moveTo.mock.calls.slice(0, -1).map((call) => call[1] as number);
    expect(rows.length).toBeGreaterThan(3);
    for (const y of rows) {
      expect(y).toBeGreaterThan(line[1] ?? 0);
      expect(y).toBeLessThan(file2);
    }
    const fill = sizeColor(palettes.light, sizeClass(30 * MB, 32 * MB));
    expect(styles).toEqual([
      sedimentGrain(palettes.light, fill),
      sedimentGrain(palettes.light, fill),
      sedimentInk(palettes.light, fill),
    ]);
    expect(ctx.strokeRect).toHaveBeenCalledTimes(1);
  });

  it("draws the sediment of a muted band in the quieter grain", () => {
    const { ctx, renderer } = make();
    const styles: string[] = [];
    ctx.stroke.mockImplementation(() => {
      styles.push(ctx.strokeStyle);
    });
    renderer.draw(scene({ focus: "p=b" }));
    const fill = palettes.light.sizeNearMuted;
    expect(styles[0]).toBe(sedimentGrain(palettes.light, fill, true));
    expect(styles[0]).not.toBe(sedimentGrain(palettes.light, fill, false));
    renderer.draw(scene({ focus: "p=b" }));
    expect(styles[3]).toBe(styles[0]);
  });

  it("skips the texture on slivers", () => {
    const { ctx, renderer } = make();
    const sliver: FileBox = [9, 1, 10, 5, 1];
    renderer.draw(scene({ partitions: [{ partition: "p=a", files: [sliver] }], maxBytes: 4000 }));
    expect(ctx.stroke).not.toHaveBeenCalled();
  });

  it("gives the center of a band and the reach of a ripple that covers it", () => {
    const { renderer } = make();
    renderer.draw(scene());
    expect(renderer.bandCenter("p=b")).toEqual({
      x: BAND_GUTTER + 200,
      y: 40 + BAND_GAP + 20,
      size: Math.hypot(400, 40),
    });
    expect(renderer.bandCenter("p=z")).toBeNull();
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
    expect(renderer.fileAt(BAND_GUTTER + 5, 5)?.file[0]).toBe(2);
    expect(renderer.fileAt(2, 5)).toBeNull();
    expect(renderer.fileAt(BAND_GUTTER + 5, 5000)).toBeNull();
    expect(renderer.partitionAt(60)).toBe("p=b");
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

describe("frameAlignedTimers", () => {
  function setup() {
    let interval: (() => void) | null = null;
    const frames: (() => void)[] = [];
    const win = {
      setInterval: vi.fn((fn: () => void) => {
        interval = fn;
        return 3;
      }),
      clearInterval: vi.fn(),
      requestAnimationFrame: vi.fn((fn: () => void) => frames.push(fn)),
    };
    const timers = frameAlignedTimers(win);
    return { win, timers, fire: () => interval?.(), frame: () => frames.shift()?.() };
  }

  it("runs the callback at the next animation frame after the interval fires", () => {
    const { win, timers, fire, frame } = setup();
    const callback = vi.fn();
    expect(timers.setInterval(callback, 600)).toBe(3);
    expect(win.setInterval).toHaveBeenCalledWith(expect.any(Function), 600);
    fire();
    expect(callback).not.toHaveBeenCalled();
    frame();
    expect(callback).toHaveBeenCalledTimes(1);
    fire();
    frame();
    expect(callback).toHaveBeenCalledTimes(2);
  });

  it("lets one callback wait at most, so a tab that was hidden runs no burst of steps", () => {
    const { win, timers, fire, frame } = setup();
    const callback = vi.fn();
    timers.setInterval(callback, 600);
    fire();
    fire();
    fire();
    expect(win.requestAnimationFrame).toHaveBeenCalledTimes(1);
    frame();
    frame();
    expect(callback).toHaveBeenCalledTimes(1);
  });

  it("clears the interval of the window", () => {
    const { win, timers } = setup();
    timers.clearInterval(3);
    expect(win.clearInterval).toHaveBeenCalledWith(3);
  });
});
