// The one 8x8 Bayer matrix of the site, as numbers for canvas code and as GLSL for the shaders.

/**
 * The threshold of a cell in a 2x2 block is the fraction of x * RIGHT + y * y * DOWN. The 8x8 matrix
 * nests three of these blocks, the finest one with the most weight.
 */
const RIGHT = 0.5;
const DOWN = 0.75;

function block(x: number, y: number): number {
  return (Math.floor(x) * RIGHT + Math.floor(y) ** 2 * DOWN) % 1;
}

/** Thresholds from 0 to 63/64, row by row. */
export const BAYER: readonly number[] = Array.from({ length: 64 }, (_, i) => {
  const [x, y] = [i & 7, i >> 3];
  return block(x, y) + block(x / 2, y / 2) / 4 + block(x / 4, y / 4) / 16;
});

/** The threshold of the cell at whole coordinates. */
export function bayer(x: number, y: number): number {
  return BAYER[(y & 7) * 8 + (x & 7)] ?? 0;
}

/** The same rule for shaders, where it is faster than reading the matrix from an array. */
export const BAYER_GLSL = `
float block(vec2 a){ a=floor(a); return fract(a.x*${RIGHT}+a.y*a.y*${DOWN}); }
float bayer(vec2 a){ return block(a)+(block(a*.5)+block(a*.25)*.25)*.25; }`;

/** Size of the repeating tile of a section edge, in dither cells. */
export const EDGE = { columns: 80, rows: 20 } as const;

/** Whether a cell of the wave-shaped edge between two sections belongs to the lower one. */
export function edgeCell(column: number, row: number): boolean {
  const turn = (column / EDGE.columns) * 2 * Math.PI;
  const wave = Math.sin(turn) * 3.2 + Math.sin(turn * 2 + 1) * 1.6;
  return bayer(column, row) < (row - 6 + wave) / 11;
}
