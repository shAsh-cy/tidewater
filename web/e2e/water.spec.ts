// The water in a real browser, on its own test page. Run it with
//   npx playwright test -c src/water/testing/playwright.config.ts
import { expect, test, type Page } from "@playwright/test";
import { BAYER, BAYER_GLSL } from "../src/water/dither";
import { holdClock, mode, open, pending, pixels, step, type TestWindow } from "./water-support";

/** The same inputs at the same times: a wake, a burst and half a second of it. */
async function play(page: Page): Promise<string> {
  await open(page);
  await step(page, 10);
  await page.evaluate(() => {
    const { water } = window as unknown as TestWindow;
    water.pointer(500, 600, 60);
    water.burst();
  });
  await step(page, 30);
  return pixels(page);
}

/** The headline is text that can be seen, selected and read out, with no canvas in front of it. */
async function expectPlainHeadline(page: Page): Promise<void> {
  const heading = page.getByRole("heading", {
    level: 1,
    name: /Does table\s*maintenance\s*lose your data\?/,
  });
  await expect(heading).toBeVisible();
  await expect(heading).toHaveCSS("color", "rgb(5, 42, 82)");
  await heading.selectText();
  expect(await page.evaluate(() => getSelection()?.toString())).toContain("lose your data?");
  await expect(page.locator("canvas")).toBeHidden();
  await expect(page.locator(".water")).toHaveCSS("background-image", /linear-gradient/);
}

test("the same inputs and time give the same pixels", async ({ page, context }) => {
  const first = await play(page);
  const again = await context.newPage();
  expect(await play(again)).toBe(first);
  await step(again, 30);
  expect(await pixels(again)).not.toBe(first);
});

test("the text of the headline stays selectable while the canvas draws it", async ({ page }) => {
  await open(page);
  await step(page, 2);
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toHaveCSS("color", "rgba(0, 0, 0, 0)");
  await heading.selectText();
  expect(await page.evaluate(() => getSelection()?.toString())).toContain("maintenance");
});

test("fifty mounts use one context and leave no frame behind", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 240 });
  const faults: string[] = [];
  page.on("console", (message) => {
    // The readback of step() brings a note about speed, which is no fault.
    if (!message.text().includes("GPU stall")) faults.push(message.text());
  });
  await page.addInitScript(() => {
    const canvases = new Set<HTMLCanvasElement>();
    const original = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, "getContext")?.value as (
      kind: string,
      options?: object,
    ) => unknown;
    HTMLCanvasElement.prototype.getContext = function count(
      this: HTMLCanvasElement,
      ...asked: Parameters<typeof original>
    ) {
      if (asked[0] === "webgl2") canvases.add(this);
      return Reflect.apply(original, this, asked);
    } as never;
    Object.assign(window, { contexts: () => canvases.size });
  });
  await open(page);
  for (let i = 0; i < 50; i += 1) {
    await page.evaluate(() => {
      (window as unknown as TestWindow).show(false);
    });
    await expect(page.locator("canvas")).toHaveCount(0);
    expect(await pending(page)).toBe(0);
    await page.evaluate(() => {
      (window as unknown as TestWindow).show(true);
    });
    await expect.poll(() => pending(page)).toBe(1);
    await step(page, 1);
  }
  expect(await page.evaluate(() => (window as unknown as { contexts: () => number }).contexts())).toBe(1);
  expect(await mode(page)).toBe("running");
  expect(faults).toEqual([]);
});

test("no frame is asked for while the tab is hidden or the water is covered", async ({ page }) => {
  await open(page);
  await step(page, 2);
  const setHidden = (hidden: boolean) =>
    page.evaluate((value) => {
      Object.defineProperty(document, "hidden", { configurable: true, value });
      document.dispatchEvent(new Event("visibilitychange"));
    }, hidden);
  await setHidden(true);
  expect(await pending(page)).toBe(0);
  await setHidden(false);
  expect(await pending(page)).toBe(1);

  await page.evaluate(() => {
    scrollTo(0, innerHeight * 1.5);
  });
  await expect.poll(() => pending(page)).toBe(0);
  await page.evaluate(() => {
    scrollTo(0, document.body.scrollHeight);
  });
  await expect.poll(() => pending(page)).toBe(1);
  await expect(page.locator(".water")).toHaveAttribute("data-view", "deep");
});

