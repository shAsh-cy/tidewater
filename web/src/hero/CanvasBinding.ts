// Ties the canvas renderer to its canvas, the store and the pointer. A plain class with no React
// in it: the one effect of HeroCanvas creates a binding, attaches it, and detaches it on cleanup.
import type { Controller } from "../app/controller";
import { spawnRipple } from "../design/motion";
import { palettes } from "../design/tokens";
import type { Scenario } from "../generated/report";
import { heroChanged, heroFocus } from "../state/selectors";
import type { AppState, Store } from "../state/store";
import { scenarioFacts } from "./layout";
import { isCompaction } from "./tide";
import { FIRST_FRAME_MARK, TimelapseRenderer, type DrawContext } from "./TimelapseRenderer";

export interface CanvasParts {
  readonly canvas: HTMLCanvasElement;
  readonly ctx: DrawContext;
  /** The overlay above the canvas that ripples are drawn into, when it is mounted. */
  readonly ripples: HTMLElement | null;
  readonly scenario: Scenario;
  readonly store: Store<AppState>;
  readonly controller: Controller;
}

export class CanvasBinding {
  readonly #parts: CanvasParts;
  readonly #renderer: TimelapseRenderer;
  /** What the last drawing showed, so a store change that alters none of it draws nothing. */
  #drawnFor: string | null = null;
  #rippledAt: number;
  #wasPlaying: boolean;

  constructor(parts: CanvasParts) {
    this.#parts = parts;
    this.#renderer = new TimelapseRenderer(parts.ctx, () => {
      performance.mark(FIRST_FRAME_MARK);
    });
    const { hero } = parts.store.getSnapshot();
    this.#rippledAt = hero.frame;
    this.#wasPlaying = hero.playing;
  }

  /** Starts drawing and listening. Returns the function that stops both. */
  attach(): () => void {
    const { canvas, store } = this.#parts;
    const observer = new ResizeObserver(this.#fit);
    observer.observe(canvas);
    this.#fit();
    const unsubscribe = store.subscribe(this.#onChange);
    canvas.addEventListener("pointermove", this.#onMove);
    canvas.addEventListener("pointerleave", this.#onLeave);
    canvas.addEventListener("click", this.#onClick);
    return () => {
      observer.disconnect();
      unsubscribe();
      canvas.removeEventListener("pointermove", this.#onMove);
      canvas.removeEventListener("pointerleave", this.#onLeave);
      canvas.removeEventListener("click", this.#onClick);
    };
  }

  /** The file under the pointer is the one the page describes. */
  readonly #onMove = (event: PointerEvent): void => {
    const { x, y } = this.#point(event);
    this.#parts.controller.setHover(this.#renderer.fileAt(x, y));
  };

  readonly #onLeave = (): void => {
    this.#parts.controller.setHover(null);
  };

  /** A click on a band highlights its partition. */
  readonly #onClick = (event: MouseEvent): void => {
    const partition = this.#renderer.partitionAt(this.#point(event).y);
    if (partition !== null) this.#parts.controller.setFocus(partition);
  };

  readonly #onChange = (): void => {
    this.#draw(false);
    this.#ripple();
  };

  /** Sizes the backing store to the box of the canvas and the pixel ratio, then draws. */
  readonly #fit = (): void => {
    const { canvas } = this.#parts;
    const box = canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(box.width * ratio);
    canvas.height = Math.round(box.height * ratio);
    this.#renderer.resize(box.width, box.height, ratio);
    this.#draw(true);
  };

  #point(event: MouseEvent): { x: number; y: number } {
    const box = this.#parts.canvas.getBoundingClientRect();
    return { x: event.clientX - box.left, y: event.clientY - box.top };
  }

  #draw(force: boolean): void {
    const { scenario, store } = this.#parts;
    const state = store.getSnapshot();
    const current = scenario.frames[state.hero.frame];
    const focus = heroFocus(state);
    const hoverFileId = state.hero.hover?.file[0] ?? null;
    const key = [state.hero.frame, focus, hoverFileId, state.theme].join("|");
    if (!current || (!force && key === this.#drawnFor)) return;
    this.#drawnFor = key;
    this.#renderer.draw({
      partitions: current.partitions,
      focus,
      changed: heroChanged(state),
      hoverFileId,
      targetBytes: scenario.target_file_size_bytes,
      maxBytes: scenarioFacts(scenario).maxBytes,
      palette: palettes[state.theme],
    });
  }

  /** True when playback has just stepped onto the next frame with motion allowed. */
  #crossed(state: AppState): boolean {
    // The last tick of a playback stops it in the same update, so the test is on the state before.
    const crossed = state.hero.frame === this.#rippledAt + 1 && this.#wasPlaying && !state.reducedMotion;
    this.#rippledAt = state.hero.frame;
    this.#wasPlaying = state.hero.playing;
    return crossed;
  }

  /**
   * When playback crosses a compaction, one ring expands from a band the compaction changed: the
   * highlighted one if it changed, else the first. It is an overlay that draws a thin ring and no
   * fill, so no file is covered for longer than the ring takes to pass.
   */
  #ripple(): void {
    const { scenario, store, ripples } = this.#parts;
    const state = store.getSnapshot();
    const current = scenario.frames[state.hero.frame];
    if (!this.#crossed(state) || !current || !isCompaction(current) || !ripples) return;
    const changed = heroChanged(state);
    const focus = heroFocus(state);
    const from = focus !== null && changed.includes(focus) ? focus : (changed[0] ?? "");
    const band = this.#renderer.bandCenter(from);
    if (band) spawnRipple(ripples, band.x, band.y, band.size);
  }
}
