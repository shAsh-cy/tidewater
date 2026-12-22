import { cleanup, render } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeBrowser, type FakeBrowser } from "./testing/fakeBrowser";
import { sampleFiles } from "./testing/files";
import { TestPage } from "./testing/TestPage";
import { Water } from "./water";

let browser: FakeBrowser;
let water: Water;

function open(reducedMotion = false) {
  water = new Water({ theme: "light", reducedMotion });
  water.setFiles(sampleFiles);
  const view = render(<TestPage water={water} />);
  const find = (selector: string) => {
    const element = view.container.querySelector<HTMLElement>(selector);
    if (!element) throw new Error(`No ${selector}`);
    return element;
  };
  const parts = {
    host: find(".water"),
    canvas: find("canvas"),
    hero: find(".hero"),
    headline: find("h1"),
    footer: find("footer"),
  };
  browser.see(parts.hero, true);
  return { ...view, ...parts };
}

const drawn = () => browser.contexts.reduce((sum, { draws }) => sum + draws, 0);
const mode = () => water.mode.getSnapshot();
const frames = (count: number, ms = 16) => {
  for (let i = 0; i < count; i += 1) browser.frame(ms);
};

beforeEach(() => {
  browser = fakeBrowser();
});

afterEach(() => {
  cleanup();
  water.dispose();
});

describe("the life of the water", () => {
  it("draws the sea and takes over the text of the headline, which stays in the page", () => {
    const { headline } = open();
    expect(mode()).toBe("running");
    expect(headline.dataset.drawn).toBeUndefined();
    browser.frame();
    expect(drawn()).toBeGreaterThan(0);
    expect(headline.dataset.drawn).toBe("");
    expect(headline.textContent).toBe("Does tablemaintenancelose your data?");
  });

  it("keeps one context and leaks nothing over 50 mounts", () => {
    water = new Water({ theme: "light", reducedMotion: false });
    const before = browser.listeners();
    let alive: number | undefined;
    for (let i = 0; i < 50; i += 1) {
      const { container, unmount } = render(<TestPage water={water} />, { wrapper: StrictMode });
      const hero = container.querySelector(".hero");
      if (hero) browser.see(hero, true);
      frames(3);
      expect(browser.pending()).toBe(1);
      unmount();
      expect(browser.pending()).toBe(0);
      expect(browser.listeners()).toBe(before);
      expect(browser.observed()).toBe(0);
      expect(mode()).toBe("unavailable");
      alive ??= browser.contexts[0]?.alive;
      expect(browser.contexts[0]?.alive).toBe(alive);
    }
    expect(browser.contexts).toHaveLength(1);
  });

  it("gives everything back when it is disposed", () => {
    const start = browser.listeners();
    open();
    frames(3);
    cleanup();
    water.dispose();
    expect(browser.contexts[0]).toMatchObject({ alive: 0, released: true });
    expect(browser.listeners()).toBe(start);
    expect(browser.pending()).toBe(0);
  });
});

describe("pausing", () => {
  it("asks for no frame while the tab is hidden", () => {
    open();
    frames(2);
    browser.hide(true);
    expect(browser.pending()).toBe(0);
    water.burst();
    water.setTheme("dark");
    window.dispatchEvent(new Event("scroll"));
    expect(browser.pending()).toBe(0);
    browser.hide(false);
    expect(browser.pending()).toBe(1);
  });

  it("asks for no frame while the hero and the footer are off the screen", () => {
    const { hero, footer, host } = open();
    frames(2);
    browser.see(hero, false);
    expect(browser.pending()).toBe(0);
    water.setFiles([]);
    expect(browser.pending()).toBe(0);
    browser.see(footer, true);
    expect(browser.pending()).toBe(1);
    expect(host.dataset.view).toBe("deep");
  });
});

