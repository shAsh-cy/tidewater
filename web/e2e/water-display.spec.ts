// What the water looks like on real screens: sizes, pixel ratios, themes, and any set of files.
import { expect, test, type Page } from "@playwright/test";
import { EDGE, edgeCell } from "../src/water/dither";
import type { FileGroup } from "../src/water/files";
import { rgb, WATER } from "../src/water/ramps";
import {
  countColors,
  difference,
  glError,
  holdClock,
  open,
  pending,
  rawPixels,
  step,
  type TestWindow,
} from "./water-support";

const SCREENS = [
  { width: 1366, height: 768 },
  { width: 820, height: 1180 },
  { width: 390, height: 844 },
];

for (const theme of ["light", "dark"] as const) {
  for (const viewport of SCREENS) {
    test(`the canvas draws the headline over its text: ${theme}, ${viewport.width} wide`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      await open(page, theme === "dark" ? "?dark" : "");
      await step(page, 2);
      const { data, width, height } = await rawPixels(page);
      expect({ width, height }).toEqual(viewport);

      // The ink is in no ramp, so its pixels are the letters.
      const ink = Buffer.from(rgb(WATER[theme].ink)).readUIntBE(0, 3);
      const [columns, rows]: [number[], number[]] = [[], []];
      const tones = new Set<number>();
      for (let i = 0; i < width * height; i += 1) {
        const color = data.readUIntBE(i * 4, 3);
        tones.add(color);
        if (color !== ink) continue;
        columns.push(i % width);
        rows.push(height - 1 - Math.floor(i / width));
      }
      expect(tones.size).toBeGreaterThan(5);
      const text = await page.getByRole("heading", { level: 1 }).boundingBox();
      if (!text) throw new Error("No headline");
      const size = text.height / 3;
      const near = (value: number, edge: number, room: number) => {
        expect(Math.abs(value - edge)).toBeLessThan(room);
      };
      near(Math.min(...new Set(columns)), text.x, size * 0.15);
      near(Math.max(...new Set(columns)), text.x + text.width, size * 0.15);
      near(Math.min(...new Set(rows)), text.y, size * 0.3);
      near(Math.max(...new Set(rows)), text.y + text.height, size * 0.3);
      expect(await glError(page)).toBe(0);
    });
  }
}

for (const ratio of [1.25, 1.5]) {
  test(`all cells are three device pixels wide at a pixel ratio of ${ratio}`, async ({ browser }) => {
    const context = await browser.newContext({
      viewport: { width: 1040, height: 600 },
      deviceScaleFactor: ratio,
    });
    const page = await context.newPage();
    await open(page);
    await step(page, 2);
    const { data, width, height } = await rawPixels(page);
    expect([width, height]).toEqual([1040 * ratio, 600 * ratio]);
    let changes = 0;
    // The lowest rows are open sea, without letters or boxes.
    for (let row = 0; row < 30; row += 1) {
      for (let x = 1; x < width; x += 1) {
        const at = (row * width + x) * 4;
        if (data.readUInt32LE(at) === data.readUInt32LE(at - 4)) continue;
        changes += 1;
        expect(x % 3).toBe(0);
      }
    }
    expect(changes).toBeGreaterThan(1000);
    await context.close();
  });
}

test("the canvas takes no click and is nothing to a screen reader", async ({ page }) => {
  await open(page);
  await step(page, 1);
  const hit = (x: number, y: number) =>
    page.evaluate(([left, top]) => document.elementFromPoint(left, top)?.tagName, [x, y] as const);
  expect(await hit(900, 500)).toBe("DIV");
  const line = await page.getByText("maintenance").boundingBox();
  expect(await hit((line?.x ?? 0) + 20, (line?.y ?? 0) + 20)).toBe("SPAN");
  await expect(page.locator("body")).toMatchAriaSnapshot(`
    - heading "Does table maintenance lose your data?" [level=1]
    - text: Covers the water
    - contentinfo: Under the water
  `);
});

test("the text of the headline can be read in forced colors", async ({ browser }) => {
  const context = await browser.newContext({ forcedColors: "active" });
  const page = await context.newPage();
  await open(page);
  await step(page, 2);
  const [text, system] = await page.evaluate(() => {
    const probe = document.body.appendChild(document.createElement("p"));
    probe.className = "probe";
    const heading = document.querySelector("h1");
    return [heading && getComputedStyle(heading).color, getComputedStyle(probe).color];
  });
  expect(text).toBe(system);
  expect(text).not.toContain("rgba");
  await context.close();
});

