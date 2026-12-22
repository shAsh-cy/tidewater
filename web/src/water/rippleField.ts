// A field of ripples: a damped wave equation on a texture. The sea has one in world space and the
// headline has one in screen space.
import { COVER_VS } from "./glsl";
import { createTarget, deleteTarget, UNIT, type Program, type Shaders, type Target } from "./gpu";
import type { Drop } from "./timeline";

/**
 * Red holds the height now and green the height one step ago. Blue and alpha hold the slope, so
 * that a reader needs one sample and not five. The edges absorb. The wave factor is 0.42; the
 * scheme is stable up to 0.75.
 */
export const FIELD: Shaders = [
  COVER_VS,
  `precision highp float; precision highp sampler2D;
uniform sampler2D uField; uniform vec4 uDrop; uniform vec2 uSize; uniform float uKeep; out vec4 o;
void main(){ ivec2 p=ivec2(gl_FragCoord.xy),m=textureSize(uField,0)-1;
#define H(x,y) texelFetch(uField,clamp(p+ivec2(x,y),ivec2(0),m),0).r
 vec2 c=texelFetch(uField,p,0).rg,size=vec2(m+1); float e=H(1,0),w=H(-1,0),n=H(0,1),s=H(0,-1);
 float h=2.*c.r-c.g+.42*((e+w+n+s)*.6667+(H(1,1)+H(-1,1)+H(1,-1)+H(-1,-1))*.1667-3.3333*c.r);
 vec2 uv=gl_FragCoord.xy/size,q=(uv-uDrop.xy)*uSize,b=min(uv,1.-uv); float r=dot(q,q)/(uDrop.z*uDrop.z);
 h+=uDrop.w*(1.-r)*exp(-r);
 o=vec4(clamp(h*uKeep*mix(.86,1.,smoothstep(0.,.08,min(b.x,b.y))),-1.5,1.5),c.r,vec2(e-w,n-s)*size/uSize*.5); }`,
];

const NO_DROP: Drop = [0, 0, 1, 0];
/** Share of a drop at which its ripples hardly change a tone. */
const FLAT = 0.008;

export interface FieldShape {
  readonly columns: number;
  readonly rows: number;
  /** Width and height in the units of the drops. */
  readonly size: readonly [number, number];
  /** Share of the height that is left after a step. */
  readonly keep: number;
}

export class RippleField {
  readonly #gl: WebGL2RenderingContext;
  readonly #program: Program;
  readonly #shape: FieldShape;
  readonly #uDrop: WebGLUniformLocation | null;
  readonly #uSize: WebGLUniformLocation | null;
  readonly #uKeep: WebGLUniformLocation | null;
  /** Steps until the last drop has faded. A calm field costs nothing. */
  readonly #fade: number;
  #left = 0;
  #front: Target;
  #back: Target;

  constructor(gl: WebGL2RenderingContext, program: Program, shape: FieldShape) {
    this.#gl = gl;
    this.#program = program;
    this.#shape = shape;
    this.#uDrop = program.at("uDrop");
    this.#uSize = program.at("uSize");
    this.#uKeep = program.at("uKeep");
    // A step keeps this share of the height, but a wave swings between two steps: its height falls
    // only by the square root of it.
    this.#fade = Math.ceil((2 * Math.log(FLAT)) / Math.log(shape.keep));
    this.#front = createTarget(gl, "field", shape.columns, shape.rows);
    this.#back = createTarget(gl, "field", shape.columns, shape.rows);
  }

  get texture(): WebGLTexture {
    return this.#front.texture;
  }

  /** Moves on by one step. The caller has bound the empty vertex array. */
  step(drop: Drop | undefined): void {
    if (drop) this.#left = this.#fade;
    if (this.#left === 0) return;
    if (this.#left === 1) {
      this.clear();
      return;
    }
    this.#left -= 1;
    const gl = this.#gl;
    this.#program.bind();
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.#back.buffer);
    gl.viewport(0, 0, this.#back.width, this.#back.height);
    gl.activeTexture(gl.TEXTURE0 + UNIT.field);
    gl.bindTexture(gl.TEXTURE_2D, this.#front.texture);
    gl.uniform4fv(this.#uDrop, drop ?? NO_DROP);
    gl.uniform2fv(this.#uSize, this.#shape.size);
    gl.uniform1f(this.#uKeep, this.#shape.keep);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    [this.#front, this.#back] = [this.#back, this.#front];
  }

  clear(): void {
    if (this.#left === 0) return;
    const gl = this.#gl;
    this.#left = 0;
    gl.clearColor(0, 0, 0, 0);
    for (const { buffer } of [this.#front, this.#back]) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, buffer);
      gl.clear(gl.COLOR_BUFFER_BIT);
    }
  }

  dispose(): void {
    deleteTarget(this.#gl, this.#front);
    deleteTarget(this.#gl, this.#back);
  }
}
