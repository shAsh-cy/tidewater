// The one 8x8 Bayer matrix of the site, as numbers for canvas code and as GLSL for the shaders.

/** Order of the four cells of a 2x2 block: top left, top right, bottom left, bottom right. */
const BLOCK = [0, 2, 3, 1];

function threshold(x: number, y: number): number {
  let rank = 0;
  for (let bit = 0; bit < 3; bit += 1) {
    rank = rank * 4 + (BLOCK[((y >> bit) & 1) * 2 + ((x >> bit) & 1)] ?? 0);
  }
  return rank / 64;
}

/** Thresholds from 0 to 63/64, row by row. */
export const BAYER: readonly number[] = Array.from({ length: 64 }, (_, i) => threshold(i & 7, i >> 3));

/** The threshold of the cell at whole coordinates. */
export function bayer(x: number, y: number): number {
  return BAYER[(y & 7) * 8 + (x & 7)] ?? 0;
}

export const BAYER_GLSL = `
const float BAYER[64]=float[64](${BAYER.map((v) => v.toFixed(6)).join()});
float bayer(vec2 a){ ivec2 p=ivec2(a)&7; return BAYER[p.y*8+p.x]; }`;

/** Size of the repeating tile of a section edge, in dither cells. */
export const EDGE = { columns: 80, rows: 20 } as const;

/** Whether a cell of the wave-shaped edge between two sections belongs to the lower one. */
export function edgeCell(column: number, row: number): boolean {
  const turn = (column / EDGE.columns) * 2 * Math.PI;
  const wave = Math.sin(turn) * 3.2 + Math.sin(turn * 2 + 1) * 1.6;
  return bayer(column, row) < (row - 6 + wave) / 11;
}
