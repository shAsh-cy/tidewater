// The few WebGL2 objects the water needs: programs, textures and render targets.

/** Texture units, fixed for the whole engine and set once when a program is linked. */
export const UNIT = { field: 0, headline: 1, glass: 2 } as const;
const SAMPLERS = { uField: UNIT.field, uHeadline: UNIT.headline, uGlass: UNIT.glass };

/** Vertex and fragment shader. */
export type Shaders = readonly [string, string];

export interface Program {
  readonly id: WebGLProgram;
  /** Makes this the program that draws. */
  readonly bind: () => void;
  /** The location of a uniform outside the shared block. */
  readonly at: (name: string) => WebGLUniformLocation | null;
}

function compile(gl: WebGL2RenderingContext, type: number, source: string): WebGLShader {
  const shader = gl.createShader(type);
  if (!shader) throw new Error("No shader object");
  gl.shaderSource(shader, `#version 300 es\n${source}`);
  gl.compileShader(shader);
  return shader;
}

function finish(gl: WebGL2RenderingContext, id: WebGLProgram, shaders: readonly WebGLShader[]): Program {
  if (!gl.getProgramParameter(id, gl.LINK_STATUS)) {
    const logs = [gl.getProgramInfoLog(id), ...shaders.map((shader) => gl.getShaderInfoLog(shader))];
    throw new Error(`Shader program failed: ${logs.filter(Boolean).join("\n")}`);
  }
  for (const shader of shaders) gl.deleteShader(shader);
  const bind = () => {
    gl.useProgram(id);
  };
  bind();
  for (const [name, unit] of Object.entries(SAMPLERS)) gl.uniform1i(gl.getUniformLocation(id, name), unit);
  const block = gl.getUniformBlockIndex(id, "Frame");
  if (block !== gl.INVALID_INDEX) gl.uniformBlockBinding(id, block, 0);
  return { id, bind, at: (name) => gl.getUniformLocation(id, name) };
}

/** Starts every compilation before it reads any result, so that a driver can work in parallel. */
export function createPrograms<K extends string>(
  gl: WebGL2RenderingContext,
  sources: Readonly<Record<K, Shaders>>,
): Record<K, Program> {
  const started = Object.entries<Shaders>(sources).map(([name, [vertex, fragment]]) => {
    const id = gl.createProgram();
    const shaders = [compile(gl, gl.VERTEX_SHADER, vertex), compile(gl, gl.FRAGMENT_SHADER, fragment)];
    for (const shader of shaders) gl.attachShader(id, shader);
    gl.linkProgram(id);
    return { name, id, shaders };
  });
  return Object.fromEntries(
    started.map(({ name, id, shaders }) => [name, finish(gl, id, shaders)]),
  ) as Record<K, Program>;
}

export function createTexture(gl: WebGL2RenderingContext, filter: number): WebGLTexture {
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return texture;
}

export interface Target {
  readonly texture: WebGLTexture;
  readonly buffer: WebGLFramebuffer;
  readonly depth: WebGLRenderbuffer | null;
  readonly width: number;
  readonly height: number;
}

type TargetKind = "scene" | "field";

/** A scene has eight-bit colour and depth. A field has four half floats and smooth sampling. */
export function createTarget(
  gl: WebGL2RenderingContext,
  kind: TargetKind,
  width: number,
  height: number,
): Target {
  const scene = kind === "scene";
  gl.activeTexture(gl.TEXTURE0);
  const texture = createTexture(gl, scene ? gl.NEAREST : gl.LINEAR);
  gl.texStorage2D(gl.TEXTURE_2D, 1, scene ? gl.RGBA8 : gl.RGBA16F, width, height);
  const buffer = gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER, buffer);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
  let depth: WebGLRenderbuffer | null = null;
  if (scene) {
    depth = gl.createRenderbuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, width, height);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, depth);
  }
  return { texture, buffer, depth, width, height };
}

export function deleteTarget(gl: WebGL2RenderingContext, target: Target): void {
  gl.deleteTexture(target.texture);
  gl.deleteFramebuffer(target.buffer);
  gl.deleteRenderbuffer(target.depth);
}
