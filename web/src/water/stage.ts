// Geometry between the page and the sea: where the horizon is, and which point of the water is
// under a pixel. Lengths are CSS pixels, heights on the screen run from 0 at the bottom to 1.

/** Focal length of the camera, and its height above the water at rest. */
export const LENS = 1.8;
export const EYE = 2.6;

/** Viewports wider than this have the headline standing in the water; others have it above. */
const WIDE = 1000;
const NARROW_LINE = 0.455;

/** The box of the drawn headline relative to the hero, with the last baseline and the type size. */
export interface HeadlineBox {
  readonly left: number;
  readonly top: number;
  readonly right: number;
  readonly bottom: number;
  readonly baseline: number;
  readonly size: number;
}

export interface Moon {
  readonly x: number;
  /** Height above the horizon, in clip units. */
  readonly rise: number;
  readonly radius: number;
}

export interface Stage {
  readonly width: number;
  readonly height: number;
  readonly aspect: number;
  /** Height of the line where the headline meets the water, 0 to 1. */
  readonly line: number;
  /** The horizon in clip units, -1 to 1. */
  readonly horizon: number;
  readonly moon: Moon;
}

export interface Camera {
  readonly x: number;
  readonly y: number;
  /** The horizon in clip units, moved by scrolling. */
  readonly horizon: number;
}

export type Point = readonly [number, number];

export function createStage(width: number, height: number, headline: HeadlineBox | null): Stage {
  const wide = width > WIDE;
  const feet = headline ? 1 - (headline.baseline + headline.size * 0.13) / height : NARROW_LINE;
  // On a low screen the headline reaches below the usual line, and the water goes down with it.
  const line = wide ? feet : Math.min(NARROW_LINE, feet);
  const lift = wide && headline ? (headline.size * 0.4) / height : 0;
  return {
    width,
    height,
    aspect: width / height,
    line,
    horizon: (line + lift) * 2 - 1,
    moon: wide ? { x: 0.24, rise: 0.4, radius: 0.17 } : { x: 0.58, rise: 0.062, radius: 0.058 },
  };
}

/** The point of the water under a pixel, or null at and above the horizon. */
export function seaAt(stage: Stage, camera: Camera, x: number, y: number): Point | null {
  const drop = camera.horizon - (1 - (y / stage.height) * 2);
  if (drop < 0.06) return null;
  const z = (LENS * camera.y) / drop;
  return [camera.x + (((x / stage.width) * 2 - 1) * z * stage.aspect) / LENS, z];
}

/** Where a point of the water is on the screen, in units of the screen height from the bottom left. */
export function screenAt(stage: Stage, camera: Camera, [x, z]: Point): Point {
  return [
    ((x - camera.x) * LENS) / z / 2 + stage.aspect / 2,
    (camera.horizon - (LENS * camera.y) / z + 1) / 2,
  ];
}
