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

/** Side of the largest small file, as a part of the way to the next one. */
const CROWD = 0.67;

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

function berth(index: number, count: number, share: number, aspect: number): Berth {
  const at = count > 1 ? index / (count - 1) : 0.5;
  const half = (z: number) => (z * aspect) / LENS;
  // Partitions stand next to each other, and none is wider than its way to the next.
  const room = (most: number, reach: number) => Math.min(most * share, reach / Math.max(1, count - 1));
  if (aspect < 1)
    return { x: mix(-0.2, 0.25, at), z: mix(8.6, 12.6, at), width: half(8.6) * 1.5, depth: room(2.4, 4) };
  const z = mix(9.8, 10.6, at);
  return { x: half(z) * mix(-0.47, 0.5, at), z, width: room(half(10) * 0.66, half(9.8) * 0.97), depth: 3.8 };
}

/** The size of the cells of a berth, one for each of n files, about so many columns to a row. */
function cell({ width, depth }: Berth, n: number, columnsPerRow: number): Point {
  const columns = Math.min(n, Math.ceil(Math.sqrt(n * columnsPerRow)));
  return [width / columns, depth / Math.ceil(n / columns)];
}

/** The middle of cell i of a berth. Of three rows, the first leans left and the last leans right. */
function spot(home: Berth, [width, depth]: Point, i: number, lean: number): Point {
  const columns = Math.round(home.width / width);
  const row = Math.floor(i / columns);
  const across = (i % columns) + 0.5 + ((row % 3) - 1) * lean;
  return [home.x - home.width / 2 + across * width, home.z - home.depth / 2 + (row + 0.5) * depth];
}

function sum(values: readonly number[]): number {
  return values.reduce((a, b) => a + b, 0);
}

function volume([w, h, d]: Size): number {
  return w * h * d;
}

/** A partition with its berth, and the cells of its small and of its merged files. */
interface Place extends FileGroup {
  readonly home: Berth;
  readonly loose: Point;
  readonly solid: Point;
}

/**
 * The volume of a byte, the same for all files. The fullest partition takes the room of fifteen boxes
 * of a given side, or less if its merged files would touch or its small ones stand inside each other.
 */
function volumePerByte(places: readonly Place[], side: number): number {
  return Math.min(
    ...places.flatMap(({ small, merged, loose, solid }) => {
      const crowded = CROWD * Math.min(...loose);
      const height = 0.9 * Math.min(solid[0] / MERGED_SHAPE[0], solid[1] / MERGED_SHAPE[2]);
      return [
        (15 * side ** 3) / Math.max(1, sum(small), sum(merged)),
        ...small.map((bytes) => crowded ** 3 / bytes),
        ...merged.map((bytes) => (volume(MERGED_SHAPE) * height ** 3) / bytes),
      ];
    }),
  );
}

export function layoutFiles(groups: readonly FileGroup[], aspect: number): FileLayout {
  // With more than two partitions, each berth is this part as wide, or on a tall screen as deep.
  const share = 2 / Math.max(2, groups.length);
  const tall = aspect < 1;
  const places = groups.map(({ small, merged }, g): Place => {
    const home = berth(g, groups.length, share, aspect);
    const loose = cell(home, small.length, (5 / 3) * (tall ? 1 / share : share));
    const solid = cell(home, merged.length, ((home.width / home.depth) * MERGED_SHAPE[2]) / MERGED_SHAPE[0]);
    return { small, merged, home, loose, solid };
  });
  const perByte = volumePerByte(places, tall ? 0.42 : 0.64);
  let key = 0;
  const boxes = places.flatMap(({ small, merged, home, loose, solid }, g) => [
    ...small.map((bytes, i): Box => {
      key += 1;
      const [x, z] = spot(home, loose, i, 0.175);
      const shape: Size = [mixShape(key * 3), mixShape(key * 3 + 1), mixShape(key * 3 + 2)];
      return {
        x: x + (random(key + 70) - 0.5) * 0.45 * share * loose[0],
        z: z + (random(key + 40) - 0.5) * 0.36 * share * loose[1],
        merged: false,
        seed: random(key + 9),
        size: sized(shape, bytes * perByte),
      };
    }),
    ...merged.map((bytes, i): Box => {
      const [x, z] = spot(home, solid, i, 0);
      const seed = mix(0.2, 0.82, g / Math.max(1, groups.length - 1));
      return { x, z, merged: true, seed, size: sized(MERGED_SHAPE, bytes * perByte) };
    }),
  ]);
  return { boxes, berths: places.map(({ home }) => home) };
}

function mixShape(n: number): number {
  return mix(0.78, 1.22, random(n));
}
