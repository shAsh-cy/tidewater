// Every view and state the browser tests walk through: the screenshot set captures each of them,
// and the overflow test measures each of them. The ready states show the published evidence, which
// the build copies into the site. The other states answer single evidence paths differently. The
// your-report states drop the sample bundle, whose every title says it is sample data.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, type Page } from "@playwright/test";
import {
  fixtureText,
  json,
  openReport,
  sampleBundle,
  serveLive,
  type Overrides,
  withoutWebGl,
} from "./support";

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

async function toMoment(page: Page, frame: number, of = MOMENTS): Promise<void> {
  const slider = page.getByRole("slider", { name: "Moment" });
  await slider.fill(String(frame));
  await expect(page.getByText(`${String(frame + 1)} of ${String(of)}`)).toBeVisible();
}

async function toLandingMoment(page: Page, frame: number): Promise<void> {
  await toSection(page, "lapse");
  await toMoment(page, frame);
}

/** Opens a run of the matrix by its square. */
async function toRun(page: Page, run: string): Promise<void> {
  await page.getByRole("button", { name: new RegExp(`^${run}`) }).click();
  await expect(page.locator(".run")).toBeVisible();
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
  {
    name: "landing-lapse-fragmented",
    address: "/",
    screenOnly: true,
    arrange: (page) => toLandingMoment(page, 15),
  },
  {
    name: "landing-lapse-compacted",
    address: "/",
    screenOnly: true,
    arrange: (page) => toLandingMoment(page, 16),
  },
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
  {
    name: "landing-page",
    address: "/",
    // The basins and the water are drawn only while they can be seen, so the page is read once first.
    arrange: async (page) => {
      await toLandingMoment(page, 15);
      await seeHeading(page, "Run it on your machine");
    },
  },
];

/** A view of the explorer. */
const explorer = (view: string) => `/explore/${view}`;
const see = (words: string | RegExp) => (page: Page) => expect(page.getByText(words)).toBeVisible();

const LAPSE_SHOTS: readonly Shot[] = [
  { name: "timelapse-ready-fragmented", address: explorer(""), arrange: (page) => toMoment(page, 15) },
  { name: "timelapse-ready-healing", address: explorer(""), arrange: (page) => toMoment(page, 16) },
  { name: "timelapse-ready-healed", address: explorer(""), arrange: (page) => toMoment(page, 18) },
  {
    name: "timelapse-loading",
    address: explorer(""),
    overrides: { "*": "hang" },
    arrange: see("Loading the scenario"),
  },
  {
    name: "timelapse-empty-no-maintenance",
    address: explorer(""),
    // No published scenario is without maintenance, so the state is shown with a sample one. It is
    // opened as a report, which the page labels as such. Serving it in place of a published file
    // would put a sample number under the heading and the file name of the published evidence.
    arrange: async (page) => {
      await openReport(page, "append-only.json", fixtureText("scenarios/append-only.json"));
      await see("Showing your report:")(page);
      await see("No maintenance ran in this scenario.")(page);
      // With motion allowed the time-lapse plays; the capture is of its first moment, paused.
      await page.getByRole("slider", { name: "Moment" }).fill("0");
    },
  },
  {
    name: "timelapse-empty-no-evidence",
    address: explorer(""),
    overrides: { "*": "missing" },
    arrange: see("No scenario has been generated yet"),
  },
  {
    name: "timelapse-error",
    address: explorer(""),
    overrides: { "scenarios/fragment-and-heal.json": WRONG_SHAPE },
    arrange: see("The scenario could not be shown"),
  },
  {
    name: "timelapse-your-report",
    address: explorer(""),
    arrange: async (page) => {
      await dropBundle(page);
      await page.getByRole("slider", { name: "Moment" }).fill("13");
    },
  },
  {
    name: "timelapse-your-report-rejected",
    address: explorer(""),
    arrange: async (page) => {
      await openReport(page, "notes.json", '{"schema_version": "0.3", "kind": "bundle"}');
      await see("This report file cannot be shown")(page);
    },
  },
  {
    name: "timelapse-live-run",
    prepare: serveLive,
    address: explorer("?report=/live.json&at=2026-01-02T03:04:00Z&commit=0000000"),
    arrange: see("Live run on this machine"),
  },
];

