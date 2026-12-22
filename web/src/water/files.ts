// Lays the files of a table out as boxes on the sea. The volume of a box is proportional to its
// bytes, so the small files of a partition hold what their merged file holds.
import { LENS, type Point } from "./stage";

/** The files of one partition in bytes, before and after a compaction. */
export interface FileGroup {
  readonly small: readonly number[];
  readonly merged: readonly number[];
}

export interface Box {
  readonly x: number;
  readonly z: number;
  readonly merged: boolean;
  /** 0 to 1. Decides turn, wobble and the moment the box moves. */
  readonly seed: number;
  /** Width, height and depth. */
  readonly size: readonly [number, number, number];
}

/** The water one partition floats on. */
export interface Berth {
  readonly x: number;
  readonly z: number;
  readonly width: number;
  readonly depth: number;
}

export interface FileLayout {
  readonly boxes: readonly Box[];
  readonly berths: readonly Berth[];
}

type Size = readonly [number, number, number];

const MERGED_SHAPE: Size = [2.5, 1, 1.3];

/** A repeatable number from 0 to 1. */
function random(n: number): number {
  return Math.abs(Math.sin(n * 12.9898) * 43758.5453) % 1;
}

function mix(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

/** A box of the given proportions and volume. */
function sized(shape: Size, wanted: number): Size {
  const [w, h, d] = shape;
  const scale = Math.cbrt(wanted / volume(shape));
  return [w * scale, h * scale, d * scale];
}

/** Offset of item i of n that stand evenly from -reach to reach. */
function even(i: number, n: number, reach: number): number {
  return n > 1 ? ((2 * i) / (n - 1) - 1) * reach : 0;
}

function berth(index: number, count: number, aspect: number): Berth {
  const at = count > 1 ? index / (count - 1) : 0.5;
  const share = 2 / Math.max(2, count);
  const half = (z: number) => (z * aspect) / LENS;
  // Partitions stand next to each other, and none is wider than its way to the next.
  const room = (most: number, reach: number) => Math.min(most * share, reach / Math.max(1, count - 1));
  if (aspect < 1)
    return { x: mix(-0.2, 0.25, at), z: mix(8.6, 12.6, at), width: half(8.6) * 1.5, depth: room(2.4, 4) };
  const z = mix(9.8, 10.6, at);
  return { x: half(z) * mix(-0.47, 0.5, at), z, width: room(half(10) * 0.66, half(9.8) * 0.97), depth: 3.8 };
}

/** The shape of a loose grid for n things: columns and rows. */
function grid(n: number, columnsPerRow: number): Point {
  const columns = Math.min(n, Math.ceil(Math.sqrt(n * columnsPerRow)));
  return [columns, Math.ceil(n / columns)];
}

/** The place of small file i of n: about five columns to three rows. */
function smallPlace(home: Berth, i: number, n: number, key: number): Point {
  const [columns, rows] = grid(n, 5 / 3);
  const row = Math.floor(i / columns);
  const across = even(i % columns, columns, 0.4) + (random(key + 70) - 0.5) * 0.09 + even(row, rows, 0.035);
  const along = even(row, rows, 1 / 3) + (random(key + 40) - 0.5) * 0.12;
  return [home.x + across * home.width, home.z + along * home.depth];
}

function sum(values: readonly number[]): number {
  return values.reduce((a, b) => a + b, 0);
}

function volume([w, h, d]: Size): number {
  return w * h * d;
}

export function layoutFiles(groups: readonly FileGroup[], aspect: number): FileLayout {
  const places = groups.map(({ small, merged }, g) => {
    const home = berth(g, groups.length, aspect);
    const [w, , d] = MERGED_SHAPE;
    const [columns, rows] = grid(merged.length, ((home.width / home.depth) * d) / w);
    const width = home.width / columns;
    const depth = home.depth / rows;
    // The height that leaves a gap to the next merged file, also when they are turned.
    return { small, merged, home, columns, width, depth, height: 0.9 * Math.min(width / w, depth / d) };
  });
  // The fullest partition takes the room of fifteen boxes of this side, or less if its merged files
  // would touch.
  const most = 15 * (aspect < 1 ? 0.42 : 0.64) ** 3;
  const perByte = Math.min(
    ...places.flatMap(({ small, merged, height }) => [
      most / Math.max(1, sum(small), sum(merged)),
      ...merged.map((bytes) => (volume(MERGED_SHAPE) * height ** 3) / bytes),
    ]),
  );
  let key = 0;
  const boxes = places.flatMap(({ small, merged, home, columns, width, depth }, g) => {
    const loose = small.map((bytes, i): Box => {
      key += 1;
      const [x, z] = smallPlace(home, i, small.length, key);
      const shape: Size = [mixShape(key * 3), mixShape(key * 3 + 1), mixShape(key * 3 + 2)];
      return { x, z, merged: false, seed: random(key + 9), size: sized(shape, bytes * perByte) };
    });
    const seed = mix(0.2, 0.82, g / Math.max(1, groups.length - 1));
    const solid = merged.map((bytes, i): Box => {
      const x = home.x + ((i % columns) + 0.5) * width - home.width / 2;
      const z = home.z + (Math.floor(i / columns) + 0.5) * depth - home.depth / 2;
      return { x, z, merged: true, seed, size: sized(MERGED_SHAPE, bytes * perByte) };
    });
    return [...loose, ...solid];
  });
  return { boxes, berths: places.map(({ home }) => home) };
}

function mixShape(n: number): number {
  return mix(0.78, 1.22, random(n));
}
