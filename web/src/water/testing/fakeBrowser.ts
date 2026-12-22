// The browser pieces the water needs and jsdom lacks, with counters for what is still in use.
import { vi } from "vitest";
import { canvasContext } from "../../testing/setup";

type Listeners = Map<string, Set<unknown>>;

/** A WebGL2 context that draws nothing. It counts objects made and not deleted, and draw calls. */
export class FakeGl {
  alive = 0;
  draws = 0;
  released = false;
  extensions = true;
  compiles = true;

  constructor(readonly canvas: HTMLCanvasElement) {
    return new Proxy(this, { get: (self, name) => self.#read(String(name)) });
  }

  #read(name: string): unknown {
    if (name in this) return this[name as keyof this];
    if (/^[A-Z][A-Z0-9_]*$/.test(name)) return name.length;
    return (...args: unknown[]) => this.#call(name, args);
  }

  #call(name: string, args: unknown[]): unknown {
    if (name.startsWith("create")) this.alive += 1;
    if (name.startsWith("delete") && args[0] !== null) this.alive -= 1;
    if (name.startsWith("draw")) this.draws += 1;
    if (name === "getProgramParameter") return this.compiles;
    if (name === "getExtension") return this.#extension();
    return name.startsWith("create") ? {} : 0;
  }

  #extension(): unknown {
    if (!this.extensions) return null;
    return {
      loseContext: () => {
        this.released = true;
        this.alive = 0;
      },
    };
  }
}

/** Counts the listeners on a target through its own add and remove functions. */
function countListeners(target: EventTarget): () => number {
  const listeners: Listeners = new Map();
  const of = (type: string) => listeners.get(type) ?? listeners.set(type, new Set()).get(type);
  const add = target.addEventListener.bind(target);
  const remove = target.removeEventListener.bind(target);
  vi.spyOn(target, "addEventListener").mockImplementation((type, listener, options) => {
    of(type)?.add(listener);
    add(type, listener, options);
  });
  vi.spyOn(target, "removeEventListener").mockImplementation((type, listener) => {
    of(type)?.delete(listener);
    remove(type, listener);
  });
  return () => [...listeners.values()].reduce((sum, set) => sum + set.size, 0);
}

/** An observer whose test decides what it reports. */
class Observer {
  static readonly all = new Set<Observer>();
  readonly seen = new Set<Element>();

  constructor(readonly report: (entries: { target: Element; intersectionRatio: number }[]) => void) {
    Observer.all.add(this);
  }

  observe(element: Element): void {
    this.seen.add(element);
  }

  unobserve(element: Element): void {
    this.seen.delete(element);
  }

  disconnect(): void {
    this.seen.clear();
  }
}

export interface FakeBrowser {
  readonly contexts: FakeGl[];
  /** What the next context can do. */
  readonly support: { webgl2: boolean; floats: boolean; compiles: boolean };
  /** What tells of a new pixel ratio, by a change event. */
  readonly screen: EventTarget;
  /** Listeners on the window, the document, its fonts and the screen. */
  readonly listeners: () => number;
  readonly observed: () => number;
  /** Animation frames asked for and not yet run or cancelled. */
  readonly pending: () => number;
  /** Runs the pending frames some ms later. */
  readonly frame: (ms?: number) => void;
  readonly see: (element: Element, visible: boolean) => void;
  readonly hide: (hidden: boolean) => void;
}

function fakeFrames(): Pick<FakeBrowser, "pending" | "frame"> {
  const queue = new Map<number, FrameRequestCallback>();
  let id = 0;
  let now = 0;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    queue.set((id += 1), callback);
    return id;
  });
  vi.stubGlobal("cancelAnimationFrame", (handle: number) => queue.delete(handle));
  return {
    pending: () => queue.size,
    frame: (ms = 16) => {
      now += ms;
      const due = [...queue.values()];
      queue.clear();
      for (const callback of due) callback(now);
    },
  };
}

function fakeContexts(support: FakeBrowser["support"]): FakeGl[] {
  const contexts: FakeGl[] = [];
  const byCanvas = new WeakMap<HTMLCanvasElement, FakeGl>();
  HTMLCanvasElement.prototype.getContext = function getContext(this: HTMLCanvasElement, kind: string) {
    if (kind !== "webgl2") {
      const measureText = () => ({ fontBoundingBoxAscent: 8, fontBoundingBoxDescent: 2 });
      return { ...canvasContext, scale: vi.fn(), fillText: vi.fn(), measureText };
    }
    if (!support.webgl2) return null;
    const known = byCanvas.get(this);
    if (known) return known;
    const context = new FakeGl(this);
    context.extensions = support.floats;
    context.compiles = support.compiles;
    byCanvas.set(this, context);
    contexts.push(context);
    return context;
  } as never;
  return contexts;
}

/** Call it before each test. Every element is laid out as 1366 by 768. */
export function fakeBrowser(): FakeBrowser {
  vi.restoreAllMocks();
  Observer.all.clear();
  vi.stubGlobal("ResizeObserver", Observer);
  vi.stubGlobal("IntersectionObserver", Observer);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1366);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(768);
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  Object.defineProperty(document, "fonts", { configurable: true, value: new EventTarget() });
  const screen = new EventTarget();
  vi.stubGlobal("matchMedia", () => screen);
  const counts = [window, document, document.fonts, screen].map(countListeners);
  const support = { webgl2: true, floats: true, compiles: true };
  return {
    ...fakeFrames(),
    contexts: fakeContexts(support),
    support,
    screen,
    listeners: () => counts.reduce((sum, count) => sum + count(), 0),
    observed: () => [...Observer.all].reduce((sum, { seen }) => sum + seen.size, 0),
    see: (target, visible) => {
      for (const observer of Observer.all)
        if (observer.seen.has(target)) observer.report([{ target, intersectionRatio: visible ? 1 : 0 }]);
    },
    hide: (value) => {
      hidden.mockReturnValue(value);
      document.dispatchEvent(new Event("visibilitychange"));
    },
  };
}
