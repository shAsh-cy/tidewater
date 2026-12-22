// The water of the site: one canvas with one WebGL2 context, kept for as long as the page lives.
// This class decides when to draw. What is drawn is in Scene, what happens on it is in Timeline.
import type { Theme } from "../design/tokens";
import { createStore, type Store } from "../state/external";
import { applyWaterColors } from "./css";
import { layoutFiles, type FileGroup } from "./files";
import { FrameLoop } from "./frameLoop";
import { readHeadline } from "./headline";
import { Page } from "./page";
import { QualityControl } from "./quality";
import { Scene } from "./scene";
import { createStage, seaAt, type Point, type Stage } from "./stage";
import { Timeline } from "./timeline";

/**
 * running: animated while it can be seen.
 * still: a still frame, drawn again only when something changes.
 * unavailable: nothing is drawn. The page shows its static gradient and the text of the h1, and
 * should hide the controls of the water.
 */
export type WaterMode = "running" | "still" | "unavailable";

export interface WaterOptions {
  readonly theme: Theme;
  readonly reducedMotion: boolean;
}

export class Water {
  /** The mode, with subscribe and getSnapshot. */
  readonly mode: Store<WaterMode> = createStore<WaterMode>("unavailable");
  readonly #canvas = document.createElement("canvas");
  readonly #timeline = new Timeline();
  readonly #quality = new QualityControl();
  readonly #loop = new FrameLoop((seconds, elapsed) => {
    this.#draw(seconds, elapsed);
  });
  readonly #page = new Page(() => {
    this.#wake();
  });
  readonly #resizes = new ResizeObserver(() => {
    this.#refit();
  });
  #scene: Scene | null = null;
  #host: HTMLElement | null = null;
  #headline: HTMLElement | null = null;
  #stage: Stage | null = null;
  #files: readonly FileGroup[] = [];
  #theme: Theme;
  #reducedMotion: boolean;
  #covered = false;
  #stale = true;
  #ratio: MediaQueryList | null = null;
  /** The pixel ratio of the last layout. */
  #fitted = 0;

  constructor({ theme, reducedMotion }: WaterOptions) {
    this.#theme = theme;
    this.#reducedMotion = reducedMotion;
    this.#canvas.className = "water__canvas";
    this.#canvas.addEventListener("webglcontextlost", this.#lose);
    this.#canvas.addEventListener("webglcontextrestored", this.#start);
    document.fonts.addEventListener("loadingdone", this.#refit);
    this.#watchRatio();
  }

  /** Puts the canvas into an element of the page. Returns the way back, as the next three do. */
  mount(host: HTMLElement): () => void {
    this.#host = host;
    host.append(this.#canvas);
    applyWaterColors(host, this.#theme);
    this.#resizes.observe(host);
    if (this.#scene) this.#refit();
    else this.#start();
    return () => {
      this.#resizes.unobserve(host);
      if (this.#host !== host) return;
      this.#canvas.remove();
      this.#host = null;
      this.#wake();
    };
  }

  /** Shows the sea while this element is on the screen. The sea scrolls with it. */
  showSea(hero: HTMLElement): () => void {
    this.#refit();
    return this.#page.show("hero", hero);
  }

  /** Shows the deep water while this element is on the screen. */
  showDeep(footer: HTMLElement): () => void {
    return this.#page.show("footer", footer);
  }

  /** Lets an h1 stand in the water. Each of its child elements is one line. */
  showHeadline(headline: HTMLElement): () => void {
    this.#headline = headline;
    this.#resizes.observe(headline);
    this.#refit();
    return () => {
      this.#resizes.unobserve(headline);
      headline.removeAttribute("data-drawn");
      if (this.#headline === headline) this.#headline = null;
      this.#refit();
    };
  }

  setTheme(theme: Theme): void {
    this.#theme = theme;
    if (this.#host) applyWaterColors(this.#host, theme);
    this.#scene?.setTheme(theme);
    this.#wake();
  }

  setFiles(files: readonly FileGroup[]): void {
    this.#files = files;
    this.#refit();
  }

  setReducedMotion(reducedMotion: boolean): void {
    this.#reducedMotion = reducedMotion;
    this.#wake();
  }

  /** Tells the water that something, such as an open menu, hides all of it. It pauses until then. */
  setCovered(covered: boolean): void {
    this.#covered = covered;
    this.#wake();
  }

  /** Breaks the small files up into their merged ones. The shock goes through the headline as well. */
  burst(shock?: boolean): void {
    this.#fit();
    this.#timeline.burst(shock);
    this.#wake();
  }

  /** Drops the small files back into the sea. */
  split(): void {
    this.#fit();
    this.#timeline.split();
    this.#wake();
  }

  /** The pointer is at a point of the viewport, some pixels from where it was reported last. */
  pointer(x: number, y: number, pixels: number): void {
    const stage = this.#movingStage();
    if (!stage) return;
    this.#timeline.look((x / stage.width) * 2 - 1, (y / stage.height) * 2 - 1);
    this.#timeline.wake(onGlass(stage, x, y), this.#onSea(stage, x, y), pixels);
  }

  splash(x: number, y: number): void {
    const stage = this.#movingStage();
    if (stage) this.#timeline.press(onGlass(stage, x, y), this.#onSea(stage, x, y));
  }

  /** Gives the context and every listener back. The object cannot be used again. */
  dispose(): void {
    document.fonts.removeEventListener("loadingdone", this.#refit);
    this.#ratio?.removeEventListener("change", this.#watchRatio);
    this.#page.dispose();
    this.#resizes.disconnect();
    // Gives back all buffers, textures and programs at once. Asking for a context could make a new one.
    if (this.#scene) this.#canvas.getContext("webgl2")?.getExtension("WEBGL_lose_context")?.loseContext();
    this.#canvas.remove();
    this.#lose();
  }

  readonly #start = (): void => {
    try {
      const gl = this.#canvas.getContext("webgl2", {
        antialias: false,
        alpha: false,
        powerPreference: "low-power",
      });
      if (!gl) throw new Error("No WebGL2");
      this.#scene = new Scene(gl);
      this.#scene.setTheme(this.#theme);
      // The new ripple fields are flat, so nothing that was under way can go on.
      this.#timeline.settle();
    } catch (error) {
      console.warn("The water is off.", error);
    }
    this.#refit();
  };

  /** Goes on without a scene. */
  readonly #lose = (event?: Event): void => {
    // Without this the browser never restores the context.
    event?.preventDefault();
    this.#scene = null;
    this.#wake();
  };

  /** Wakes a still sea when the pixel ratio changes. A query holds for one ratio only. */
  readonly #watchRatio = (): void => {
    this.#ratio = matchMedia(`(resolution: ${devicePixelRatio}dppx)`);
    this.#ratio.addEventListener("change", this.#watchRatio, { once: true });
    this.#refit();
  };

  readonly #refit = (): void => {
    this.#stale = true;
    this.#wake();
  };

  /** Whether anyone can see the canvas. */
  get #visible(): boolean {
    return this.#page.visible && !this.#covered;
  }

  #currentMode(): WaterMode {
    if (!this.#scene || !this.#host) return "unavailable";
    return this.#reducedMotion || this.#quality.still ? "still" : "running";
  }

  /** Brings the mode and the loop in line with everything that can change them. */
  #wake(): void {
    const mode = this.#currentMode();
    if (mode === "still") {
      this.#timeline.settle();
      this.#scene?.calm();
    }
    if (this.#host) this.#host.dataset.view = this.#page.below ? "deep" : "sea";
    const off = mode === "unavailable";
    this.#canvas.hidden = off;
    if (off) this.#headline?.removeAttribute("data-drawn");
    if (!off && this.#visible) this.#loop.run(mode === "running");
    else this.#loop.stop();
    this.mode.update(() => mode);
  }

  /** Lays everything out for the page as it is now, if anything has changed since the last time. */
  #fit(): void {
    const scene = this.#scene;
    const host = this.#host;
    if (!scene || !host || !this.#stale) return;
    const { clientWidth: width, clientHeight: height } = host;
    this.#stale = false;
    this.#fitted = devicePixelRatio;
    if (width === 0 || height === 0) return;
    const ratio = Math.min(devicePixelRatio, 2);
    const { hero } = this.#page;
    const headline = this.#headline && hero ? readHeadline(this.#headline, hero, ratio) : null;
    const stage = createStage(width, height, headline?.box ?? null);
    this.#stage = stage;
    this.#timeline.layout = layoutFiles(this.#files, stage.aspect);
    scene.setBoxes(this.#timeline);
    // Whole device pixels, so that all cells are the same size at a ratio of 1.25 or 1.5.
    scene.setFit({ stage, ratio, cell: Math.round(this.#quality.cell * ratio), headline });
  }

  #draw(seconds: number, elapsed: number | null): void {
    const scene = this.#scene;
    // The browser does not always tell of a new ratio.
    if (this.#fitted !== devicePixelRatio) this.#stale = true;
    this.#fit();
    if (!scene || !this.#stage) return;
    const view = this.#page.view(this.#stage.height);
    const letters = scene.draw(this.#timeline, this.#timeline.now + seconds, view);
    // The text of the page is hidden only while the canvas shows it.
    this.#headline?.toggleAttribute("data-drawn", letters);
    if (elapsed !== null && this.#quality.sample(elapsed)) this.#refit();
  }

  /** The stage while there is motion that an input can add to. */
  #movingStage(): Stage | null {
    return this.mode.getSnapshot() === "running" && this.#visible ? this.#stage : null;
  }

  #onSea(stage: Stage, x: number, y: number): Point | null {
    const [eyeX, eyeY] = this.#timeline.eye;
    const { scroll, dive } = this.#page.view(stage.height);
    if (dive !== null) return null;
    return seaAt(stage, { x: eyeX, y: eyeY, horizon: stage.horizon + scroll * 2 }, x, y);
  }
}

/** A point of the viewport as a place on the ripple field of the headline. */
function onGlass(stage: Stage, x: number, y: number): Point {
  return [x / stage.width, 1 - y / stage.height];
}
