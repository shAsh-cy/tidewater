// Every view and state the browser tests walk through: the screenshot set captures each of them,
// and the overflow test measures each of them. The ready states show the published evidence, which
// the build copies into the site. The other states answer single evidence paths differently. The
// your-report states drop the sample bundle, whose every title says it is sample data.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, type Page } from "@playwright/test";
import { fixtureText, json, openReport, sampleBundle, type Overrides, withoutWebGl } from "./support";

const evidenceDir = fileURLToPath(new URL("../../evidence/", import.meta.url));

function evidenceJson(path: string): Record<string, unknown> {
  return JSON.parse(readFileSync(`${evidenceDir}${path}`, "utf8")) as Record<string, unknown>;
}

export interface Shot {
  readonly name: string;
  readonly address: string;
  /** What the browser is like before the page opens. */
  readonly prepare?: (page: Page) => Promise<void>;
  /** Only what is on the screen is captured. The water stays behind the page and has no full-page picture. */
  readonly screenOnly?: boolean;
  readonly overrides?: Overrides;
  /** Brings the page to the state; ends when the state is on screen. */
  readonly arrange: (page: Page) => Promise<void>;
}

const NOT_JSON = { body: "{ this is not a report" };
const WRONG_SHAPE = json({ schema_version: "1.0", kind: "scenario", name: "fragment-and-heal" });

async function seeHeading(page: Page, name: string | RegExp): Promise<void> {
  await expect(page.getByRole("heading", { name })).toBeVisible();
}

async function toFrame(page: Page, frame: number): Promise<void> {
  const slider = page.getByRole("slider", { name: /Frame/ });
  await expect(slider).toBeVisible();
  await slider.fill(String(frame));
  await expect(slider).toHaveValue(String(frame));
}

function emptied(path: string, patch: Record<string, unknown>): Overrides {
  return { [path]: json({ ...evidenceJson(path), ...patch }) };
}

async function dropBundle(page: Page): Promise<void> {
  await openReport(page, "my-report.json", JSON.stringify(sampleBundle()));
  await expect(page.getByText("Showing your report:")).toBeVisible();
}

/** Brings a part of the landing page to the top of the screen. */
async function toSection(page: Page, id: string): Promise<void> {
  await page.evaluate((name) => {
    document.getElementById(name)?.scrollIntoView({ behavior: "instant" });
  }, id);
}

const MOMENTS = (evidenceJson("scenarios/tidewater-fragment-and-heal.json").frames as unknown[]).length;

async function toMoment(page: Page, frame: number): Promise<void> {
  await toSection(page, "lapse");
  const slider = page.getByRole("slider", { name: "Moment" });
  await slider.fill(String(frame));
  await expect(page.getByText(`${String(frame + 1)} of ${String(MOMENTS)}`)).toBeVisible();
}

async function toStoryEnd(page: Page, engine: string): Promise<void> {
  await toSection(page, "story");
  await page.getByRole("button", { name: engine }).click();
  await page.getByRole("list").filter({ hasText: "Compaction starts" }).getByRole("button").last().click();
}

const button = (page: Page, name: string) => page.getByRole("button", { name });

/** The landing page. Its evidence is part of the build, so it has no loading or error state. */
const LANDING_SHOTS: readonly Shot[] = [
  {
    name: "landing-hero-fragmented",
    address: "/",
    screenOnly: true,
    arrange: (page) => expect(button(page, "Compact them")).toBeVisible(),
  },
  {
    name: "landing-hero-compacted",
    address: "/",
    screenOnly: true,
    arrange: async (page) => {
      // With motion the page compacts the files itself, and a press after that breaks them up again.
      await expect(async () => {
        if (await button(page, "Compact them").isVisible()) await button(page, "Compact them").click();
        await expect(page.getByText("small files became")).toBeVisible({ timeout: 1000 });
      }).toPass();
      await page.waitForTimeout(4000);
    },
  },
  {
    name: "landing-hero-without-webgl",
    address: "/",
    screenOnly: true,
    prepare: withoutWebGl,
    arrange: async (page) => {
      await expect(page.getByText("compacted into")).toBeVisible();
      await expect(button(page, "Compact them")).toHaveCount(0);
    },
  },
  { name: "landing-lapse-fragmented", address: "/", screenOnly: true, arrange: (page) => toMoment(page, 15) },
  { name: "landing-lapse-compacted", address: "/", screenOnly: true, arrange: (page) => toMoment(page, 16) },
  {
    name: "landing-story-unsafe",
    address: "/",
    screenOnly: true,
    arrange: async (page) => {
      await toStoryEnd(page, "Does not check");
      await expect(page.getByText("Row 1842 is back")).toBeVisible();
    },
  },
  {
    name: "landing-story-safe",
    address: "/",
    screenOnly: true,
    arrange: async (page) => {
      await toStoryEnd(page, "Checks before it commits");
      await expect(page.getByText("Row 1842 stays deleted, and")).toBeVisible();
    },
  },
  {
    name: "landing-footer",
    address: "/",
    screenOnly: true,
    arrange: async (page) => {
      await page.evaluate(() => {
        window.scrollTo({ top: document.body.scrollHeight, behavior: "instant" });
      });
      await expect(page.locator(".water")).toHaveAttribute("data-view", "deep");
    },
  },
  { name: "landing-page", address: "/", arrange: (page) => seeHeading(page, "Run it on your machine") },
];

