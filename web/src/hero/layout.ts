// Geometry for the time-lapse: one band per partition, files squarified inside the filled part.
// Pure functions, no canvas. See docs/adr/0060-web-rendering-approach.md.
import type { FileBox, PartitionState, Scenario } from "../generated/report";

export interface Rect {
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
}

export interface FileRect extends Rect {
  readonly file: FileBox;
}

export interface BandLayout {
  readonly partition: string;
  readonly band: Rect;
  readonly files: readonly FileRect[];
}

/** Gap between bands in CSS pixels. The partition label column uses the same gap. */
export const BAND_GAP = 6;

/** Tallest a band is drawn, in CSS pixels, so a table with few partitions is not stretched. */
export const MAX_BAND_HEIGHT = 48;

/** Width in CSS pixels kept free at the left of every band for the "changed in this frame" mark. */
export const BAND_GUTTER = 8;

// Worst aspect ratio in a row of areas (sorted descending) laid along a side of the given length.
function worst(largest: number, smallest: number, sum: number, side: number): number {
  const s2 = side * side;
  const sum2 = sum * sum;
  return Math.max((s2 * largest) / sum2, sum2 / (s2 * smallest));
}

/**
 * Squarified treemap (Bruls, Huizing, van Wijk). Values must be sorted descending; values that are
 * not positive get an empty rectangle. Returns one rectangle per value, in the same order.
 */
export function squarify(values: readonly number[], rect: Rect): Rect[] {
  const positive = values.filter((v) => v > 0);
  const total = positive.reduce((sum, v) => sum + v, 0);
  const empty: Rect = { x: rect.x, y: rect.y, w: 0, h: 0 };
  if (total <= 0 || rect.w <= 0 || rect.h <= 0) return values.map(() => empty);
  const scale = (rect.w * rect.h) / total;
  const areas = positive.map((v) => v * scale);
  const out: Rect[] = [];
  let { x, y, w, h } = rect;
  let i = 0;
  while (i < areas.length) {
    const side = Math.min(w, h);
    const first = areas[i] ?? 0;
    let sum = first;
    let j = i + 1;
    for (; j < areas.length; j += 1) {
      const next = areas[j] ?? 0;
      if (worst(first, next, sum + next, side) > worst(first, areas[j - 1] ?? first, sum, side)) break;
      sum += next;
    }
    const thickness = sum / side;
    let offset = 0;
    for (let k = i; k < j; k += 1) {
      const length = (areas[k] ?? 0) / thickness;
      out.push(
        w >= h
          ? { x, y: y + offset, w: thickness, h: length }
          : { x: x + offset, y, w: length, h: thickness },
      );
      offset += length;
    }
    if (w >= h) {
      x += thickness;
      w -= thickness;
    } else {
      y += thickness;
      h -= thickness;
    }
    i = j;
  }
  let cursor = 0;
  return values.map((v) => (v > 0 ? (out[cursor++] ?? empty) : empty));
}

function partitionBytes(partition: PartitionState): number {
  return partition.files.reduce((sum, f) => sum + f[1], 0);
}

/** Largest partition size in any frame. Fixes the bytes-to-area scale for the whole scenario. */
export function maxPartitionBytes(scenario: Scenario): number {
  let max = 0;
  for (const frame of scenario.frames) {
    for (const partition of frame.partitions) max = Math.max(max, partitionBytes(partition));
  }
  return max;
}

/** A target up to this many times the largest partition still sets the scale. */
const TARGET_FIT = 2;

/**
 * Bytes that the full band width stands for. It is the largest partition, or the target file
 * size when that is larger, so the scale bracket of one target-size file fits the band and a
 * healed partition is read against the target. A target far above all the data would shrink
 * every file to a sliver, so beyond TARGET_FIT times the largest partition the data alone sets
 * the scale.
 */
export function scaleBytes(scenario: Scenario): number {
  const largest = maxPartitionBytes(scenario);
  const target = scenario.target_file_size_bytes;
  return target > largest && target <= largest * TARGET_FIT ? target : largest;
}

/**
 * Lays out one frame. Every band has the same height; a band is filled from the left in proportion
 * to the partition's bytes against maxBytes, so one byte covers the same area in every band and frame.
 */
export function layoutBands(
  partitions: readonly PartitionState[],
  width: number,
  height: number,
  maxBytes: number,
): BandLayout[] {
  const n = partitions.length;
  if (n === 0) return [];
  const bandHeight = Math.min(MAX_BAND_HEIGHT, Math.max(0, (height - BAND_GAP * (n - 1)) / n));
  return partitions.map((partition, i) => {
    const band: Rect = {
      x: BAND_GUTTER,
      y: i * (bandHeight + BAND_GAP),
      w: Math.max(0, width - BAND_GUTTER),
      h: bandHeight,
    };
    const sorted = [...partition.files].sort((a, b) => b[1] - a[1] || a[0] - b[0]);
    const filled = maxBytes > 0 ? (band.w * partitionBytes(partition)) / maxBytes : 0;
    const rects = squarify(
      sorted.map((f) => f[1]),
      { ...band, w: Math.min(band.w, filled) },
    );
    const files = sorted.map((file, k) => ({ ...(rects[k] ?? band), file }));
    return { partition: partition.partition, band, files };
  });
}

/** The file under a point, if any. */
export function hitTest(
  layout: readonly BandLayout[],
  x: number,
  y: number,
): { partition: string; file: FileBox } | null {
  for (const band of layout) {
    if (y < band.band.y || y > band.band.y + band.band.h) continue;
    const hit = band.files.find((f) => x >= f.x && x <= f.x + f.w && y >= f.y && y <= f.y + f.h);
    return hit ? { partition: band.partition, file: hit.file } : null;
  }
  return null;
}

function fingerprint(partition: PartitionState | undefined): string {
  return partition ? partition.files.map((f) => f.join(".")).join("|") : "";
}

/** Names of the partitions whose files differ between a frame and the one before it. */
export function changedPartitions(scenario: Scenario, frameIndex: number): string[] {
  const current = scenario.frames[frameIndex]?.partitions ?? [];
  const previous = new Map((scenario.frames[frameIndex - 1]?.partitions ?? []).map((p) => [p.partition, p]));
  return current
    .filter((p) => fingerprint(p) !== fingerprint(previous.get(p.partition)))
    .map((p) => p.partition);
}
