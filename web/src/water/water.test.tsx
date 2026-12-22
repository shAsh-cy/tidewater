import { cleanup, render } from "@testing-library/react";
import { Profiler, StrictMode } from "react";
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

  it("stays off when it is used or disposed again after dispose, even before the page is gone", () => {
    const start = browser.listeners();
    const { headline } = open();
    frames(3);
    water.dispose();
    const before = drawn();
    water.dispose();
    water.burst();
    water.split();
    water.setTheme("dark");
    water.setFiles([]);
    water.setReducedMotion(true);
    water.pointer(700, 700, 100);
    water.splash(700, 700);
    expect(browser.pending()).toBe(0);
    cleanup();
    frames(3);
    expect(drawn()).toBe(before);
    expect(mode()).toBe("unavailable");
    expect(headline.dataset.drawn).toBeUndefined();
    expect(browser.contexts[0]?.alive).toBe(0);
    expect(browser.listeners()).toBe(start);
    expect(browser.observed()).toBe(0);
    expect(browser.pending()).toBe(0);
  });

  it("runs, bursts and splits without a single React commit", () => {
    water = new Water({ theme: "light", reducedMotion: false });
    water.setFiles(sampleFiles);
    const commit = vi.fn();
    const { container } = render(
      <Profiler id="page" onRender={commit}>
        <TestPage water={water} />
      </Profiler>,
    );
    const hero = container.querySelector(".hero");
    if (hero) browser.see(hero, true);
    expect(commit).toHaveBeenCalledTimes(1);
    frames(20);
    water.burst();
    frames(20);
    water.split();
    frames(20);
    expect(drawn()).toBeGreaterThan(60);
    expect(commit).toHaveBeenCalledTimes(1);
  });

  it("asks for one frame however often a burst and a split are pressed", () => {
    open();
    frames(2);
    for (let i = 0; i < 1000; i += 1) {
      water.burst();
      water.split();
    }
    expect(browser.pending()).toBe(1);
    frames(300);
    expect(browser.pending()).toBe(1);
    expect(mode()).toBe("running");
  });
});

