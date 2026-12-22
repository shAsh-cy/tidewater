import { describe, expect, it, vi } from "vitest";
import { layoutFiles } from "./files";
import { EYE } from "./stage";
import { MAX_RINGS, Timeline, type Drop } from "./timeline";

const files = [
  { small: [1, 2, 3], merged: [6] },
  { small: [4, 5], merged: [9] },
];

function withFiles(): Timeline {
  const timeline = new Timeline();
  timeline.layout = layoutFiles(files, 1.78);
  return timeline;
}

/** Runs to a time in frames of the given length and records the drop of every step. */
function run(timeline: Timeline, until: number, frame: number): (Drop | undefined)[] {
  const drops: (Drop | undefined)[] = [];
  const start = timeline.now;
  const frames = Math.round((until - start) / frame);
  for (let i = 1; i <= frames; i += 1) {
    timeline.advance(start + i * frame, (sea) => {
      drops.push(sea);
    });
  }
  return drops;
}

describe("time", () => {
  it("runs sixty ripple steps a second at every frame rate", () => {
    for (const frame of [1 / 144, 1 / 60, 1 / 20]) expect(run(withFiles(), 2, frame)).toHaveLength(120);
  });

  it("gives the same drops, sea and camera at every frame rate", () => {
    const at = (frame: number) => {
      const timeline = withFiles();
      timeline.burst();
      timeline.look(0.5, -0.5);
      const drops = run(timeline, 1, frame);
      timeline.split();
      drops.push(...run(timeline, 3, frame));
      return { drops, chop: timeline.chop, eye: timeline.eye, now: timeline.now };
    };
    expect(at(1 / 120)).toEqual(at(1 / 20));
  });

  it("draws the same moment again without another step", () => {
    const timeline = withFiles();
    run(timeline, 1, 1 / 60);
    const step = vi.fn();
    timeline.advance(timeline.now, step);
    expect(step).not.toHaveBeenCalled();
  });
});

describe("a burst and a split", () => {
  it("sends one ring from each partition and calms the sea", () => {
    const timeline = withFiles();
    timeline.burst();
    expect(timeline.rings.map((ring) => ring.at[0])).toEqual(
      timeline.layout.berths.map(({ x }) => x).reverse(),
    );
    expect(timeline.chop).toBe(1);
    const drops = run(timeline, 3, 1 / 60).filter(Boolean);
    expect(drops).toHaveLength(2);
    expect(timeline.chop).toBeLessThan(0.05);
    run(timeline, 5, 1 / 60);
    expect(timeline.rings).toHaveLength(0);
  });

  it("sends its shock through the headline only when asked to", () => {
    const shocks = (shock?: boolean) => {
      const timeline = withFiles();
      run(timeline, 1, 1 / 60);
      timeline.burst(shock);
      expect(timeline.rings.map((ring) => ring.since)).toEqual([1, 1]);
      return timeline.rings.map((ring) => ring.shock);
    };
    expect(shocks()).toEqual([1, 1]);
    // Longer ago than a shock can be seen, which is three seconds.
    for (const time of shocks(false)) expect(time).toBeLessThan(-3);
  });

  it("lands every small file with its own drop and wakes the sea", () => {
    const timeline = withFiles();
    timeline.burst();
    run(timeline, 4, 1 / 60);
    timeline.split();
    expect(run(timeline, 8, 1 / 60).filter(Boolean)).toHaveLength(5);
    expect(timeline.chop).toBeGreaterThan(0.95);
  });

  it("ignores a second burst and a split of files that are not merged", () => {
    const timeline = withFiles();
    timeline.split();
    expect(timeline.splitAt).toBeLessThan(0);
    timeline.burst();
    run(timeline, 1, 1 / 60);
    timeline.burst();
    expect(timeline.compactAt).toBe(0);
  });

  it("keeps no more rings than the shaders have room for", () => {
    const timeline = new Timeline();
    timeline.layout = layoutFiles(
      Array.from({ length: 9 }, () => ({ small: [1], merged: [1] })),
      1.78,
    );
    timeline.burst();
    expect(timeline.rings).toHaveLength(MAX_RINGS);
  });

  it("settles at once in the state it was heading for", () => {
    const timeline = withFiles();
    timeline.burst();
    timeline.press([0.5, 0.5], [0, 9]);
    timeline.settle();
    expect(timeline).toMatchObject({ compacted: true, chop: 0, rings: [] });
    expect(run(timeline, 2, 1 / 60).filter(Boolean)).toHaveLength(0);
  });
});

