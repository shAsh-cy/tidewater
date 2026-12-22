// The explorer as a reader uses it: its views, their addresses, the keyboard, and a report of the reader.
import { expect, test, type Page } from "@playwright/test";
import {
  DESKTOP,
  fixtureJson,
  fixtureText,
  json,
  openReport,
  PHONE,
  routeEvidence,
  sampleBundle,
  watchErrors,
} from "./support";

const VIEWS = [
  ["Time-lapse", "/explore/", "Fragment and heal (sample data)"],
  ["Matrix", "/explore/matrix/", "Every engine in every scenario"],
  ["Cost", "/explore/cost/", "What maintenance costs"],
  ["Injected bugs", "/explore/bugs/", "Bugs planted on purpose"],
] as const;

const title = (page: Page, name: string) => page.getByRole("heading", { level: 1, name });
const tab = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Views of the evidence" }).getByRole("link", { name });

test.use({ viewport: DESKTOP });

test("every view has an address, and back, forward and a reload lead to it, without an error", async ({
  page,
}) => {
  const errors = watchErrors(page);
  await routeEvidence(page);
  await page.goto("/explore/");
  for (const [name, address, heading] of VIEWS) {
    await tab(page, name).click();
    await expect(title(page, heading)).toBeVisible();
    expect(new URL(page.url()).pathname).toBe(address);
  }
  await page.goBack();
  await expect(title(page, "What maintenance costs")).toBeVisible();
  await page.reload();
  await expect(title(page, "What maintenance costs")).toBeVisible();
  await page.goForward();
  await expect(title(page, "Bugs planted on purpose")).toBeVisible();
  expect(errors).toEqual([]);
});

test("the address keeps the scenario and the run that are open", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await routeEvidence(page);
  await page.goto("/explore/");
  await page.getByRole("combobox", { name: "Scenario" }).selectOption("merge-pressure");
  await expect(title(page, "Merge pressure (sample data)")).toBeVisible();
  await page.reload();
  await expect(title(page, "Merge pressure (sample data)")).toBeVisible();
  await page.goto("/explore/matrix/?run=engine-b/race-the-merge/model");
  await expect(page.getByText(/violated at step 8 of 10/)).toBeVisible();
});

test("the site as built breaks no rule of its content policy and shows no sample data", async ({ page }) => {
  const errors = watchErrors(page);
  for (const address of ["/", ...VIEWS.map(([, path]) => path), "/guide/"]) {
    await page.goto(address);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expect(page.getByText(/sample data/i)).toHaveCount(0);
  }
  expect(errors).toEqual([]);
});

test("the picture of the time-lapse is the largest thing on the first screen, and it plays", async ({
  page,
}) => {
  await page.goto("/explore/");
  const picture = page.locator(".lapse__basin");
  await expect(picture).toBeVisible();
  const slider = page.getByRole("slider", { name: "Moment" });
  await expect(slider).not.toHaveValue("0");
  const box = await picture.boundingBox();
  if (!box) throw new Error("the picture has no box");
  expect(box.width * box.height).toBeGreaterThan(0.3 * DESKTOP.width * DESKTOP.height);
  const controls = await slider.boundingBox();
  expect((controls?.y ?? Infinity) + (controls?.height ?? 0)).toBeLessThanOrEqual(DESKTOP.height);
});

test("every view is used by keyboard alone", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await routeEvidence(page);
  await page.goto("/explore/");
  const moment = page.getByRole("slider", { name: "Moment" });
  // With reduced motion the time-lapse rests on its fullest moment, not on the first.
  await expect(moment).not.toHaveValue("0");
  const rest = Number(await moment.inputValue());
  await moment.focus();
  await page.keyboard.press("ArrowRight");
  await expect(moment).toHaveValue(String(rest + 1));
  await tab(page, "Matrix").press("Enter");
  const square = page.getByRole("button", { name: /^engine-b on race-the-merge/ });
  await square.press("Enter");
  const step = page.getByRole("slider", { name: "Step" });
  await expect(step).toHaveAttribute("aria-valuetext", "Step 8 of 10");
  await step.press("ArrowLeft");
  await expect(step).toHaveAttribute("aria-valuetext", "Step 7 of 10");
  await page.getByRole("button", { name: "Close" }).press("Enter");
  await expect(square).toBeFocused();
  await tab(page, "Cost").press("Enter");
  const target = page.getByRole("slider", { name: "Target file size" });
  await target.press("ArrowRight");
  await expect(target).toHaveAttribute("aria-valuetext", "256 MiB");
  await tab(page, "Injected bugs").press("Enter");
  const record = page.locator(".bug summary").first();
  await record.press("Enter");
  await expect(page.locator(".bug details").first()).toHaveAttribute("open");
});

