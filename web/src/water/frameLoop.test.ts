import { beforeEach, describe, expect, it, vi } from "vitest";
import { FrameLoop } from "./frameLoop";
import { fakeBrowser, type FakeBrowser } from "./testing/fakeBrowser";

let browser: FakeBrowser;
const draw = vi.fn();

beforeEach(() => {
  browser = fakeBrowser();
  draw.mockReset();
});

describe("the frame loop", () => {
  it("measures time from its second frame on", () => {
    const loop = new FrameLoop(draw);
    loop.run(true);
    browser.frame(5000);
    browser.frame(16);
    expect(draw.mock.calls).toEqual([
      [0, null],
      [0.016, 16],
    ]);
    expect(browser.pending()).toBe(1);
  });

  it("limits the step after a stall but reports the real time", () => {
    const loop = new FrameLoop(draw);
    loop.run(true);
    browser.frame();
    browser.frame(3000);
    expect(draw).toHaveBeenLastCalledWith(0.05, 3000);
  });

  it("never goes back when the clock of the browser does", () => {
    const loop = new FrameLoop(draw);
    loop.run(true);
    browser.frame(100);
    browser.frame(-40);
    expect(draw).toHaveBeenLastCalledWith(0, 0);
  });

  it("does not count a pause as time", () => {
    const loop = new FrameLoop(draw);
    loop.run(true);
    browser.frame();
    loop.stop();
    expect(browser.pending()).toBe(0);
    browser.frame(60_000);
    loop.run(true);
    browser.frame();
    expect(draw).toHaveBeenLastCalledWith(0, null);
  });

  it("asks for one frame at a time when it does not run on, however often it is told to", () => {
    const loop = new FrameLoop(draw);
    loop.run(false);
    loop.run(false);
    expect(browser.pending()).toBe(1);
    browser.frame();
    expect(browser.pending()).toBe(0);
    expect(draw.mock.calls).toEqual([[0, null]]);
  });

  it("ends when it is stopped while drawing", () => {
    const loop = new FrameLoop(() => {
      loop.stop();
    });
    loop.run(true);
    browser.frame();
    expect(browser.pending()).toBe(0);
  });
});
