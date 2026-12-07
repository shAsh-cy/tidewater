// Shared Playwright helpers. Evidence requests are intercepted and answered from src/fixtures,
// so sample numbers only ever appear inside tests.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Page, Route } from "@playwright/test";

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

/** Serves fixtures for /evidence/. A "*" override applies to every path without its own entry. */
export async function routeEvidence(page: Page, overrides: Overrides = {}): Promise<void> {
  await page.route("**/evidence/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^.*\/evidence\//, "");
    const reply = overrides[path] ?? overrides["*"];
    if (reply !== undefined) {
      await answer(route, reply);
      return;
    }
    try {
      await answer(route, { body: fixtureText(path) });
    } catch {
      await answer(route, "missing");
    }
  });
}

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
    .getByLabel("Open a report file")
    .setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(content) });
}