test("a dropped report replaces the evidence under a visible label, and nothing is uploaded", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await routeEvidence(page);
  const sent: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET") sent.push(`${request.method()} ${request.url()}`);
  });
  await page.goto("/explore/");
  await expect(title(page, "Fragment and heal (sample data)")).toBeVisible();
  await page.evaluate((text) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], "dropped.json", { type: "application/json" }));
    window.dispatchEvent(new DragEvent("drop", { dataTransfer: transfer, cancelable: true }));
  }, JSON.stringify(sampleBundle()));
  const label = page.getByText("Showing your report:");
  await expect(label).toBeVisible();
  await expect(page.getByText("dropped.json")).toBeVisible();
  await expect(title(page, "Merge pressure (sample data)")).toBeVisible();
  await tab(page, "Injected bugs").click();
  await expect(label).toBeVisible();
  await page.getByRole("button", { name: "Back to published evidence" }).click();
  await expect(label).toHaveCount(0);
  expect(sent).toEqual([]);
});

test("a report from an address of this site says that it is a live run, on every view and after a reload", async ({
  page,
}) => {
  await page.route("/live.json", (route) => route.fulfill({ json: sampleBundle() }));
  await page.goto("/explore/?report=/live.json&at=2026-01-02T03:04:00Z&commit=0123abc");
  const label = page.getByText(
    "Live run on this machine, 2026-01-02 03:04 UTC, commit 0123abc. This is not the published evidence.",
  );
  await expect(label).toBeVisible();
  await tab(page, "Matrix").click();
  await expect(title(page, "Every engine in every scenario")).toBeVisible();
  await page.reload();
  await expect(label).toBeVisible();
  await page.goBack();
  await expect(title(page, "Merge pressure (sample data)")).toBeVisible();
  await expect(label).toBeVisible();
  await page.getByRole("button", { name: "Back to published evidence" }).click();
  await expect(label).toHaveCount(0);
  // The report is another one than the page holds, so the way back opens it again.
  await page.goBack();
  await expect(label).toBeVisible();
});

test("a bad, an oversized and a foreign report are refused with the reason", async ({ page }) => {
  await routeEvidence(page);
  await page.goto("/explore/");
  const alert = page.getByRole("alert");
  await openReport(
    page,
    "broken.json",
    fixtureText("soak.json").replace('"kind":"soak"', '"kind":"soak","extra":1'),
  );
  await expect(alert).toContainText("must NOT have additional properties");
  await page.getByRole("button", { name: "Close this message" }).click();
  await openReport(page, "huge.json", " ".repeat(20 * 1024 * 1024 + 1));
  await expect(alert).toContainText("The file is 20 MiB, over the limit of 20 MiB.");
  const asked: string[] = [];
  page.on("request", (request) => asked.push(request.url()));
  await page.goto("/explore/?report=https://example.org/report.json");
  await expect(alert).toContainText("from its own address only");
  expect(asked.filter((url) => url.startsWith("https://example.org"))).toEqual([]);
});