describe("a still frame", () => {
  it("is all there is under reduced motion, and is drawn again only after a change", () => {
    open(true);
    expect(mode()).toBe("still");
    browser.frame();
    expect(browser.pending()).toBe(0);
    for (const change of [
      () => {
        water.burst();
      },
      () => {
        water.split();
      },
      () => {
        water.setTheme("dark");
      },
      () => window.dispatchEvent(new Event("scroll")),
    ]) {
      const before = drawn();
      change();
      browser.frame();
      expect(drawn()).toBeGreaterThan(before);
      expect(browser.pending()).toBe(0);
    }
  });

  it("follows a change of the reduced motion setting", () => {
    open();
    water.setReducedMotion(true);
    expect(mode()).toBe("still");
    water.setReducedMotion(false);
    expect(mode()).toBe("running");
  });

  it("is where a machine ends that is too slow at every cell size", () => {
    const { canvas } = open();
    const changes = vi.fn();
    water.mode.subscribe(changes);
    frames(1 + 45 * 3, 50);
    expect(mode()).toBe("still");
    expect(changes).toHaveBeenCalledTimes(1);
    frames(5);
    expect(browser.pending()).toBe(0);
    expect(canvas.hidden).toBe(false);
  });

  it("ignores the pointer", () => {
    open(true);
    frames(2);
    water.pointer(700, 700, 100);
    water.splash(700, 700);
    expect(browser.pending()).toBe(0);
  });
});

describe("a browser that cannot draw the water", () => {
  it.each([
    ["no WebGL2", { webgl2: false }],
    ["no float buffers", { floats: false }],
    ["a shader that does not compile", { compiles: false }],
  ])("shows the page without it: %s", (_, missing) => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    Object.assign(browser.support, missing);
    const { canvas, headline } = open();
    water.burst();
    frames(3);
    expect(mode()).toBe("unavailable");
    expect(canvas.hidden).toBe(true);
    expect(headline.dataset.drawn).toBeUndefined();
    expect(browser.pending()).toBe(0);
    expect(warn).toHaveBeenCalled();
  });
});

describe("a lost context", () => {
  const lose = (canvas: HTMLElement) => {
    const event = new Event("webglcontextlost", { cancelable: true });
    canvas.dispatchEvent(event);
    return event;
  };

  it("falls back to the text, and asks for the context back", () => {
    const { canvas, headline } = open();
    frames(2);
    expect(lose(canvas).defaultPrevented).toBe(true);
    expect(mode()).toBe("unavailable");
    expect(canvas.hidden).toBe(true);
    expect(headline.dataset.drawn).toBeUndefined();
    expect(browser.pending()).toBe(0);
  });

  it("goes on after it is restored, with the files in the state they were in", () => {
    const { canvas, headline } = open();
    frames(2);
    lose(canvas);
    water.burst();
    canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(mode()).toBe("running");
    frames(2);
    expect(headline.dataset.drawn).toBe("");
    expect(canvas.hidden).toBe(false);
  });

  it("stays on the fallback when the restored context cannot draw", () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const { canvas } = open();
    lose(canvas);
    const [context] = browser.contexts;
    if (context) context.compiles = false;
    canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(mode()).toBe("unavailable");
  });
});

describe("the hero", () => {
  const hearing = () => {
    const page = open();
    frames(2);
    return { ...page, pointer: vi.spyOn(water, "pointer"), splash: vi.spyOn(water, "splash") };
  };
  const move = (clientX: number) =>
    window.dispatchEvent(new MouseEvent("pointermove", { clientX, clientY: 0 }));

  it("hears of the pointer after every 14 px", () => {
    const { pointer } = hearing();
    move(100);
    move(110);
    move(120);
    expect(pointer.mock.calls).toEqual([
      [100, 0, 100],
      [120, 0, 20],
    ]);
  });

  it("splashes where the water is clicked, but not at a control", () => {
    const { hero, headline, splash } = hearing();
    const button = hero.appendChild(document.createElement("button"));
    button.click();
    expect(splash).not.toHaveBeenCalled();
    headline.click();
    expect(splash).toHaveBeenCalledTimes(1);
  });
});
