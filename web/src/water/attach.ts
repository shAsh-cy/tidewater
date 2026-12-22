// Connects elements of the page to the water, for use with useRenderer.
import type { Attach } from "./useRenderer";
import type { Water } from "./water";

/** Pixels the pointer moves before the water hears of it. */
const STRIDE = 14;
/** Parts of the hero where a click does not reach the water. */
const DRY = "a, button, input, select, [data-dry]";

/** The element behind the page that holds the canvas. Give it the class "water". */
export const attachCanvas: Attach<HTMLElement, Water> = (host, water) => water.mount(host);

/** The h1. Its child elements are its lines. Give it the class "water-headline". */
export const attachHeadline: Attach<HTMLElement, Water> = (headline, water) => water.showHeadline(headline);

/** The footer that shows the deep water. */
export const attachDeep: Attach<HTMLElement, Water> = (footer, water) => water.showDeep(footer);

/** The hero that shows the sea. The pointer leaves a wake and a click makes a splash. */
export const attachHero: Attach<HTMLElement, Water> = (hero, water) => {
  const hide = water.showSea(hero);
  let [x, y] = [0, 0];
  const move = (event: PointerEvent) => {
    const pixels = Math.hypot(event.clientX - x, event.clientY - y);
    if (pixels <= STRIDE) return;
    [x, y] = [event.clientX, event.clientY];
    water.pointer(x, y, pixels);
  };
  const click = (event: MouseEvent) => {
    if (event.target instanceof Element && event.target.closest(DRY)) return;
    water.splash(event.clientX, event.clientY);
  };
  window.addEventListener("pointermove", move, { passive: true });
  hero.addEventListener("click", click);
  return () => {
    window.removeEventListener("pointermove", move);
    hero.removeEventListener("click", click);
    hide();
  };
};
