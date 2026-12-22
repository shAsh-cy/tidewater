// Helpers for the browser tests of the water: a held clock and the pixels of the canvas.
import { expect, type Page } from "@playwright/test";
import type { Water } from "../src/water/water";

/** What the test page puts on its window. */
export interface TestWindow {
  water: Water;
  show: (shown: boolean) => void;
  /** Frames asked for and not run yet, while the test holds the clock. */
  pending: () => number;
  /** Runs frames, at 60 Hz unless told otherwise. The last one is read back so that it is finished. */
  step: (frames: number, ms?: number) => void;
}

/** Puts the test in charge of animation frames, so that time is exact. */
export async function holdClock(page: Page): Promise<void> {
  await page.addInitScript(() => {
    let queue = new Map<number, FrameRequestCallback>();
    let id = 0;
    let now = 0;
    window.requestAnimationFrame = (callback) => {
      queue.set((id += 1), callback);
      return id;
    };
    window.cancelAnimationFrame = (handle) => {
      queue.delete(handle);
    };
    Object.assign(window, {
      pending: () => queue.size,
      step: (frames: number, ms = 1000 / 60) => {
        for (let i = 0; i < frames; i += 1) {
          now += ms;
          const due = queue;
          queue = new Map();
          for (const callback of due.values()) callback(now);
        }
        const gl = document.querySelector("canvas")?.getContext("webgl2");
        gl?.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
      },
    });
  });
}

export const step = (page: Page, frames: number, ms = 1000 / 60) =>
  page.evaluate(
    ([count, each]) => {
      (window as unknown as TestWindow).step(count, each);
    },
    [frames, ms] as const,
  );

export const pending = (page: Page) => page.evaluate(() => (window as unknown as TestWindow).pending());

export const mode = (page: Page) => page.locator("html").getAttribute("data-mode");

/** Opens the page and waits until the hero has asked for its first frame. */
export async function open(page: Page, query = ""): Promise<void> {
  await holdClock(page);
  await page.goto(`/${query}`);
  await expect.poll(() => pending(page)).toBe(1);
}

/** The pixels of the canvas right after a frame, as a hash. */
export function pixels(page: Page): Promise<string> {
  return page.evaluate(async () => {
    const { step: run } = window as unknown as TestWindow;
    const gl = document.querySelector("canvas")?.getContext("webgl2");
    if (!gl) throw new Error("No canvas");
    run(1);
    const { drawingBufferWidth: width, drawingBufferHeight: height } = gl;
    const data = new Uint8Array(width * height * 4);
    gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, data);
    const digest = await crypto.subtle.digest("SHA-256", data);
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  });
}

/** Runs one frame and returns the pixels of the canvas, from the bottom row up, four bytes each. */
export async function rawPixels(page: Page): Promise<{ data: Buffer; width: number; height: number }> {
  const { text, width, height } = await page.evaluate(async () => {
    const gl = document.querySelector("canvas")?.getContext("webgl2");
    if (!gl) throw new Error("No canvas");
    (window as unknown as TestWindow).step(1);
    const [columns, rows] = [gl.drawingBufferWidth, gl.drawingBufferHeight];
    const bytes = new Uint8Array(columns * rows * 4);
    gl.readPixels(0, 0, columns, rows, gl.RGBA, gl.UNSIGNED_BYTE, bytes);
    const reader = new FileReader();
    const url = await new Promise<string>((resolve) => {
      reader.onload = () => {
        resolve(reader.result as string);
      };
      reader.readAsDataURL(new Blob([bytes]));
    });
    return { text: url.slice(url.indexOf(",") + 1), width: columns, height: rows };
  });
  return { data: Buffer.from(text, "base64"), width, height };
}

/** How many pixels of two pictures of the same size differ. */
export function difference(a: Buffer, b: Buffer): number {
  expect(a.length).toBe(b.length);
  let count = 0;
  for (let i = 0; i < a.length; i += 4) if (a.readUInt32LE(i) !== b.readUInt32LE(i)) count += 1;
  return count;
}

/** How many pixels have one of these #rrggbb colours. */
export function countColors(data: Buffer, colors: readonly string[]): number {
  const wanted = new Set(colors.map((hex) => Number.parseInt(hex.slice(1), 16)));
  let count = 0;
  for (let i = 0; i < data.length; i += 4) if (wanted.has(data.readUIntBE(i, 3))) count += 1;
  return count;
}

/** The last error of WebGL, 0 when there was none. */
export const glError = (page: Page) =>
  page.evaluate(() => document.querySelector("canvas")?.getContext("webgl2")?.getError());
