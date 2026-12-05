// The screenshot set: every view and state at three viewports in both themes, written to
// docs/screenshots/ at the repository root. Titles carry @screenshots so the smoke gate can skip them.
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { fixtureJson, json, openReport, routeEvidence, sampleBundle, type Overrides } from "./support";

const outDir = fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));

const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 390, height: 844 },
] as const;
const THEMES = ["light", "dark"] as const;

interface Shot {
  readonly name: string;
  readonly hash: string;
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
  return { [path]: json({ ...fixtureJson(path), ...patch }) };
}

async function dropBundle(page: Page): Promise<void> {
  await openReport(page, "my-report.json", JSON.stringify(sampleBundle()));
  await expect(page.getByText("Showing your report:")).toBeVisible();
}

const SHOTS: readonly Shot[] = [
  { name: "timelapse-ready-fragmented", hash: "#/timelapse", arrange: (page) => toFrame(page, 51) },
  { name: "timelapse-ready-healing", hash: "#/timelapse", arrange: (page) => toFrame(page, 55) },
  { name: "timelapse-ready-healed", hash: "#/timelapse", arrange: (page) => toFrame(page, 61) },
  {
    name: "timelapse-loading",
    hash: "#/timelapse",
    overrides: { "*": "hang" },
    arrange: (page) => expect(page.getByText("Loading the scenario")).toBeVisible(),
  },
  {
    name: "timelapse-empty-no-maintenance",
    hash: "#/timelapse",
    overrides: { "scenarios/fragment-and-heal.json": json(fixtureJson("scenarios/append-only.json")) },
    arrange: (page) => expect(page.getByText("No maintenance ran in this scenario")).toBeVisible(),
  },
  {
    name: "timelapse-empty-no-evidence",
    hash: "#/timelapse",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No scenario has been generated yet")).toBeVisible(),
  },
  {
    name: "timelapse-error",
    hash: "#/timelapse",
    overrides: { "scenarios/fragment-and-heal.json": WRONG_SHAPE },
    arrange: (page) => expect(page.getByText("The scenario could not be shown")).toBeVisible(),
  },
  {
    name: "timelapse-your-report",
    hash: "#/timelapse",
    arrange: async (page) => {
      await dropBundle(page);
      await toFrame(page, 14);
    },
  },
  {
    name: "timelapse-your-report-rejected",
    hash: "#/timelapse",
    arrange: async (page) => {
      await openReport(page, "notes.json", '{"schema_version": "0.3", "kind": "bundle"}');
      await expect(page.getByText("This report file cannot be shown")).toBeVisible();
    },
  },
  { name: "matrix-ready", hash: "#/matrix", arrange: (page) => seeHeading(page, "Conformance matrix") },
  {
    name: "matrix-playback-finding",
    hash: "#/matrix",
    arrange: async (page) => {
      await page.getByRole("button", { name: /engine-b on race-the-merge/ }).click();
      await expect(page.getByText(/violated at step 8/)).toBeVisible();
    },
  },
  {
    name: "matrix-playback-pass",
    hash: "#/matrix",
    arrange: async (page) => {
      await page.getByRole("button", { name: /tidewater on race-the-merge/ }).click();
      await expect(page.getByText("No invariant was violated in this run")).toBeVisible();
    },
  },
  {
    name: "matrix-playback-not-recorded",
    hash: "#/matrix",
    arrange: async (page) => {
      await page.getByRole("button", { name: /engine-c on merge-pressure/ }).click();
      await expect(page.getByText("No playback was recorded for this cell")).toBeVisible();
    },
  },
  {
    name: "matrix-loading",
    hash: "#/matrix",
    overrides: { "matrix.json": "hang" },
    arrange: (page) => expect(page.getByText("Loading the conformance matrix")).toBeVisible(),
  },
  {
    name: "matrix-empty",
    hash: "#/matrix",
    overrides: emptied("matrix.json", { cells: [] }),
    arrange: (page) => expect(page.getByText("The matrix has no cells")).toBeVisible(),
  },
  {
    name: "matrix-empty-no-evidence",
    hash: "#/matrix",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No conformance matrix has been generated yet")).toBeVisible(),
  },
  {
    name: "matrix-error",
    hash: "#/matrix",
    overrides: { "matrix.json": NOT_JSON },
    arrange: (page) => expect(page.getByText("The conformance matrix could not be shown")).toBeVisible(),
  },
  {
    name: "matrix-your-report",
    hash: "#/matrix",
    arrange: async (page) => {
      await dropBundle(page);
      await seeHeading(page, "Conformance matrix");
    },
  },
  { name: "cost-ready", hash: "#/cost", arrange: (page) => seeHeading(page, /What if/) },
  {
    name: "cost-loading",
    hash: "#/cost",
    overrides: { "cost.json": "hang", "benchmarks.json": "hang" },
    arrange: (page) => expect(page.getByText("Loading the cost report")).toBeVisible(),
  },
  {
    name: "cost-empty",
    hash: "#/cost",
    overrides: emptied("cost.json", { operations: [] }),
    arrange: (page) => expect(page.getByText("The cost file has no measured operations")).toBeVisible(),
  },
  {
    name: "cost-empty-no-evidence",
    hash: "#/cost",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No cost report has been generated yet")).toBeVisible(),
  },
  {
    name: "cost-error",
    hash: "#/cost",
    overrides: emptied("cost.json", { coefficients: {} }),
    arrange: (page) => expect(page.getByText("The cost report could not be shown")).toBeVisible(),
  },
  {
    name: "cost-your-report",
    hash: "#/cost",
    arrange: async (page) => {
      await dropBundle(page);
      await seeHeading(page, /What if/);
    },
  },
  { name: "teeth-ready", hash: "#/teeth", arrange: (page) => seeHeading(page, "Soak run") },
  {
    name: "teeth-loading",
    hash: "#/teeth",
    overrides: { "mutants.json": "hang", "soak.json": "hang" },
    arrange: (page) => expect(page.getByText("Loading the injected-bug table")).toBeVisible(),
  },
  {
    name: "teeth-empty",
    hash: "#/teeth",
    overrides: emptied("mutants.json", { mutants: [] }),
    arrange: (page) => expect(page.getByText("No injected bug has been run")).toBeVisible(),
  },
  {
    name: "teeth-empty-no-evidence",
    hash: "#/teeth",
    overrides: { "*": "missing" },
    arrange: (page) => expect(page.getByText("No injected-bug table has been generated yet")).toBeVisible(),
  },
  {
    name: "teeth-error",
    hash: "#/teeth",
    overrides: emptied("mutants.json", { schema_version: "2.0" }),
    arrange: (page) => expect(page.getByText("The injected-bug table could not be shown")).toBeVisible(),
  },
  {
    name: "teeth-your-report",
    hash: "#/teeth",
    arrange: async (page) => {
      await dropBundle(page);
      await seeHeading(page, "Soak run");
    },
  },
];

for (const theme of THEMES) {
  for (const viewport of VIEWPORTS) {
    const size = `${viewport.width}x${viewport.height}`;
    test.describe(`@screenshots ${theme} ${size}`, () => {
      test.use({ viewport, colorScheme: theme, reducedMotion: "reduce" });
      for (const shot of SHOTS) {
        test(shot.name, async ({ page }) => {
          await routeEvidence(page, shot.overrides);
          await page.goto(`/${shot.hash}`);
          await shot.arrange(page);
          await page.evaluate(() => document.fonts.ready);
          // Park the pointer in a corner, so no control is captured in its hover state.
          await page.mouse.move(0, 0);
          // Drop keyboard focus too, so no capture differs from its siblings by a focus ring.
          await page.evaluate(() => {
            if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
          });
          await page.screenshot({ path: `${outDir}${shot.name}-${size}-${theme}.png`, fullPage: true });
        });
      }
    });
  }
}