const MATRIX_SHOTS: readonly Shot[] = [
  {
    name: "matrix-ready",
    address: explorer("matrix/"),
    arrange: (page) => seeHeading(page, "How to read the results"),
  },
  {
    name: "matrix-playback-finding",
    address: explorer("matrix/"),
    arrange: async (page) => {
      // The published finding is pending and has nothing to open, so this is shown with the sample bundle.
      await dropBundle(page);
      await toRun(page, "engine-b on race-the-merge");
      await see("violated at step 8 of 10")(page);
    },
  },
  {
    name: "matrix-playback-pass",
    address: explorer("matrix/"),
    arrange: async (page) => {
      await toRun(page, "tidewater on race-the-merge");
      await see("Every invariant held after every step.")(page);
    },
  },
  {
    name: "matrix-playback-not-recorded",
    address: explorer("matrix/"),
    arrange: async (page) => {
      // Every published run kept its playback, so this state is shown with the sample bundle.
      await dropBundle(page);
      await toRun(page, "engine-c on crash-mid-rewrite");
      await see("No playback was recorded for this run.")(page);
    },
  },
  {
    name: "matrix-playback-observed",
    address: explorer("matrix/"),
    arrange: async (page) => {
      // No published run is an observed one, so this detail is shown with the sample bundle.
      await dropBundle(page);
      await toRun(page, "engine-c on race-the-merge");
      await see("violated at step 7 of 8")(page);
    },
  },
  {
    name: "matrix-playback-not-exercised",
    address: explorer("matrix/"),
    arrange: async (page) => {
      await toRun(page, "zamboni on merge-pressure");
      await see(/so what this scenario tests did not happen/)(page);
    },
  },
  {
    name: "matrix-loading",
    address: explorer("matrix/"),
    overrides: { "matrix.json": "hang" },
    arrange: see("Loading the conformance matrix"),
  },
  {
    name: "matrix-empty",
    address: explorer("matrix/"),
    overrides: emptied("matrix.json", { cells: [] }),
    arrange: see("The matrix has no cells"),
  },
  {
    name: "matrix-empty-no-evidence",
    address: explorer("matrix/"),
    overrides: { "*": "missing" },
    arrange: see("No conformance matrix has been generated yet"),
  },
  {
    name: "matrix-error",
    address: explorer("matrix/"),
    overrides: { "matrix.json": NOT_JSON },
    arrange: see("The conformance matrix could not be shown"),
  },
  { name: "matrix-your-report", address: explorer("matrix/"), arrange: dropBundle },
];

const COST_SHOTS: readonly Shot[] = [
  {
    name: "cost-ready",
    address: explorer("cost/"),
    arrange: (page) => seeHeading(page, "How long it takes"),
  },
  {
    name: "cost-loading",
    address: explorer("cost/"),
    overrides: { "cost.json": "hang", "benchmarks.json": "hang" },
    arrange: see("Loading the cost report"),
  },
  {
    name: "cost-empty",
    address: explorer("cost/"),
    overrides: emptied("cost.json", { operations: [] }),
    arrange: see("The cost file has no measured operations"),
  },
  {
    name: "cost-empty-no-evidence",
    address: explorer("cost/"),
    overrides: { "*": "missing" },
    arrange: see("No cost report has been generated yet"),
  },
  {
    name: "cost-error",
    address: explorer("cost/"),
    overrides: emptied("cost.json", { coefficients: {} }),
    arrange: see("The cost report could not be shown"),
  },
  { name: "cost-your-report", address: explorer("cost/"), arrange: dropBundle },
];

const BUG_SHOTS: readonly Shot[] = [
  { name: "teeth-ready", address: explorer("bugs/"), arrange: (page) => seeHeading(page, "The long search") },
  {
    name: "teeth-ready-decision-open",
    address: explorer("bugs/"),
    arrange: async (page) => {
      // The first bug that is left uncaught by decision, with its reason open.
      const row = page.locator(".bug", { hasText: "Why, and the record" }).first();
      await row.locator("summary").click();
      await expect(row.locator("details p")).toBeVisible();
      await row.scrollIntoViewIfNeeded();
    },
  },
  {
    name: "teeth-loading",
    address: explorer("bugs/"),
    overrides: { "mutants.json": "hang", "soak.json": "hang" },
    arrange: see("Loading the list of injected bugs"),
  },
  {
    name: "teeth-empty",
    address: explorer("bugs/"),
    overrides: emptied("mutants.json", { mutants: [] }),
    arrange: see("No injected bug has been run"),
  },
  {
    name: "teeth-empty-no-evidence",
    address: explorer("bugs/"),
    overrides: { "*": "missing" },
    arrange: see("No list of injected bugs has been generated yet"),
  },
  {
    name: "teeth-error",
    address: explorer("bugs/"),
    overrides: emptied("mutants.json", { schema_version: "2.0" }),
    arrange: see("The list of injected bugs could not be shown"),
  },
  { name: "teeth-your-report", address: explorer("bugs/"), arrange: dropBundle },
];

export const EXPLORER_SHOTS: readonly Shot[] = [...LAPSE_SHOTS, ...MATRIX_SHOTS, ...COST_SHOTS, ...BUG_SHOTS];

export const SHOTS: readonly Shot[] = [
  ...LANDING_SHOTS,
  ...EXPLORER_SHOTS,
  { name: "guide", address: "/guide/", arrange: (page) => expect(page.locator("h1")).toBeVisible() },
];
