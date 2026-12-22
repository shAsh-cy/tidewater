// Movement over time in a real browser: ripples, frame times, lost contexts and reduced motion.
import { expect, test, type Page } from "@playwright/test";
import {
  countColors,
  difference,
  glError,
  mode,
  open,
  pending,
  pixels,
  rawPixels,
  step,
  type TestWindow,
} from "./water-support";

/** Side of a dither cell, from the places where the lowest row of the sea changes colour. */
async function cellSize(page: Page): Promise<number> {
  const { data, width } = await rawPixels(page);
  const steps = [4, 3, 2, 1];
  const changes = Array.from({ length: width - 1 }, (_, i) => i + 1).filter(
    (x) => data.readUInt32LE(x * 4) !== data.readUInt32LE(x * 4 - 4),
  );
  expect(changes.length).toBeGreaterThan(20);
  return steps.find((side) => changes.every((x) => x % side === 0)) ?? 0;
}

test("slow frames make the cells 3 and 4 px wide and then end the motion", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  await open(page);
  await step(page, 1);
  expect(await cellSize(page)).toBe(2);
  await step(page, 45, 50);
  expect(await cellSize(page)).toBe(3);
  await step(page, 45, 50);
  expect(await cellSize(page)).toBe(4);
  expect(await mode(page)).toBe("running");
  await step(page, 45, 50);
  expect(await mode(page)).toBe("still");
  await step(page, 1);
  expect(await pending(page)).toBe(0);

  await page.evaluate(() => {
    window.dispatchEvent(new Event("scroll"));
  });
  const calm = await pixels(page);
  await page.evaluate(() => {
    (window as unknown as TestWindow).water.setTheme("dark");
  });
  expect(await pixels(page)).not.toBe(calm);
  expect(await pending(page)).toBe(0);
});

test("a storm of splashes on one spot stays finite and leaves no trace", async ({ page, context }) => {
  // Two pages run the same time, and only one of them is splashed. Frames of 40 ms move the ripples
  // on by more than two steps each and are still fast enough to keep the motion.
  const run = async (target: Page, splashes: number) => {
    await target.setViewportSize({ width: 320, height: 240 });
    await open(target);
    await step(target, 1);
    for (let i = 0; i < 8; i += 1) {
      await target.evaluate((count) => {
        const { water, step: go } = window as unknown as TestWindow;
        for (let k = 0; k < count; k += 1) water.splash(160, 200);
        go(40, 40);
      }, splashes);
    }
    const during = await rawPixels(target);
    for (let i = 0; i < 5; i += 1) await step(target, 40, 40);
    const fading = await rawPixels(target);
    for (let i = 0; i < 3; i += 1) await step(target, 40, 40);
    const after = await rawPixels(target);
    expect(await mode(target)).toBe("running");
    expect(await glError(target)).toBe(0);
    return { during: during.data, fading: fading.data, after: after.data };
  };
  const calm = await run(page, 0);
  const stormy = await run(await context.newPage(), 40);
  const changed = difference(calm.during, stormy.during);
  expect(changed).toBeGreaterThan(1000);
  expect(difference(calm.fading, stormy.fading)).toBeLessThan(changed / 3);
  expect(difference(calm.after, stormy.after)).toBe(0);
});

test("reduced motion switched on during a burst ends it at once in its last state", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  await open(page);
  await step(page, 2);
  await page.evaluate(() => {
    const { water, step: run } = window as unknown as TestWindow;
    water.burst();
    run(12);
    water.setReducedMotion(true);
  });
  const { data } = await rawPixels(page);
  expect(await mode(page)).toBe("still");
  expect(await pending(page)).toBe(0);
  // No small file is left and the merged ones are there.
  expect(countColors(data, ["#ffa66f", "#b8431a"])).toBe(0);
  expect(countColors(data, ["#1769b0"])).toBeGreaterThan(300);
  await page.evaluate(() => {
    (window as unknown as TestWindow).water.setReducedMotion(false);
  });
  expect(await pending(page)).toBe(1);
});

test("a context lost twice, once in a burst and once off the page, comes back each time", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 640 });
  await open(page);
  await step(page, 2);
  const handle = await page.evaluateHandle(() => {
    const canvas = document.querySelector("canvas");
    return { canvas, extension: canvas?.getContext("webgl2")?.getExtension("WEBGL_lose_context") };
  });
  const change = (what: "loseContext" | "restoreContext") =>
    handle.evaluate(
      ({ canvas, extension }, name) =>
        new Promise<void>((resolve) => {
          const event = name === "loseContext" ? "webglcontextlost" : "webglcontextrestored";
          canvas?.addEventListener(
            event,
            () => {
              resolve();
            },
            { once: true },
          );
          extension?.[name]();
        }),
      what,
    );
  await page.evaluate(() => {
    const { water, step: run } = window as unknown as TestWindow;
    water.burst();
    run(10);
  });
  await change("loseContext");
  expect(await mode(page)).toBe("unavailable");
  await change("restoreContext");
  await expect.poll(() => pending(page)).toBe(1);
  expect(countColors((await rawPixels(page)).data, ["#1769b0"])).toBeGreaterThan(300);

  await page.evaluate(() => {
    (window as unknown as TestWindow).show(false);
  });
  await expect(page.locator("canvas")).toHaveCount(0);
  await change("loseContext");
  await change("restoreContext");
  expect(await pending(page)).toBe(0);
  await page.evaluate(() => {
    (window as unknown as TestWindow).show(true);
  });
  await expect.poll(() => pending(page)).toBe(1);
  expect(countColors((await rawPixels(page)).data, ["#1769b0"])).toBeGreaterThan(300);
  expect(await mode(page)).toBe("running");
  expect(await glError(page)).toBe(0);
});
