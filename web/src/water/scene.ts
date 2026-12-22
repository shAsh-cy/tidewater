// Draws the water at the time of its timeline into one WebGL2 context. The sea is drawn into a
// buffer with one texel per dither cell and scaled up; the headline is drawn over it at full size.
import type { Theme } from "../design/tokens";
import { BOXES, BoxPass } from "./boxes";
import { DEEP } from "./deepWater";
import { FrameBlock, MAX_GROUPS } from "./frameBlock";
import {
  createPrograms,
  createTarget,
  createTexture,
  deleteTarget,
  UNIT,
  type Program,
  type Target,
} from "./gpu";
import { HEADLINE, type HeadlineImage } from "./headline";
import { ParticlePass, PARTICLE_LIFE, PARTICLES } from "./particles";
import { unit, WATER } from "./ramps";
import { FIELD, RippleField } from "./rippleField";
import { SEA, SeaPass } from "./sea";
import { SKY } from "./sky";
import { LENS, screenAt, type Camera, type Stage } from "./stage";
import { PATCH, type Timeline } from "./timeline";

const SOURCES = {
  field: FIELD,
  sky: SKY,
  sea: SEA,
  boxes: BOXES,
  particles: PARTICLES,
  deep: DEEP,
  headline: HEADLINE,
};

const SEA_FIELD = { columns: 240, rows: 168, size: [PATCH[2], PATCH[3]], keep: 0.988 } as const;
const GLASS_ROWS = 130;
/** Side in CSS pixels of the cells a burst breaks the headline into. */
const HEADLINE_CELL = 6;

/** A box far from the screen, so that the sea reflects nothing when there is no headline. */
const NOWHERE = { left: 1e6, top: 0, right: 2e6, bottom: 1 };

/** What the page shows of the water. */
export interface View {
  /** How far the hero has scrolled up, in viewport heights. */
  readonly scroll: number;
  /** Null above the surface; below it, 1 as the footer comes in and 0 when it fills the screen. */
  readonly dive: number | null;
}

/** Sizes that follow the page: the stage, the cell in device pixels, and the headline. */
export interface Fit {
  readonly stage: Stage;
  /** Device pixels per CSS pixel. */
  readonly ratio: number;
  /** Side of a dither cell in device pixels. */
  readonly cell: number;
  readonly headline: HeadlineImage | null;
}

export class Scene {
  readonly #gl: WebGL2RenderingContext;
  readonly #programs: Record<keyof typeof SOURCES, Program>;
  readonly #block: FrameBlock;
  readonly #empty: WebGLVertexArrayObject;
  readonly #sea: SeaPass;
  readonly #boxes: BoxPass;
  readonly #particles: ParticlePass;
  readonly #ripples: RippleField;
  readonly #image: WebGLTexture;
  #glass: RippleField | null = null;
  #target: Target | null = null;
  #fit: Fit | null = null;

  /** Throws when the browser cannot draw the water. */
  constructor(gl: WebGL2RenderingContext) {
    if (!gl.getExtension("EXT_color_buffer_float")) throw new Error("No float render targets");
    this.#gl = gl;
    this.#programs = createPrograms(gl, SOURCES);
    this.#block = new FrameBlock(gl);
    this.#empty = gl.createVertexArray();
    this.#sea = new SeaPass(gl, this.#programs.sea);
    this.#boxes = new BoxPass(gl, this.#programs.boxes);
    this.#particles = new ParticlePass(gl, this.#programs.particles);
    this.#ripples = new RippleField(gl, this.#programs.field, SEA_FIELD);
    gl.activeTexture(gl.TEXTURE0 + UNIT.headline);
    this.#image = createTexture(gl, gl.LINEAR);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  }

  setTheme(theme: Theme): void {
    const colors = WATER[theme];
    for (const name of ["ramp", "warm", "deep"] as const) {
      this.#block.set(
        name,
        colors[name].flatMap((hex) => [...unit(hex), 1]),
      );
    }
    this.#block.set("ink", [...unit(colors.ink), colors.night ? 1 : 0]);
    this.#block.set("tones", [...colors.sky, ...colors.sea]);
  }

