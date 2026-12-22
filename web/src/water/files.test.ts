import { describe, expect, it } from "vitest";
import { layoutFiles, type Box, type FileGroup } from "./files";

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
});