export const SHOTS: readonly Shot[] = [
  ...LANDING_SHOTS,
  {
    name: "timelapse-ready-fragmented",
    address: "/explore/#/timelapse",
    arrange: (page) => toFrame(page, 16),
  },
  { name: "timelapse-ready-healing", address: "/explore/#/timelapse", arrange: (page) => toFrame(page, 17) },
  { name: "timelapse-ready-healed", address: "/explore/#/timelapse", arrange: (page) => toFrame(page, 19) },
  {
    name: "timelapse-loading",
    address: "/explore/#/timelapse",
    overrides: { "*": "hang" },
    arrange: (page) => expect(page.getByText("Loading the scenario")).toBeVisible(),
  },
  {
    name: "timelapse-empty-no-maintenance",
    address: "/explore/#/timelapse",
    // No published scenario is without maintenance, so the state is shown with a sample one. It is
    // opened as a report, which the page labels as such. Serving it in place of a published file
    // would put a sample number under the heading and the file name of the published evidence.
    arrange: async (page) => {
      await openReport(page, "append-only.json", fixtureText("scenarios/append-only.json"));
      await expect(page.getByText("Showing your report:")).toBeVisible();
      await expect(page.getByText("No maintenance ran in this scenario")).toBeVisible();
      // With motion allowed the time-lapse plays; the capture is of its first frame, paused.
      await toFrame(page, 1);
    },
  },
  {
    name: "timelapse-empty-no-evidence",
    address: "/explore/#/timelapse",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No scenario has been generated yet")).toBeVisible(),
  },
  {
    name: "timelapse-error",
    address: "/explore/#/timelapse",
    overrides: { "scenarios/fragment-and-heal.json": WRONG_SHAPE },
    arrange: (page) => expect(page.getByText("The scenario could not be shown")).toBeVisible(),
  },
  {
    name: "timelapse-your-report",
    address: "/explore/#/timelapse",
    arrange: async (page) => {
      await dropBundle(page);
      await toFrame(page, 14);
    },
  },
  {
    name: "timelapse-your-report-rejected",
    address: "/explore/#/timelapse",
    arrange: async (page) => {
      await openReport(page, "notes.json", '{"schema_version": "0.3", "kind": "bundle"}');
      await expect(page.getByText("This report file cannot be shown")).toBeVisible();
    },
  },
  {
    name: "matrix-ready",
    address: "/explore/#/matrix",
    arrange: (page) => seeHeading(page, "Conformance matrix"),
  },
  {
    name: "matrix-playback-finding",
    address: "/explore/#/matrix",
    arrange: async (page) => {
      // The published finding is pending and has no playback, so this is shown with the sample bundle.
      await dropBundle(page);
      await page.getByRole("button", { name: /engine-b on race-the-merge/ }).click();
      await expect(page.getByText("violated at step 8 of 10")).toBeVisible();
    },
  },
  {
    name: "matrix-playback-pass",
    address: "/explore/#/matrix",
    arrange: async (page) => {
      await page.getByRole("button", { name: /tidewater on race-the-merge/ }).click();
      await expect(page.getByText("No invariant was violated in this run")).toBeVisible();
    },
  },
  {
    name: "matrix-playback-not-recorded",
    address: "/explore/#/matrix",
    arrange: async (page) => {
      // Every published cell kept its playback, so this state is shown with the sample bundle.
      await dropBundle(page);
      await page.getByRole("button", { name: /engine-c on crash-mid-rewrite/ }).click();
      await expect(page.getByText("No playback was recorded for this cell")).toBeVisible();
    },
  },
  {
    name: "matrix-playback-observed",
    address: "/explore/#/matrix",
    arrange: async (page) => {
      // No published cell is an observed one, so this detail is shown with the sample bundle.
      await dropBundle(page);
      await page.getByRole("button", { name: /engine-c on race-the-merge/ }).click();
      await expect(page.getByRole("region", { name: "race-the-merge on engine-c" })).toBeVisible();
      await expect(page.getByText("violated at step 7 of 8")).toBeVisible();
    },
  },
  {
    name: "matrix-playback-not-exercised",
    address: "/explore/#/matrix",
    arrange: async (page) => {
      await page.getByRole("button", { name: /zamboni on merge-pressure/ }).click();
      await expect(page.getByText(/so what this scenario tests did not happen/)).toBeVisible();
    },
  },
  {
    name: "matrix-loading",
    address: "/explore/#/matrix",
    overrides: { "matrix.json": "hang" },
    arrange: (page) => expect(page.getByText("Loading the conformance matrix")).toBeVisible(),
  },
  {
    name: "matrix-empty",
    address: "/explore/#/matrix",
    overrides: emptied("matrix.json", { cells: [] }),
    arrange: (page) => expect(page.getByText("The matrix has no cells")).toBeVisible(),
  },
  {
    name: "matrix-empty-no-evidence",
    address: "/explore/#/matrix",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No conformance matrix has been generated yet")).toBeVisible(),
  },
  {
    name: "matrix-error",
    address: "/explore/#/matrix",
    overrides: { "matrix.json": NOT_JSON },
    arrange: (page) => expect(page.getByText("The conformance matrix could not be shown")).toBeVisible(),
  },
  {
    name: "matrix-your-report",
    address: "/explore/#/matrix",
    arrange: async (page) => {
      await dropBundle(page);
      await seeHeading(page, "Conformance matrix");
    },
  },
  { name: "cost-ready", address: "/explore/#/cost", arrange: (page) => seeHeading(page, /What if/) },
  {
    name: "cost-loading",
    address: "/explore/#/cost",
    overrides: { "cost.json": "hang", "benchmarks.json": "hang" },
    arrange: (page) => expect(page.getByText("Loading the cost report")).toBeVisible(),
  },
  {
    name: "cost-empty",
    address: "/explore/#/cost",
    overrides: emptied("cost.json", { operations: [] }),
    arrange: (page) => expect(page.getByText("The cost file has no measured operations")).toBeVisible(),
  },
  {
    name: "cost-empty-no-evidence",
    address: "/explore/#/cost",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No cost report has been generated yet")).toBeVisible(),
  },
  {
    name: "cost-error",
    address: "/explore/#/cost",
    overrides: emptied("cost.json", { coefficients: {} }),
    arrange: (page) => expect(page.getByText("The cost report could not be shown")).toBeVisible(),
  },
  {
    name: "cost-your-report",
    address: "/explore/#/cost",
    arrange: async (page) => {
      await dropBundle(page);
      await seeHeading(page, /What if/);
    },
  },
  { name: "teeth-ready", address: "/explore/#/teeth", arrange: (page) => seeHeading(page, "Soak run") },
  {
    name: "teeth-ready-decision-open",
    address: "/explore/#/teeth",
    arrange: async (page) => {
      // The first row left undetected by decision, with its whole decision text open.
      await seeHeading(page, "Soak run");
      const decision = page.locator("details.teeth__decision-fold").first();
      await decision.locator("summary").click();
      await expect(decision.locator("p")).toBeVisible();
      await decision.scrollIntoViewIfNeeded();
    },
  },
  {
    name: "teeth-loading",
    address: "/explore/#/teeth",
    overrides: { "mutants.json": "hang", "soak.json": "hang" },
    arrange: (page) => expect(page.getByText("Loading the injected-bug table")).toBeVisible(),
  },
  {
    name: "teeth-empty",
    address: "/explore/#/teeth",
    overrides: emptied("mutants.json", { mutants: [] }),
    arrange: (page) => expect(page.getByText("No injected bug has been run")).toBeVisible(),
  },
  {
    name: "teeth-empty-no-evidence",
    address: "/explore/#/teeth",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No injected-bug table has been generated yet")).toBeVisible(),
  },
  {
    name: "teeth-error",
    address: "/explore/#/teeth",
    overrides: emptied("mutants.json", { schema_version: "2.0" }),
    arrange: (page) => expect(page.getByText("The injected-bug table could not be shown")).toBeVisible(),
  },
  {
    name: "teeth-your-report",
    address: "/explore/#/teeth",
    arrange: async (page) => {
      await dropBundle(page);
      await seeHeading(page, "Soak run");
    },
  },
];