test("reduced motion shows a still sea and changes state without movement", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page);
  expect(await mode(page)).toBe("still");
  await step(page, 1);
  expect(await pending(page)).toBe(0);
  const wake = () =>
    page.evaluate(() => {
      window.dispatchEvent(new Event("scroll"));
    });
  await wake();
  const small = await pixels(page);
  await wake();
  expect(await pixels(page)).toBe(small);
  await page.evaluate(() => {
    (window as unknown as TestWindow).water.burst();
  });
  const merged = await pixels(page);
  expect(merged).not.toBe(small);
  await wake();
  expect(await pixels(page)).toBe(merged);
  expect(await pending(page)).toBe(0);
});

for (const [name, block] of [
  ["WebGL2", "context"],
  ["float buffers", "extension"],
] as const) {
  test(`without ${name} the page shows its gradient and the real headline`, async ({ page }) => {
    await page.addInitScript((what) => {
      if (what === "extension") WebGL2RenderingContext.prototype.getExtension = () => null;
      else HTMLCanvasElement.prototype.getContext = () => null;
    }, block);
    await holdClock(page);
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("data-mode", "unavailable");
    expect(await pending(page)).toBe(0);
    await expectPlainHeadline(page);
  });
}

test("a lost context falls back to the text, and the water returns when it is restored", async ({ page }) => {
  await open(page);
  await step(page, 5);
  const lose = await page.evaluateHandle(() =>
    document.querySelector("canvas")?.getContext("webgl2")?.getExtension("WEBGL_lose_context"),
  );
  await lose.evaluate((extension) => extension?.loseContext());
  await expect(page.locator("html")).toHaveAttribute("data-mode", "unavailable");
  expect(await pending(page)).toBe(0);
  await expectPlainHeadline(page);

  await lose.evaluate((extension) => extension?.restoreContext());
  await expect(page.locator("html")).toHaveAttribute("data-mode", "running");
  await step(page, 2);
  await expect(page.locator("canvas")).toBeVisible();
  const tones = await page.evaluate(() => {
    const gl = document.querySelector("canvas")?.getContext("webgl2");
    (window as unknown as TestWindow).step(1);
    const data = new Uint8Array(200 * 200 * 4);
    gl?.readPixels(0, 0, 200, 200, gl.RGBA, gl.UNSIGNED_BYTE, data);
    return new Set(new Uint32Array(data.buffer)).size;
  });
  expect(tones).toBeGreaterThan(2);
});

test("the shaders and the canvas code use the same Bayer matrix", async ({ page }) => {
  await holdClock(page);
  await page.goto("/");
  const ranks = await page.evaluate((glsl) => {
    const gl = document.createElement("canvas").getContext("webgl2");
    if (!gl) throw new Error("No WebGL2");
    gl.canvas.width = 8;
    gl.canvas.height = 8;
    gl.viewport(0, 0, 8, 8);
    const program = gl.createProgram();
    for (const [type, source] of [
      [gl.VERTEX_SHADER, "void main(){ gl_Position=vec4(vec2(gl_VertexID&1,gl_VertexID>>1)*4.-1.,0,1); }"],
      [
        gl.FRAGMENT_SHADER,
        `precision highp float; out vec4 o; ${glsl} void main(){ o=vec4(bayer(gl_FragCoord.xy)*64./255.); }`,
      ],
    ] as const) {
      const shader = gl.createShader(type);
      if (!shader) throw new Error("No shader");
      gl.shaderSource(shader, `#version 300 es\n${source}`);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    gl.useProgram(program);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    const data = new Uint8Array(8 * 8 * 4);
    gl.readPixels(0, 0, 8, 8, gl.RGBA, gl.UNSIGNED_BYTE, data);
    return Array.from({ length: 64 }, (_, i) => data[i * 4]);
  }, BAYER_GLSL);
  expect(ranks).toEqual(BAYER.map((threshold) => threshold * 64));
});
