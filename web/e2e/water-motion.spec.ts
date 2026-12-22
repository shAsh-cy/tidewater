// Movement over time in a real browser: ripples, frame times, lost contexts and reduced motion.
import { expect, test, type Page } from "@playwright/test";
import { WATER } from "../src/water/ramps";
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

test("no frame is asked for when the hero ends exactly at the top of the screen", async ({ page }) => {
  await open(page);
  await step(page, 2);
  await page.evaluate(() => {
    scrollTo(0, document.querySelector<HTMLElement>(".hero")?.offsetHeight ?? 0);
  });
  await expect(page.locator(".hero")).not.toBeInViewport({ ratio: 0.001 });
  await expect.poll(() => pending(page)).toBe(0);
});

test("a footer that only touches the bottom of the screen leaves the sea as it is", async ({ page }) => {
  await open(page);
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        document.querySelector("section")?.style.setProperty("display", "none");
        document.querySelector<HTMLElement>(".hero")?.style.setProperty("min-height", "0");
        const footer = document.querySelector("footer");
        const last = new IntersectionObserver(() => {
          last.disconnect();
          resolve();
        });
        if (footer) last.observe(footer);
      }),
  );
  expect((await page.locator("footer").boundingBox())?.y).toBe(600);
  await expect(page.locator(".water")).toHaveAttribute("data-view", "sea");
});

test("no frame is asked for while the page says that something covers the whole canvas", async ({ page }) => {
  await open(page);
  await step(page, 2);
  await page.evaluate(() => {
    const cover = document.body.appendChild(document.createElement("div"));
    for (const [name, value] of Object.entries({ position: "fixed", inset: "0", background: "#fff" }))
      cover.style.setProperty(name, value);
    (window as unknown as TestWindow).water.setCovered(true);
  });
  await expect.poll(() => pending(page)).toBe(0);
  await page.evaluate(() => {
    (window as unknown as TestWindow).water.setCovered(false);
  });
  expect(await pending(page)).toBe(1);
});

test("a burst right after new files looks like one a frame later", async ({ page, context }) => {
  const run = async (target: Page, late: boolean) => {
    await open(target);
    await target.evaluate((wait) => {
      const { water, step: go } = window as unknown as TestWindow;
      water.setFiles([]);
      go(4);
      if (!wait) go(1);
      water.setFiles([{ small: [1e6, 2e6, 3e6], merged: [6e6] }]);
      if (wait) go(1);
      water.burst();
      go(20);
    }, late);
    return (await rawPixels(target)).data;
  };
  expect(difference(await run(page, false), await run(await context.newPage(), true))).toBe(0);
});

test("a burst before the first frame looks like one just after it", async ({ page, context }) => {
  // The landing page bursts on load, so its files must be on the sea before anything was drawn.
  const run = async (target: Page, framesBefore: number) => {
    await open(target);
    await target.evaluate((count) => {
      const { water, step: go } = window as unknown as TestWindow;
      // The first frame takes no time, so both pages burst at time zero.
      go(count);
      water.burst();
      go(21 - count);
    }, framesBefore);
    return (await rawPixels(target)).data;
  };
  const before = await run(page, 0);
  expect(countColors(before, ["#ffa66f"])).toBeGreaterThan(300);
  expect(difference(before, await run(await context.newPage(), 1))).toBe(0);
});

test("a split right after a burst shows no merged file that had not come up yet", async ({ page }) => {
  await open(page);
  const merged = async () => countColors((await rawPixels(page)).data, ["#1769b0"]);
  await step(page, 2);
  await page.evaluate(() => {
    (window as unknown as TestWindow).water.burst();
  });
  await step(page, 5);
  expect(await merged()).toBe(0);
  await page.evaluate(() => {
    (window as unknown as TestWindow).water.split();
  });
  expect(await merged()).toBe(0);
});

