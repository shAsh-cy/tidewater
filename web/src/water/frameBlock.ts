// The values every shader shares, in one uniform block that is uploaded once per frame. This list
// is the only description of the block: the GLSL and the offsets both come from it.
import { MAX_RINGS } from "./timeline";

/** Partitions a burst throws particles from. */
export const MAX_GROUPS = 6;

/** Each entry is one row of four numbers, or an array of such rows. */
const ROWS = {
  view: "vec2 uRes; float uNow, uChop;",
  camera: "vec2 uCam; float uHor, uSwell;",
  state: "float uLine, uCompacted, uRings, uUnused;",
  events: "float uCompactAt, uSplitAt, uSplashAt, uGroups;",
  tones: "vec2 uSky, uSea;",
  headline: "vec4 uRect;",
  moon: "vec4 uMoon;",
  glint: "vec4 uGlint;",
  output: "vec2 uFull; float uCell, uDive;",
  splash: "vec4 uSplash;",
  ink: "vec3 uInk; float uNight;",
  rings: `vec4 uRing[${MAX_RINGS}];`,
  shocks: `vec4 uShock[${MAX_RINGS}];`,
  berths: `vec4 uBerth[${MAX_GROUPS}];`,
  ramp: "vec4 uRamp[8];",
  warm: "vec4 uWarm[3];",
  deep: "vec4 uDeep[3];",
};

type Row = keyof typeof ROWS;

export const FRAME_GLSL = `layout(std140) uniform Frame { ${Object.values(ROWS).join(" ")} };`;

/** Where each entry starts, in numbers, and the length of the block. */
const START = new Map<string, number>();
let length = 0;
for (const [name, glsl] of Object.entries(ROWS)) {
  START.set(name, length);
  length += 4 * Number(/\[(\d+)\]/.exec(glsl)?.[1] ?? 1);
}

export class FrameBlock {
  readonly #gl: WebGL2RenderingContext;
  readonly #buffer: WebGLBuffer;
  readonly #data = new Float32Array(length);

  constructor(gl: WebGL2RenderingContext) {
    this.#gl = gl;
    this.#buffer = gl.createBuffer();
    gl.bindBufferBase(gl.UNIFORM_BUFFER, 0, this.#buffer);
    gl.bufferData(gl.UNIFORM_BUFFER, this.#data.byteLength, gl.DYNAMIC_DRAW);
  }

  set(row: Row, values: ArrayLike<number>): void {
    this.#data.set(values, START.get(row));
  }

  upload(): void {
    this.#gl.bufferSubData(this.#gl.UNIFORM_BUFFER, 0, this.#data);
  }

  dispose(): void {
    this.#gl.deleteBuffer(this.#buffer);
  }
}
