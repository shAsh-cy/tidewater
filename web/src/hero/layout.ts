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
 * The row that starts at `start`: areas are added while one more does not worsen the worst
 * aspect ratio of the row. Returns the index after the last area of the row and the row's sum.
 */
function rowFrom(areas: readonly number[], start: number, side: number): { end: number; sum: number } {
  const first = areas[start] ?? 0;
  let sum = first;
  let end = start + 1;
  for (; end < areas.length; end += 1) {
    const next = areas[end] ?? 0;
    if (worst(first, next, sum + next, side) > worst(first, areas[end - 1] ?? first, sum, side)) break;
    sum += next;
  }
  return { end, sum };
}

/**
 * Lays one row of areas across the short side of the free rectangle, appends its rectangles to
 * `out`, and returns what is left of the free rectangle.
 */
function layRow(row: readonly number[], sum: number, free: Rect, out: Rect[]): Rect {
  const wide = free.w >= free.h;
  const thickness = sum / Math.min(free.w, free.h);
  let offset = 0;
  for (const area of row) {
    const length = area / thickness;
    out.push(
      wide
        ? { x: free.x, y: free.y + offset, w: thickness, h: length }
        : { x: free.x + offset, y: free.y, w: length, h: thickness },
    );
    offset += length;
  }
  return wide
    ? { x: free.x + thickness, y: free.y, w: free.w - thickness, h: free.h }
    : { x: free.x, y: free.y + thickness, w: free.w, h: free.h - thickness };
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
  let free = rect;
  for (let start = 0; start < areas.length;) {
    const { end, sum } = rowFrom(areas, start, Math.min(free.w, free.h));
    free = layRow(areas.slice(start, end), sum, free, out);
    start = end;
  }
  let cursor = 0;
  return values.map((v) => (v > 0 ? (out[cursor++] ?? empty) : empty));
}

function partitionBytes(partition: PartitionState): number {
  return partition.files.reduce((sum, f) => sum + f[1], 0);
}

/**
 * The data files a frame draws: how many, and their bytes. The page states these two from the
 * picture, so the text beside the bands cannot disagree with them. (`totals.bytes` of a frame is
 * not used: in published scenarios it is larger than the data files drawn once delete files exist.)
 */
export function drawnFiles(partitions: readonly PartitionState[]): { files: number; bytes: number } {
  let files = 0;
  let bytes = 0;
  for (const partition of partitions) {
    files += partition.files.length;
    bytes += partitionBytes(partition);
  }
  return { files, bytes };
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

/** The sparkline is drawn in a box 100 units wide and 32 tall, with the baseline at 30. */
const SPARK_BASE = 30;
const SPARK_HEIGHT = 28;

/** What a scenario fixes for every frame of its time-lapse. Computed once per scenario object. */
export interface ScenarioFacts {
  /** Bytes that the full band width stands for. */
  readonly maxBytes: number;
  /** The most partitions any frame holds, and at least one. */
  readonly bands: number;
  /** A maintenance run happens in some frame. */
  readonly hasMaintenance: boolean;
  /** Data files per frame as the points of a polyline, and the largest count (at least one). */
  readonly spark: { readonly points: string; readonly peak: number };
}

function sparkOf(scenario: Scenario): ScenarioFacts["spark"] {
  const counts = scenario.frames.map((f) => drawnFiles(f.partitions).files);
  const peak = Math.max(1, ...counts);
  const last = Math.max(1, counts.length - 1);
  const points = counts
    .map((c, i) => `${((i / last) * 100).toFixed(2)},${(SPARK_BASE - (c / peak) * SPARK_HEIGHT).toFixed(2)}`)
    .join(" ");
  return { points, peak };
}

const FACTS = new WeakMap<Scenario, ScenarioFacts>();

/** The facts of a scenario, from a cache that lives as long as the scenario object does. */
export function scenarioFacts(scenario: Scenario): ScenarioFacts {
  let facts = FACTS.get(scenario);
  if (!facts) {
    facts = {
      maxBytes: scaleBytes(scenario),
      bands: Math.max(1, ...scenario.frames.map((f) => f.partitions.length)),
      hasMaintenance: scenario.frames.some((f) => f.step.lane === "maintainer"),
      spark: sparkOf(scenario),
    };
    FACTS.set(scenario, facts);
  }
  return facts;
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
