// The values every shader shares, in one uniform block that is uploaded once per frame. This list
// is the only description of the block: the GLSL and the offsets both come from it.
import { MAX_RINGS } from "./timeline";

/** Partitions a burst throws particles from. */
export const MAX_GROUPS = 6;

/** Name, size in rows of four numbers, and declaration. */
const ROWS = [
  ["view", 1, "vec2 uRes; float uNow, uChop;"],
  ["camera", 1, "vec2 uCam; float uHor, uSwell;"],
  ["state", 1, "float uLine, uCompacted, uRings, uUnused;"],
  ["events", 1, "float uCompactAt, uSplitAt, uSplashAt, uGroups;"],
  ["tones", 1, "vec2 uSky, uSea;"],
  ["headline", 1, "vec4 uRect;"],
  ["moon", 1, "vec4 uMoon;"],
  ["glint", 1, "vec4 uGlint;"],
  ["output", 1, "vec2 uFull; float uCell, uDive;"],
  ["splash", 1, "vec4 uSplash;"],
  ["ink", 1, "vec3 uInk; float uNight;"],
  ["rings", MAX_RINGS, `vec4 uRing[${MAX_RINGS}];`],
  ["shocks", MAX_RINGS, `vec4 uShock[${MAX_RINGS}];`],
  ["berths", MAX_GROUPS, `vec4 uBerth[${MAX_GROUPS}];`],
  ["ramp", 8, "vec4 uRamp[8];"],
  ["warm", 3, "vec4 uWarm[3];"],
  ["deep", 3, "vec4 uDeep[3];"],
] as const;

type Row = (typeof ROWS)[number][0];

export const FRAME_GLSL = `layout(std140) uniform Frame { ${ROWS.map(([, , glsl]) => glsl).join(" ")} };`;

function offsets(): { readonly at: Readonly<Record<Row, number>>; readonly length: number } {
  let length = 0;
  const entries = ROWS.map(([name, rows]) => {
    const start = length;
    length += rows * 4;
    return [name, start] as const;
  });
  return { at: Object.fromEntries(entries) as Record<Row, number>, length };
}

const LAYOUT = offsets();

export class FrameBlock {
  readonly #gl: WebGL2RenderingContext;
  readonly #buffer: WebGLBuffer;
  readonly #data = new Float32Array(LAYOUT.length);

  constructor(gl: WebGL2RenderingContext) {
    this.#gl = gl;
    this.#buffer = gl.createBuffer();
    gl.bindBufferBase(gl.UNIFORM_BUFFER, 0, this.#buffer);
    gl.bufferData(gl.UNIFORM_BUFFER, this.#data.byteLength, gl.DYNAMIC_DRAW);
  }

  set(row: Row, values: ArrayLike<number>): void {
    this.#data.set(values, LAYOUT.at[row]);
  }

  upload(): void {
    this.#gl.bufferSubData(this.#gl.UNIFORM_BUFFER, 0, this.#data);
  }

  dispose(): void {
    this.#gl.deleteBuffer(this.#buffer);
  }
}