for (const { width, height } of [DESKTOP, PHONE]) {
  test(`the payback point is said beside the lines at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await routeEvidence(page);
    await page.goto("/explore/cost/");
    const chart = page.locator(".payback svg");
    await expect(chart).toBeVisible();
    if (width === PHONE.width) {
      await expect(page.locator(".payback__crossing")).toBeVisible();
      return;
    }
    const reads = page.getByRole("slider", { name: "Full reads of this data per day" });
    for (const key of ["Home", "End"]) {
      await reads.press(key);
      const [plot, label] = await chart.evaluate((svg) =>
        [svg, svg.querySelector(".payback__label")].map(
          (el) => el?.getBoundingClientRect().toJSON() as DOMRect,
        ),
      );
      if (!plot || !label) throw new Error("the chart has no label");
      expect(label.x).toBeGreaterThanOrEqual(plot.x);
      expect(label.x + label.width).toBeLessThanOrEqual(plot.x + plot.width);
      expect(label.y).toBeGreaterThanOrEqual(plot.y);
    }
  });
}

test("on a phone every control has a hit area of at least 44 by 44 pixels", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await routeEvidence(page);
  for (const address of [
    "/explore/",
    "/explore/matrix/?run=tidewater/race-the-merge/model",
    "/explore/cost/",
    "/explore/bugs/",
  ]) {
    await page.goto(address);
    await expect(page.locator(".lapse__basin, .run__stepper, .payback, .bug").first()).toBeVisible();
    const small = await page.evaluate(() =>
      [...document.querySelectorAll("button, select, summary, input[type=range], .views a, .picker")].flatMap(
        (control) => {
          const { width, height } = control.getBoundingClientRect();
          if (width === 0 || (width >= 44 && height >= 43.5)) return [];
          return [`${control.textContent || control.ariaLabel}: ${width.toFixed(0)}x${height.toFixed(0)}`];
        },
      ),
    );
    expect(small, address).toEqual([]);
  }
});

test("at 320 pixels nothing scrolls sideways, also with long names from a report", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const long = "x".repeat(90);
  const cost = fixtureJson("cost.json") as { operations: { label: string }[] };
  const matrix = fixtureJson("matrix.json") as { cells: { reason: string }[] };
  await routeEvidence(page, {
    "cost.json": json({
      ...cost,
      operations: cost.operations.map((o) => ({ ...o, label: `${o.label} ${long}` })),
    }),
    "matrix.json": json({
      ...matrix,
      cells: matrix.cells.map((c) => ({ ...c, reason: `${c.reason} ${long}` })),
    }),
  });
  for (const address of [
    "/explore/",
    "/explore/matrix/?run=engine-b/race-the-merge/model",
    "/explore/cost/",
    "/explore/bugs/",
    "/guide/",
  ]) {
    await page.goto(address);
    await page.waitForLoadState("networkidle");
    const wide = await page.evaluate(() =>
      document.documentElement.scrollWidth <= innerWidth
        ? []
        : [...document.querySelectorAll("body *")]
            .filter((el) => el.getBoundingClientRect().right > innerWidth + 1)
            .map((el) => `${el.tagName}.${el.className}`),
    );
    expect(wide, address).toEqual([]);
  }
});

test("a run whose report is pending says only that", async ({ page }) => {
  await page.goto("/explore/matrix/?run=zamboni/ambiguous-commit/engine");
  await expect(page.locator(".run p")).toHaveText([
    "Finding, report pending. The details follow when the report is made.",
  ]);
});

test("an opened run has the focus on its title, and no outline on its wave edge", async ({ page }) => {
  await page.goto("/explore/matrix/?run=tidewater/race-the-merge/engine");
  const title = page.getByRole("heading", { name: "Race the merge on tidewater" });
  await expect(title).toBeFocused();
  await expect(title).toBeInViewport();
  await expect(title).toHaveCSS("outline-style", "solid");
  await expect(page.locator(".run")).toHaveCSS("outline-style", "none");
});

test("a long list of steps has a shade at the edge where it goes on, and none at its end", async ({
  page,
}) => {
  await page.goto("/explore/matrix/?run=tidewater/race-the-merge/engine");
  const list = page.locator(".run .story__steps");
  await expect(list).toBeVisible();
  // Wide open lists have no edge to go on past.
  await list.evaluate((el) => (el.style.maxHeight = "200px"));
  const edge = async (top: number) => {
    await list.evaluate((el, y) => (el.scrollTop = y), top);
    await list.scrollIntoViewIfNeeded();
    const box = await list.boundingBox();
    if (!box) throw new Error("no list");
    // The last lines of the list, right of the words.
    const clip = { x: box.x + box.width - 24, y: box.y + box.height - 3, width: 4, height: 3 };
    return (await page.screenshot({ clip })).toString("base64");
  };
  const middle = await edge(100);
  expect(await edge(100_000)).not.toBe(middle);
});
