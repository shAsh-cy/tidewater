import { describe, expect, it } from "vitest";
import { layoutFiles, type Box, type FileGroup } from "./files";
import { createStage, EYE, screenAt } from "./stage";

const volume = ({ size: [w, h, d] }: Box) => w * h * d;
const total = (boxes: readonly Box[]) => boxes.reduce((sum, box) => sum + volume(box), 0);

const uneven: FileGroup[] = [
  { small: [100, 250, 4000, 1], merged: [4351] },
  { small: [900, 900], merged: [600, 1200] },
];

describe("the boxes of the files", () => {
  it("has one box for each file it is given", () => {
    const { boxes, berths } = layoutFiles(uneven, 1.78);
    expect(boxes.filter((box) => !box.merged)).toHaveLength(6);
    expect(boxes.filter((box) => box.merged)).toHaveLength(3);
    expect(berths).toHaveLength(2);
    expect(layoutFiles([], 1.78)).toEqual({ boxes: [], berths: [] });
  });

  it.each([1.78, 0.46])("gives every box a volume in proportion to its bytes at aspect %s", (aspect) => {
    const bytes = uneven.flatMap(({ small, merged }) => [...small, ...merged]);
    const { boxes } = layoutFiles(uneven, aspect);
    const perByte = boxes.map((box, i) => volume(box) / (bytes[i] ?? 0));
    for (const share of perByte) expect(share / (perByte[0] ?? 0)).toBeCloseTo(1, 9);
  });

  it("lets a merged file hold what its small files hold", () => {
    const { boxes } = layoutFiles([{ small: [5, 6, 7], merged: [18] }], 1.78);
    expect(total(boxes.filter((box) => box.merged))).toBeCloseTo(
      total(boxes.filter((box) => !box.merged)),
      9,
    );
  });

  it("keeps the picture the same size however large the table is", () => {
    const sized = (scale: number) =>
      total(layoutFiles([{ small: [scale, scale], merged: [2 * scale] }], 1.78).boxes);
    expect(sized(1e12)).toBeCloseTo(sized(10), 9);
  });

  it("puts partitions side by side on a wide screen and behind each other on a tall one", () => {
    const wide = layoutFiles(uneven, 1.78).berths;
    const tall = layoutFiles(uneven, 0.46).berths;
    expect((wide[1]?.x ?? 0) - (wide[0]?.x ?? 0)).toBeGreaterThan(5);
    expect((tall[1]?.z ?? 0) - (tall[0]?.z ?? 0)).toBeGreaterThan(3);
  });

  it("gives the same boxes for the same files", () => {
    expect(layoutFiles(uneven, 1.5)).toEqual(layoutFiles(uneven, 1.5));
  });

  it.each([
    ["no files", [{ small: [], merged: [] }], 0],
    ["one file", [{ small: [7], merged: [7] }], 2],
    ["empty files", [{ small: [0, 0], merged: [0] }], 3],
    ["one byte next to an exabyte", [{ small: [1, 1e18], merged: [1e18] }], 3],
    ["500 files", [{ small: Array.from({ length: 500 }, (_, i) => i), merged: [124_750] }], 501],
  ])("are finite and no larger than the room of fifteen files: %s", (_, groups, count) => {
    const { boxes } = layoutFiles(groups, 1.78);
    expect(boxes).toHaveLength(count);
    expect(boxes.flatMap(({ x, z, seed, size }) => [x, z, seed, ...size]).every(Number.isFinite)).toBe(true);
    expect(total(boxes.filter((box) => !box.merged))).toBeLessThanOrEqual(15 * 0.64 ** 3 + 1e-9);
  });

  it("makes an empty file a box without volume", () => {
    const { boxes } = layoutFiles([{ small: [0, 10], merged: [10] }], 1.78);
    expect(boxes.map(volume)).toEqual([0, expect.closeTo(3.93216), expect.closeTo(3.93216)]);
  });

  it("scales all partitions by the fullest one", () => {
    const { boxes } = layoutFiles(
      [
        { small: [10], merged: [10] },
        { small: [40], merged: [40] },
      ],
      1.78,
    );
    const [first, , second] = boxes.map(volume);
    expect((second ?? 0) / (first ?? 1)).toBeCloseTo(4, 9);
  });

  // Six partitions have room for their particles in a burst, so six must have room on the sea.
  it.each([
    ["five partitions, wide", 5, 1, 1.78],
    ["six partitions, wide", 6, 1, 1.78],
    ["six partitions, tall", 6, 1, 0.46],
    ["ten merged files in one partition", 1, 10, 1.78],
  ])("does not put merged files inside each other: %s", (_, partitions, files, aspect) => {
    const group: FileGroup = { small: [10 * files], merged: Array<number>(files).fill(10) };
    const { boxes } = layoutFiles(Array<FileGroup>(partitions).fill(group), aspect);
    const merged = boxes.filter((box) => box.merged);
    const inside = merged.filter((a, i) =>
      merged
        .slice(i + 1)
        .some(
          (b) =>
            Math.abs(a.x - b.x) < (a.size[0] + b.size[0]) / 2 &&
            Math.abs(a.z - b.z) < (a.size[2] + b.size[2]) / 2,
        ),
    );
    expect(inside).toHaveLength(0);
  });

  it("keeps the small files of a large partition on the screen", () => {
    const small = Array<number>(300).fill(10);
    const stage = createStage(1366, 768, null);
    const { boxes } = layoutFiles(
      [
        { small, merged: [3000] },
        { small, merged: [3000] },
      ],
      stage.aspect,
    );
    const camera = { x: 0, y: EYE, horizon: stage.horizon };
    const across = boxes.map((box) => screenAt(stage, camera, [box.x, box.z])[0] / stage.aspect);
    expect(Math.min(...across)).toBeGreaterThan(0);
    expect(Math.max(...across)).toBeLessThan(1);
  });
});