  /** Takes new sizes. The buffers are made again only when their size changed. */
  setFit(fit: Fit): void {
    const gl = this.#gl;
    const { stage, ratio, cell, headline } = fit;
    this.#fit = fit;
    const { canvas } = gl;
    const width = Math.round(stage.width * ratio);
    const height = Math.round(stage.height * ratio);
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    this.#resize(Math.ceil(width / cell), Math.ceil(height / cell), stage.aspect);
    if (!headline) return;
    gl.activeTexture(gl.TEXTURE0 + UNIT.headline);
    gl.bindTexture(gl.TEXTURE_2D, this.#image);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, headline.image);
  }

  /**
   * Moves the timeline to a time and draws it. The same inputs and time give the same pixels.
   * Returns whether the headline is in the picture.
   */
  draw(timeline: Timeline, time: number, view: View): boolean {
    const fit = this.#fit;
    const target = this.#target;
    if (!fit || !target) return false;
    const gl = this.#gl;
    gl.bindVertexArray(this.#empty);
    timeline.advance(time, (sea, glass) => {
      this.#ripples.step(sea);
      this.#glass?.step(glass);
    });
    this.#describe(timeline, fit, target, view);
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.buffer);
    gl.viewport(0, 0, target.width, target.height);
    gl.activeTexture(gl.TEXTURE0 + UNIT.field);
    gl.bindTexture(gl.TEXTURE_2D, this.#ripples.texture);
    if (view.dive === null) this.#drawSea(timeline);
    else this.#cover(this.#programs.deep);
    this.#present(target, fit.cell);
    const { headline } = fit;
    const letters =
      view.dive === null && headline !== null && headline.box.bottom > view.scroll * fit.stage.height;
    if (letters) this.#drawHeadline();
    return letters;
  }

  setBoxes(timeline: Timeline): void {
    this.#boxes.setBoxes(timeline.layout.boxes);
    this.#block.set(
      "berths",
      timeline.layout.berths.slice(0, MAX_GROUPS).flatMap(({ x, z, width, depth }) => [x, z, width, depth]),
    );
  }

  /** Ends all ripples. */
  calm(): void {
    this.#ripples.clear();
    this.#glass?.clear();
  }

  dispose(): void {
    const gl = this.#gl;
    for (const { id } of Object.values(this.#programs)) gl.deleteProgram(id);
    for (const part of [this.#block, this.#sea, this.#boxes, this.#ripples, this.#glass]) part?.dispose();
    if (this.#target) deleteTarget(gl, this.#target);
    gl.deleteTexture(this.#image);
    gl.deleteVertexArray(this.#empty);
  }

  #resize(columns: number, rows: number, aspect: number): void {
    const old = this.#target;
    if (old?.width === columns && old.height === rows) return;
    if (old) deleteTarget(this.#gl, old);
    this.#target = createTarget(this.#gl, "scene", columns, rows);
    this.#glass?.dispose();
    this.#glass = new RippleField(this.#gl, this.#programs.field, {
      columns: Math.round(GLASS_ROWS * aspect),
      rows: GLASS_ROWS,
      size: [aspect, 1],
      keep: 0.982,
    });
  }

  /** Fills the uniform block for this frame. */
  #describe(timeline: Timeline, { stage, ratio, headline }: Fit, target: Target, view: View): void {
    const { now, compactAt, splitAt, splash, layout, rings } = timeline;
    const [x, y] = timeline.eye;
    const camera: Camera = { x, y, horizon: stage.horizon + view.scroll * 2 };
    const { moon, width, height } = stage;
    const block = this.#block;
    block.set("view", [target.width, target.height, now, timeline.chop]);
    block.set("camera", [x, y, camera.horizon, Math.sin(now * 0.3) * 0.07]);
    block.set("events", [compactAt, splitAt, splash.since, Math.min(layout.berths.length, MAX_GROUPS)]);
    block.set("splash", [...splash.at, 0.5, 0.4]);
    block.set("moon", [moon.x, camera.horizon + moon.rise, moon.radius]);
    block.set("glint", glint(stage));
    block.set("output", [width * ratio, height * ratio, HEADLINE_CELL * ratio, view.dive ?? 0]);
    block.set(
      "rings",
      rings.flatMap(({ at, since }) => [...at, since, 0]),
    );
    block.set(
      "shocks",
      rings.flatMap(({ at, since }) => [...screenAt(stage, camera, at), since, 0]),
    );
    const up = (from: number) => 1 - from / height + view.scroll;
    const { left, right, top, bottom } = headline?.box ?? NOWHERE;
    block.set("headline", [left / width, up(bottom), right / width, up(top)]);
    block.set("state", [stage.line + view.scroll, timeline.compacted ? 1 : 0, rings.length]);
    block.upload();
  }

  #drawSea({ now, compactAt, splash }: Timeline): void {
    const gl = this.#gl;
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.clear(gl.DEPTH_BUFFER_BIT);
    this.#sea.draw();
    gl.bindVertexArray(this.#empty);
    // After the sea, so that the depth test skips the sky behind it.
    this.#cover(this.#programs.sky);
    this.#boxes.draw();
    gl.bindVertexArray(this.#empty);
    if (now - compactAt < PARTICLE_LIFE) this.#particles.draw("burst");
    if (now - splash.since < PARTICLE_LIFE) this.#particles.draw("splash");
    gl.disable(gl.DEPTH_TEST);
  }

  #cover(program: Program): void {
    program.bind();
    this.#gl.drawArrays(this.#gl.TRIANGLES, 0, 3);
  }

  /** Scales the cells up to the canvas. */
  #present({ buffer, width, height }: Target, cell: number): void {
    const gl = this.#gl;
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, buffer);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, null);
    gl.blitFramebuffer(
      0,
      0,
      width,
      height,
      0,
      0,
      width * cell,
      height * cell,
      gl.COLOR_BUFFER_BIT,
      gl.NEAREST,
    );
  }

  #drawHeadline(): void {
    const gl = this.#gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);
    gl.enable(gl.BLEND);
    gl.activeTexture(gl.TEXTURE0 + UNIT.glass);
    gl.bindTexture(gl.TEXTURE_2D, this.#glass?.texture ?? null);
    this.#programs.headline.bind();
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.disable(gl.BLEND);
  }
}

/** Direction from the water to the moon, for the glitter path. */
function glint({ aspect, moon }: Stage): readonly number[] {
  const x = (moon.x * aspect) / LENS;
  const y = moon.rise / LENS;
  const length = Math.hypot(x, y, 1);
  return [x / length, y / length, 1 / length];
}