describe("the work of a frame", () => {
  const drawsOfOneFrame = () => {
    const before = drawn();
    frames(1);
    return drawn() - before;
  };

  it("is five draw calls on a calm sea: sea, sky, two sides of the files, headline", () => {
    open();
    frames(2);
    expect(drawsOfOneFrame()).toBe(5);
  });

  it("steps a ripple field only until its last drop has faded", () => {
    open();
    frames(2);
    water.pointer(700, 700, 100);
    frames(3);
    expect(drawsOfOneFrame()).toBeGreaterThan(5);
    frames(1000, 17);
    expect(drawsOfOneFrame()).toBe(5);
  });

  it("is one draw call below the surface", () => {
    const { hero, footer } = open();
    browser.see(hero, false);
    browser.see(footer, true);
    frames(2);
    expect(drawsOfOneFrame()).toBe(1);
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

describe("a covered canvas", () => {
  it("asks for no frame until it is uncovered, and then runs on", () => {
    open();
    frames(2);
    water.setCovered(true);
    expect(browser.pending()).toBe(0);
    water.setTheme("dark");
    water.burst();
    window.dispatchEvent(new Event("scroll"));
    water.pointer(700, 700, 100);
    expect(browser.pending()).toBe(0);
    const before = drawn();
    water.setCovered(false);
    frames(1);
    expect(drawn()).toBeGreaterThan(before);
    expect(browser.pending()).toBe(1);
    expect(mode()).toBe("running");
  });

  it("gets one frame in still mode when it is uncovered", () => {
    open(true);
    frames(2);
    water.setCovered(true);
    water.burst();
    expect(browser.pending()).toBe(0);
    water.setCovered(false);
    expect(browser.pending()).toBe(1);
    frames(1);
    expect(browser.pending()).toBe(0);
  });
});

describe("a covered canvas and everything else that pauses", () => {
  it("runs only when it is uncovered, the tab is shown and the hero is on the screen", () => {
    const { hero } = open();
    frames(2);
    const wanted = { covered: false, hidden: false, away: false };
    const set = {
      covered: (value: boolean) => {
        water.setCovered(value);
      },
      hidden: (value: boolean) => {
        browser.hide(value);
      },
      away: (value: boolean) => {
        browser.see(hero, !value);
      },
    };
    // A walk through all eight states, more than once and in both directions.
    const walk = ["covered", "hidden", "covered", "away", "covered", "hidden", "covered", "away"] as const;
    for (const name of [...walk, ...walk.toReversed(), ...walk]) {
      wanted[name] = !wanted[name];
      set[name](wanted[name]);
      window.dispatchEvent(new Event("scroll"));
      const paused = Object.values(wanted).some(Boolean);
      expect(browser.pending()).toBe(paused ? 0 : 1);
      frames(1);
      expect(browser.pending()).toBe(paused ? 0 : 1);
    }
  });

  it("survives a lost context and a new theme, and draws after that", () => {
    const { canvas, headline, host } = open();
    frames(2);
    water.setCovered(true);
    canvas.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    expect(mode()).toBe("unavailable");
    expect(headline.dataset.drawn).toBeUndefined();
    water.setTheme("dark");
    canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(mode()).toBe("running");
    expect(browser.pending()).toBe(0);
    expect(host.style.getPropertyValue("--water-ink")).toBe("#eaf7ff");
    water.setCovered(false);
    frames(1);
    expect(headline.dataset.drawn).toBe("");
    expect(browser.pending()).toBe(1);
  });

  it("does not count the time under the cover as slow frames", () => {
    open();
    frames(2);
    for (let i = 0; i < 200; i += 1) {
      water.setCovered(true);
      browser.frame(60_000);
      water.setCovered(false);
      frames(1);
    }
    expect(mode()).toBe("running");
  });
});

describe("the text of the headline", () => {
  it("is shown by the page in every frame in which the canvas does not draw it", () => {
    const { footer, headline } = open();
    frames(2);
    expect(headline.dataset.drawn).toBe("");
    browser.see(footer, true);
    frames(1);
    expect(headline.dataset.drawn).toBeUndefined();
    browser.see(footer, false);
    frames(1);
    expect(headline.dataset.drawn).toBe("");
  });

  it("is shown by the page when a line of it is too wide and wraps", () => {
    const { headline } = open();
    headline.style.fontSize = "30px";
    const line = headline.children[2] as HTMLElement;
    const height = vi.spyOn(line, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 300, 60));
    water.setFiles(sampleFiles);
    frames(1);
    expect(headline.dataset.drawn).toBeUndefined();
    height.mockReturnValue(new DOMRect(0, 0, 300, 30));
    water.setFiles(sampleFiles);
    frames(1);
    expect(headline.dataset.drawn).toBe("");
  });
});

describe("a new pixel ratio", () => {
  it("is seen by a running sea without any event", () => {
    const { canvas } = open();
    frames(2);
    const width = Number(canvas.getAttribute("width"));
    vi.stubGlobal("devicePixelRatio", 2);
    frames(1);
    expect(Number(canvas.getAttribute("width"))).toBe(width * 2);
    vi.stubGlobal("devicePixelRatio", 1);
  });

  it.each([false, true])("gets a canvas of that size, reduced motion %s", (reducedMotion) => {
    const { canvas } = open(reducedMotion);
    frames(2);
    const width = canvas.getAttribute("width");
    for (const ratio of [2, 1.5]) {
      vi.stubGlobal("devicePixelRatio", ratio);
      browser.screen.dispatchEvent(new Event("change"));
      expect(browser.pending()).toBe(1);
      frames(1);
      expect(Number(canvas.getAttribute("width"))).toBe(Number(width) * ratio);
    }
    vi.stubGlobal("devicePixelRatio", 1);
  });
});

describe("time away from the page", () => {
  it("does not count as slow frames, however often the tab is hidden for an hour", () => {
    open();
    frames(2);
    for (let i = 0; i < 200; i += 1) {
      browser.hide(true);
      browser.frame(3_600_000);
      browser.hide(false);
      browser.frame(16);
    }
    expect(mode()).toBe("running");
    expect(browser.pending()).toBe(1);
  });
});

describe("a still frame", () => {
  it("of a slow machine is drawn once after each change, and not while the tab is hidden", () => {
    const { host } = open();
    frames(1 + 45 * 3, 50);
    expect(mode()).toBe("still");
    frames(3);
    const changes: (() => void)[] = [
      () => {
        water.burst();
      },
      () => {
        water.setFiles([]);
      },
      () => {
        water.setTheme("dark");
      },
      () => {
        browser.see(host, true); // the resize observer
      },
      () => document.fonts.dispatchEvent(new Event("loadingdone")),
    ];
    for (const change of changes) {
      const before = drawn();
      change();
      expect(browser.pending()).toBe(1);
      browser.frame();
      expect(drawn()).toBeGreaterThan(before);
      expect(browser.pending()).toBe(0);
    }
    browser.hide(true);
    for (const change of changes) change();
    expect(browser.pending()).toBe(0);
    browser.hide(false);
    expect(browser.pending()).toBe(1);
  });

  it("is not animated again by turning reduced motion on and off", () => {
    open();
    frames(1 + 45 * 3, 50);
    water.setReducedMotion(true);
    water.setReducedMotion(false);
    expect(mode()).toBe("still");
    frames(2);
    expect(browser.pending()).toBe(0);
  });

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

  it("can be lost and restored again and again, also in a burst and while nothing is mounted", () => {
    const page = open();
    frames(2);
    for (let i = 0; i < 3; i += 1) {
      water.burst();
      frames(5);
      lose(page.canvas);
      lose(page.canvas);
      expect(mode()).toBe("unavailable");
      page.canvas.dispatchEvent(new Event("webglcontextrestored"));
      expect(mode()).toBe("running");
      water.split();
      frames(5);
    }
    page.unmount();
    lose(page.canvas);
    page.canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(mode()).toBe("unavailable");
    expect(browser.pending()).toBe(0);
    const { container } = render(<TestPage water={water} />);
    const hero = container.querySelector(".hero");
    if (hero) browser.see(hero, true);
    expect(mode()).toBe("running");
    expect(browser.pending()).toBe(1);
    expect(browser.contexts).toHaveLength(1);
  });

  it("stays on the fallback when the restored context cannot draw", () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const { canvas } = open();
    lose(canvas);
    const [context] = browser.contexts;
    if (context) context.compiles = false;
    canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(mode()).toBe("unavailable");
    expect(browser.pending()).toBe(0);
    if (context) context.compiles = true;
    canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(mode()).toBe("running");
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