for (const [where, frames] of [
  ["half way", 163],
  ["at two thirds of the way", 260],
  ["when its field is cleared", 331],
] as const) {
  test(`a ripple fades out and does not vanish from one frame to the next: ${where}`, async ({
    page,
    context,
  }) => {
    // Frames of 40 ms are 2.4 steps each. The field of the sea is cleared 800 steps after its last
    // drop: look some steps apart, around steps 400 and 630 and around the clearing.
    const run = async (target: Page, splashes: number) => {
      await open(target);
      await step(target, 1);
      await target.evaluate((count) => {
        for (let i = 0; i < count; i += 1) (window as unknown as TestWindow).water.splash(500, 520);
      }, splashes);
      for (let left: number = frames; left > 0; left -= 26) await step(target, Math.min(26, left), 40);
      const before = (await rawPixels(target)).data;
      await step(target, 9);
      return { before, after: (await rawPixels(target)).data };
    };
    const calm = await run(page, 0);
    const splashed = await run(await context.newPage(), 1);
    const [before, after] = [
      difference(calm.before, splashed.before),
      difference(calm.after, splashed.after),
    ];
    // Most of what could be seen ten steps ago can still be seen, or there was next to nothing.
    expect(before - after).toBeLessThan(before * 0.75 + 100);
  });
}

for (const presses of [
  ["split", "burst"],
  ["burst", "split"],
  ["burst", "split", "burst"],
] as const) {
  test(`before the first frame the same as just after it: ${presses.join(", ")}`, async ({
    page,
    context,
  }) => {
    const run = async (target: Page, framesBefore: number) => {
      await target.setViewportSize({ width: 390, height: 640 });
      await open(target);
      await target.evaluate(
        ([count, calls]) => {
          const { water, step: go } = window as unknown as TestWindow;
          go(count);
          for (const call of calls) water[call]();
          go(25 - count);
        },
        [framesBefore, presses] as const,
      );
      return (await rawPixels(target)).data;
    };
    const before = await run(page, 0);
    expect(difference(before, await run(await context.newPage(), 1))).toBe(0);
    expect(countColors(before, WATER.light.ramp)).toBeGreaterThan(before.length / 4 / 2);
  });
}

test("every frame shows the headline exactly once, whatever changes", async ({ page }) => {
  await page.setViewportSize({ width: 1040, height: 700 });
  await open(page);
  await page.evaluate(() => {
    document.querySelector("section")?.style.setProperty("display", "none");
    document.querySelector<HTMLElement>(".hero")?.style.setProperty("height", "640px");
  });
  /** Whether the page and the canvas show the letters, after observers and one frame have run. */
  const shown = async () => {
    await page.evaluate(
      () =>
        new Promise<void>((resolve) => {
          const last = new IntersectionObserver(() => {
            last.disconnect();
            resolve();
          });
          last.observe(document.body);
        }),
    );
    if (await page.locator("canvas").isHidden()) return ["text"];
    const { data } = await rawPixels(page);
    const letters = countColors(data, [WATER.light.ink, WATER.dark.ink]) > 1000;
    const color = await page.getByRole("heading", { level: 1 }).evaluate((h1) => getComputedStyle(h1).color);
    return [...(color === "rgba(0, 0, 0, 0)" ? [] : ["text"]), ...(letters ? ["canvas"] : [])];
  };
  const call = (change: (water: TestWindow["water"]) => void) =>
    page.evaluate(`(${change.toString()})(window.water)`);
  const footer = (display: string) =>
    page.locator("footer").evaluate((element, value) => {
      element.style.display = value;
    }, display);
  const context = await page.evaluateHandle(() =>
    document.querySelector("canvas")?.getContext("webgl2")?.getExtension("WEBGL_lose_context"),
  );

  // The footer is in the lowest 60 px, so the canvas draws the deep water.
  expect(await shown()).toEqual(["text"]);
  await footer("none");
  expect(await shown()).toEqual(["canvas"]);
  await call((water) => {
    water.setTheme("dark");
  });
  expect(await shown()).toEqual(["canvas"]);
  await call((water) => {
    water.setReducedMotion(true);
  });
  expect(await shown()).toEqual(["canvas"]);
  await footer("");
  expect(await shown()).toEqual(["text"]);
  await footer("none");
  expect(await shown()).toEqual(["canvas"]);
  await call((water) => {
    water.setReducedMotion(false);
    water.setCovered(true);
    water.setCovered(false);
  });
  expect(await shown()).toEqual(["canvas"]);
  await page.setViewportSize({ width: 900, height: 640 });
  expect(await shown()).toEqual(["canvas"]);
  await context.evaluate((extension) => extension?.loseContext());
  await expect(page.locator("html")).toHaveAttribute("data-mode", "unavailable");
  expect(await shown()).toEqual(["text"]);
  await context.evaluate((extension) => extension?.restoreContext());
  await expect(page.locator("html")).toHaveAttribute("data-mode", "running");
  expect(await shown()).toEqual(["canvas"]);
});