describe("presses in quick succession", () => {
  it("end in the state of the last press, with the rings and drops of a few presses at most", () => {
    const timeline = withFiles();
    for (let i = 0; i < 500; i += 1) {
      timeline.burst();
      timeline.split();
    }
    timeline.burst();
    expect(timeline.compacted).toBe(true);
    expect(timeline.rings.length).toBeLessThanOrEqual(MAX_RINGS);
    const drops = run(timeline, 6, 1 / 60).filter((drop) => drop !== undefined);
    expect(drops.length).toBeLessThanOrEqual(6 * 60);
    expect(drops.flat().every(Number.isFinite)).toBe(true);
    expect(timeline.rings).toHaveLength(0);
    expect(timeline.chop).toBeLessThan(0.01);
    expect(run(timeline, 8, 1 / 60).filter(Boolean)).toHaveLength(0);
  });

  it("turn the sea around from where it is, without a jump", () => {
    const timeline = withFiles();
    timeline.burst();
    run(timeline, 0.3, 1 / 60);
    const before = timeline.chop;
    timeline.split();
    expect(timeline.chop).toBeCloseTo(before, 12);
    run(timeline, 0.4, 1 / 60);
    expect(timeline.chop).toBeGreaterThan(before);
    expect(timeline.chop).toBeLessThan(1);
  });
});

describe("files that change during an animation", () => {
  it("keep the burst going and land the new files in the next split", () => {
    const timeline = withFiles();
    timeline.burst();
    run(timeline, 0.2, 1 / 60);
    timeline.layout = layoutFiles([{ small: [1, 2, 3, 4, 5, 6, 7], merged: [28] }], 1.78);
    expect(timeline.compacted).toBe(true);
    expect(run(timeline, 3, 1 / 60).filter(Boolean)).toHaveLength(2);
    timeline.split();
    expect(run(timeline, 6, 1 / 60).filter(Boolean)).toHaveLength(7);
  });

  it("may be none at all", () => {
    const timeline = new Timeline();
    timeline.burst();
    timeline.split();
    expect(timeline.rings).toHaveLength(0);
    expect(run(timeline, 3, 1 / 60).filter(Boolean)).toHaveLength(0);
  });
});

describe("a jump of an hour", () => {
  it("ends in the same place as an hour of frames", () => {
    const at = (frame: number) => {
      const timeline = withFiles();
      timeline.burst();
      timeline.look(1, -1);
      // The number of the step and its drop.
      const drops = [...run(timeline, 3600, frame).entries()].filter(([, drop]) => drop);
      return { drops, chop: timeline.chop, eye: timeline.eye, rings: timeline.rings };
    };
    expect(at(3600)).toEqual(at(1));
    expect(at(3600).drops).toHaveLength(2);
  });
});

describe("the pointer", () => {
  it("turns the camera a little and pushes both fields", () => {
    const timeline = new Timeline();
    timeline.look(1, 1);
    timeline.wake([0.5, 0.5], [0, 9], 1000);
    const seen: unknown[] = [];
    timeline.advance(1 / 60, (sea, glass) => seen.push([sea, glass]));
    expect(seen).toEqual([
      [
        [0.5, expect.closeTo(6.5 / 21), 0.42, -0.2],
        [0.5, 0.5, 0.035, -0.3],
      ],
    ]);
    timeline.advance(5, () => undefined);
    expect(timeline.eye).toEqual([expect.closeTo(0.55, 3), expect.closeTo(EYE - 0.16, 3)]);
  });

  it("splashes on the sea and only shakes the headline above it", () => {
    const timeline = new Timeline();
    timeline.press([0.5, 0.9], null);
    expect(timeline.splash.since).toBeLessThan(0);
    timeline.press([0.5, 0.1], [1, 8]);
    expect(timeline.splash).toEqual({ at: [1, 8], since: 0 });
  });

  it("drops what a flood of input adds beyond the queue", () => {
    const timeline = new Timeline();
    for (let i = 0; i < 500; i += 1) timeline.wake([0, 0], [0, 9], 20);
    expect(run(timeline, 5, 1 / 60).filter(Boolean)).toHaveLength(40);
  });
});