test("the edge between sections is an image of the edge cells", async ({ page }) => {
  await holdClock(page);
  await page.goto("/");
  const filled = await page.evaluate(async () => {
    const mask = document.documentElement.style.getPropertyValue("--water-edge");
    const image = new Image();
    image.src = mask.slice(mask.indexOf("data:"), mask.lastIndexOf(")")).replace(/"$/, "");
    await image.decode();
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [image.width, image.height];
    const context = canvas.getContext("2d");
    context?.drawImage(image, 0, 0);
    const data = context?.getImageData(0, 0, image.width, image.height).data ?? [];
    return Array.from({ length: image.width * image.height }, (_, i) => data[i * 4 + 3] === 255);
  });
  expect(filled).toEqual(
    Array.from({ length: EDGE.columns * EDGE.rows }, (_, i) =>
      edgeCell(i % EDGE.columns, Math.floor(i / EDGE.columns)),
    ),
  );
});

const many = Array.from({ length: 300 }, (_, i) => 1000 + i);
const FILES: Readonly<Record<string, readonly FileGroup[]>> = {
  "no file": [],
  "a partition without files": [{ small: [], merged: [] }],
  "one empty file": [{ small: [0], merged: [0] }],
  "one byte next to a petabyte": [{ small: [1, 1e15], merged: [1e15] }],
  "three hundred files in each of ten partitions": Array.from({ length: 10 }, () => ({
    small: many,
    merged: [many.reduce((a, b) => a + b)],
  })),
};

for (const [name, files] of Object.entries(FILES)) {
  test(`draws without a fault through a burst and a split: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 640 });
    await open(page);
    await step(page, 2);
    await page.evaluate((groups) => {
      const { water, step: run } = window as unknown as TestWindow;
      // In the middle of a burst of other files.
      water.burst();
      run(20);
      water.setFiles(groups);
      run(20);
      water.split();
      run(20);
      water.burst();
      run(20);
    }, files);
    const { data } = await rawPixels(page);
    expect(await glError(page)).toBe(0);
    // Sea and sky are drawn in the colours of the ramp.
    expect(countColors(data, WATER.light.ramp)).toBeGreaterThan(data.length / 4 / 2);
    expect(await pending(page)).toBe(1);
  });
}

test("a new pixel ratio, as on a second monitor, gets a canvas of that size", async ({ page, context }) => {
  await open(page);
  await step(page, 2);
  const session = await context.newCDPSession(page);
  const metrics = { width: 1040, height: 600, mobile: false };
  await session.send("Emulation.setDeviceMetricsOverride", { ...metrics, deviceScaleFactor: 2 });
  await expect.poll(() => page.evaluate(() => devicePixelRatio)).toBe(2);
  await expect
    .poll(async () => {
      await step(page, 1);
      return page.evaluate(() => document.querySelector("canvas")?.width);
    })
    .toBe(2080);
});

test("a headline that has gone leaves no reflection in the sea", async ({ page, context }) => {
  // On one page the headline is taken away after it was drawn, on the other one before.
  const run = async (target: Page, framesBefore: number) => {
    await open(target);
    await step(target, framesBefore);
    await target.evaluate(() => {
      const headline = document.querySelector("h1");
      if (headline) (window as unknown as TestWindow).water.showHeadline(headline)();
    });
    await step(target, 5 - framesBefore);
    return (await rawPixels(target)).data;
  };
  const gone = await run(page, 3);
  const never = await run(await context.newPage(), 0);
  expect(difference(gone, never)).toBe(0);
});

test("the headline can be seen while the footer is on the screen too", async ({ page }) => {
  await page.setViewportSize({ width: 1040, height: 1300 });
  await open(page);
  await page.evaluate(() => {
    document.querySelector("section")?.style.setProperty("display", "none");
    document.querySelector<HTMLElement>(".hero")?.style.setProperty("height", "640px");
  });
  await expect(page.getByRole("contentinfo")).toBeInViewport();
  // An observer made now reports after the one of the water, which then knows of the footer.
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
  await step(page, 2);
  const asText = await page.getByRole("heading", { level: 1 }).evaluate((h1) => getComputedStyle(h1).color);
  const { data } = await rawPixels(page);
  const letters = countColors(data, [WATER.light.ink]);
  // Either the page shows the text or the canvas draws it.
  expect(asText !== "rgba(0, 0, 0, 0)" || letters > 1000).toBe(true);
});
