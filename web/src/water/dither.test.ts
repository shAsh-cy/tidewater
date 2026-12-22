import { describe, expect, it } from "vitest";
import { BAYER, bayer, BAYER_GLSL, EDGE, edgeCell } from "./dither";

describe("the Bayer matrix", () => {
  it("holds each of the 64 thresholds once", () => {
    expect([...BAYER].sort((a, b) => a - b)).toEqual(Array.from({ length: 64 }, (_, i) => i / 64));
  });

  it("starts with the known first row and repeats every eight cells", () => {
    expect(BAYER.slice(0, 8).map((v) => v * 64)).toEqual([0, 32, 8, 40, 2, 34, 10, 42]);
    expect(bayer(9, 18)).toBe(bayer(1, 2));
  });

  it("hands the shaders the same numbers", () => {
    const [, list = ""] = /float\[64\]\((.*)\);/.exec(BAYER_GLSL) ?? [];
    expect(list.split(",").map(Number)).toEqual(BAYER);
  });
});

describe("the edge between two sections", () => {
  const cells = (row: number) => Array.from({ length: EDGE.columns }, (_, column) => edgeCell(column, row));

  it("is open at the top, mostly filled at the bottom and gets no emptier on the way down", () => {
    const filled = Array.from({ length: EDGE.rows }, (_, row) => cells(row).filter(Boolean).length);
    expect(filled[0]).toBe(0);
    expect(filled.at(-1)).toBeGreaterThan(EDGE.columns * 0.8);
    expect(filled.slice(8).reduce((a, b) => a + b)).toBeGreaterThan(
      filled.slice(0, 8).reduce((a, b) => a + b) * 5,
    );
  });

  it("meets itself where the tile repeats", () => {
    expect(edgeCell(EDGE.columns, 10)).toBe(edgeCell(0, 10));
  });
});
