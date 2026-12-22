import { describe, expect, it } from "vitest";
import { QualityControl } from "./quality";

/** Feeds frame times and counts the changes. */
function feed(quality: QualityControl, ms: number, frames: number): number {
  let changes = 0;
  for (let i = 0; i < frames; i += 1) if (quality.sample(ms)) changes += 1;
  return changes;
}

describe("quality control", () => {
  it("starts at 2 px and stays there on a fast machine", () => {
    const quality = new QualityControl();
    expect(feed(quality, 16.7, 1000)).toBe(0);
    expect(quality.cell).toBe(2);
    expect(quality.still).toBe(false);
  });

  it("decides on the 45th frame, not before", () => {
    const quality = new QualityControl();
    expect(feed(quality, 30, 44)).toBe(0);
    expect(quality.sample(30)).toBe(true);
    expect(quality.cell).toBe(3);
  });

  it("goes to 3, then 4, and runs on at 4 while frames take 40 ms or less", () => {
    const quality = new QualityControl();
    expect(feed(quality, 40, 45 * 10)).toBe(2);
    expect(quality.cell).toBe(4);
    expect(quality.still).toBe(false);
  });

  it("ends in a still frame when 4 px cells take more than 40 ms", () => {
    const quality = new QualityControl();
    feed(quality, 41, 90);
    expect(quality).toMatchObject({ cell: 4, still: false });
    feed(quality, 41, 45);
    expect(quality).toMatchObject({ cell: 4, still: true });
  });

  it("goes by the median, so a few long frames change nothing", () => {
    const quality = new QualityControl();
    feed(quality, 500, 22);
    expect(feed(quality, 16.7, 23)).toBe(0);
    expect(quality.cell).toBe(2);
  });

  it("keeps cells at exactly 21 ms and not above", () => {
    expect(feed(new QualityControl(), 21, 45)).toBe(0);
    expect(feed(new QualityControl(), 21.5, 45)).toBe(1);
  });
});
