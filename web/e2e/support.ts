// Shared Playwright helpers. Evidence requests are intercepted and answered from src/fixtures,
// so sample numbers only ever appear inside tests.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, type Page, type Route } from "@playwright/test";

export const fixturesDir = fileURLToPath(new URL("../src/fixtures/", import.meta.url));

export function fixtureText(path: string): string {
  return readFileSync(`${fixturesDir}${path}`, "utf8");
}

export function fixtureJson(path: string): Record<string, unknown> {
  return JSON.parse(fixtureText(path)) as Record<string, unknown>;
}

/** How to answer one evidence path: a body, "missing" for 404, or "hang" to never answer. */
export type Answer = { body: string } | "missing" | "hang";

export type Overrides = Readonly<Record<string, Answer>>;

export async function answer(route: Route, reply: Answer): Promise<void> {
  if (reply === "hang") return;
  if (reply === "missing") {
    await route.fulfill({ status: 404, contentType: "text/plain", body: "not found" });
    return;
  }
  await route.fulfill({ status: 200, contentType: "application/json", body: reply.body });
}

/** The viewports the suite uses. The budgets and the fold are stated for the desktop one. */
export const DESKTOP = { width: 1366, height: 768 } as const;
export const WIDE = { width: 1440, height: 900 } as const;
export const TABLET = { width: 820, height: 1180 } as const;
export const PHONE = { width: 390, height: 844 } as const;

/**
 * The harness writes a scenario as scenarios/tidewater-<name>.json, and the page asks for that
 * name first. Tests and fixtures name a scenario by its plain name, scenarios/<name>.json.
 */
function plainName(path: string): string {
  return path.replace(/^scenarios\/tidewater-/, "scenarios/");
}

/**
 * Answers requests under /evidence/: a path with an override gets it, an override for the plain
 * name of a scenario covers the name the harness writes, a "*" override covers the paths without
 * their own entry, and every other request goes to the fallback.
 */
export function routeEvidenceFrom(fallback: (route: Route, path: string) => Promise<void>) {
  return async (page: Page, overrides: Overrides = {}): Promise<void> => {
    await page.route(
      ({ pathname }) => pathname.startsWith("/evidence/"),
      async (route) => {
        const path = new URL(route.request().url()).pathname.replace(/^.*\/evidence\//, "");
        const reply = overrides[path] ?? overrides[plainName(path)] ?? overrides["*"];
        if (reply === undefined) await fallback(route, path);
        else await answer(route, reply);
      },
    );
  };
}

function fixtureAnswer(path: string): Answer | undefined {
  try {
    return { body: fixtureText(path) };
  } catch {
    return undefined;
  }
}

/**
 * Serves the sample fixtures for /evidence/, so sample numbers stay inside tests. A sample
 * scenario is served under the name the harness writes as well as under its plain name.
 */
export const routeEvidence = routeEvidenceFrom(async (route, path) => {
  await answer(route, fixtureAnswer(path) ?? fixtureAnswer(plainName(path)) ?? "missing");
});

/** Lets the site serve its published evidence, except for the paths an override names. */
export const routePublished = routeEvidenceFrom((route) => route.continue());

export function json(value: unknown): Answer {
  return { body: JSON.stringify(value) };
}

/** A bundle document built from the fixtures, as a user might drop onto the page. */
export function sampleBundle(): Record<string, unknown> {
  return {
    schema_version: "1.0",
    kind: "bundle",
    summary: fixtureJson("summary.json"),
    matrix: fixtureJson("matrix.json"),
    cost: fixtureJson("cost.json"),
    mutants: fixtureJson("mutants.json"),
    benchmarks: fixtureJson("benchmarks.json"),
    soak: fixtureJson("soak.json"),
    scenarios: [fixtureJson("scenarios/merge-pressure.json")],
    playbacks: [
      fixtureJson("playbacks/engine-b--race-the-merge.json"),
      fixtureJson("playbacks/engine-c--race-the-merge.json"),
    ],
  };
}

export async function openReport(page: Page, name: string, content: string): Promise<void> {
  await page
    .getByLabel("Open your report")
    .setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(content) });
}

/** Serves the published bundle at an address of its own, as "tidewater live" serves a report. */
export async function serveLive(page: Page): Promise<void> {
  await page.route("/live.json", (route) =>
    route.continue({ url: new URL("/evidence/bundle.json", route.request().url()).href }),
  );
}

/** A browser that has no WebGL2. */
export async function withoutWebGl(page: Page): Promise<void> {
  await page.addInitScript(() => {
    // eslint-disable-next-line @typescript-eslint/unbound-method -- called with its own this below
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: []) {
      return kind === "webgl2" ? null : original.call(this, kind, ...rest);
    } as typeof original;
  });
}

/**
 * Opens the landing page with its clock held, so that it moves only by page.clock. On a slow machine
 * the water would otherwise stand still for good, because software draws it.
 */
export async function openHeld(page: Page): Promise<void> {
  await page.clock.install({ time: 0 });
  await page.clock.pauseAt(1000);
  await page.goto("/");
  await untilDrawn(page);
}

/** Moves a held clock until the canvas shows the headline. */
export async function untilDrawn(page: Page): Promise<void> {
  await expect
    .poll(async () => {
      await page.clock.runFor(34);
      return page.locator("h1").getAttribute("data-drawn");
    })
    .toBe("");
}

/** Takes the moving water away: the scan cannot tell a colour behind it and would skip all contrast. */
export async function onPlainColour(page: Page): Promise<void> {
  await page.evaluate(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(
      ".water { display: none } .section::before, .section::after, .veil::before { content: none !important }",
    );
    document.adoptedStyleSheets.push(sheet);
  });
}

/** Collects what goes wrong on a page: errors, refusals of its content policy, and files that are not there. */
export function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => {
    errors.push(error.message);
  });
  return errors;
}
