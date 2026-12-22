// Which parts of the page show the water, and where they are. The hero shows the sea and the
// footer shows the deep water; the canvas is covered when neither is on the screen.
import type { View } from "./scene";

type Part = "hero" | "footer";

export class Page {
  readonly #changed: () => void;
  readonly #observer: IntersectionObserver;
  readonly #seen = new Set<Element>();
  readonly #parts: Record<Part, HTMLElement | null> = { hero: null, footer: null };

  /** Calls back when a part comes in or goes out, when the page scrolls and when the tab is hidden or shown. */
  constructor(changed: () => void) {
    this.#changed = changed;
    this.#observer = new IntersectionObserver(
      (entries) => {
        // By area: a part that only touches the edge of the screen counts as intersecting.
        for (const { target, intersectionRatio } of entries) {
          if (intersectionRatio > 0) this.#seen.add(target);
          else this.#seen.delete(target);
        }
        changed();
      },
      { threshold: 1e-6 },
    );
    document.addEventListener("visibilitychange", changed);
    window.addEventListener("scroll", changed, { passive: true });
  }

  get hero(): HTMLElement | null {
    return this.#parts.hero;
  }

  /** Whether anyone can see the canvas. */
  get visible(): boolean {
    return !document.hidden && this.#seen.size > 0;
  }

  /** Whether the footer is on the screen. */
  get below(): boolean {
    const { footer } = this.#parts;
    return footer !== null && this.#seen.has(footer);
  }

  show(part: Part, element: HTMLElement): () => void {
    this.#parts[part] = element;
    this.#observer.observe(element);
    return () => {
      this.#observer.unobserve(element);
      this.#seen.delete(element);
      if (this.#parts[part] === element) this.#parts[part] = null;
      this.#changed();
    };
  }

  /** The view at the current scroll position, for a canvas of the given height. */
  view(height: number): View {
    const { hero, footer } = this.#parts;
    const scroll = hero ? -hero.getBoundingClientRect().top / height : 0;
    if (!footer || !this.below) return { scroll, dive: null };
    const { top, height: depth } = footer.getBoundingClientRect();
    return { scroll, dive: 1 - Math.max(0, height - top) / depth };
  }

  dispose(): void {
    this.#observer.disconnect();
    document.removeEventListener("visibilitychange", this.#changed);
    window.removeEventListener("scroll", this.#changed);
  }
}
