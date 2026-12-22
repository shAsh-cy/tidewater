// Test harness: fixtures from disk, a fetch that serves them, and the app rendered around a fresh store.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render } from "@testing-library/react";
import { App } from "../App";
import { Controller, ControllerContext, type FetchedResponse } from "../app/controller";
import type { DocumentKind } from "../data/parse";
import { VALIDATORS } from "../data/validators";
import type { TidewaterDocument } from "../generated/report";
import { createStore, initialState, StoreContext, type AppState, type Store } from "../state/store";

const KINDS = Object.keys(VALIDATORS) as DocumentKind[];
const RULES = new Map(
  await Promise.all(KINDS.map(async (kind) => [kind, await VALIDATORS[kind]()] as const)),
);

export function fixtureText(path: string): string {
  // Vitest runs with web/ as the working directory.
  return readFileSync(resolve(process.cwd(), "src/fixtures", path), "utf8");
}

type Document<K extends DocumentKind> = Extract<TidewaterDocument, { kind: K }>;

/** Reads a document under a directory and checks it against the schema, which also gives it its generated type. */
export function readValidated<K extends DocumentKind>(directory: string, path: string, kind: K): Document<K> {
  const value: unknown = JSON.parse(readFileSync(resolve(process.cwd(), directory, path), "utf8"));
  const validator = RULES.get(kind);
  if (!validator?.(value)) throw new Error(`${path}: ${JSON.stringify(validator?.errors)}`);
  return value as Document<K>;
}

/** A sample fixture, checked against the schema. */
export function fixture<K extends DocumentKind>(path: string, kind: K): Document<K> {
  return readValidated("src/fixtures", path, kind);
}

/**
 * A published evidence file, checked against the schema. Tests that must hold for the real
 * documents, and not only for the sample, read them here.
 */
export function published<K extends DocumentKind>(path: string, kind: K): Document<K> {
  return readValidated("../evidence", path, kind);
}

export function bundle(): Extract<TidewaterDocument, { kind: "bundle" }> {
  return {
    schema_version: "1.0",
    kind: "bundle",
    summary: fixture("summary.json", "summary"),
    matrix: fixture("matrix.json", "matrix"),
    cost: fixture("cost.json", "cost"),
    mutants: fixture("mutants.json", "mutants"),
    benchmarks: fixture("benchmarks.json", "benchmarks"),
    soak: fixture("soak.json", "soak"),
    scenarios: [fixture("scenarios/merge-pressure.json", "scenario")],
    playbacks: [
      fixture("playbacks/engine-b--race-the-merge.json", "playback"),
      fixture("playbacks/engine-c--race-the-merge.json", "playback"),
    ],
  };
}

/** A body, or one of the words "missing" (404), "page" (HTML fallback) and "hang" (never answers). */
export type Reply = string | { status: number } | Error;

function respond(status: number, type: string, body: string): FetchedResponse {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (name) => (name.toLowerCase() === "content-type" ? type : null) },
    text: () => Promise.resolve(body),
  };
}

/** A fetch that serves fixtures. Overrides are keyed by path under evidence/; "*" covers the rest. */
export function fixtureFetch(overrides: Readonly<Record<string, Reply>> = {}) {
  return (url: string): Promise<FetchedResponse> => {
    const path = url.replace(/^.*evidence\//, "");
    let reply: Reply | undefined = overrides[path] ?? overrides["*"];
    if (reply === undefined) {
      try {
        reply = fixtureText(decodeURIComponent(path));
      } catch {
        reply = "missing";
      }
    }
    if (reply instanceof Error) return Promise.reject(reply);
    if (reply === "hang") return new Promise<FetchedResponse>(() => undefined);
    if (reply === "missing") return Promise.resolve(respond(404, "text/plain", "not found"));
    if (reply === "page") return Promise.resolve(respond(200, "text/html", "<!doctype html>"));
    if (typeof reply === "object") return Promise.resolve(respond(reply.status, "text/plain", "failed"));
    return Promise.resolve(respond(200, "application/json", reply));
  };
}

export interface Harness {
  readonly store: Store<AppState>;
  readonly controller: Controller;
}

export function makeHarness(
  overrides: Readonly<Record<string, Reply>> = {},
  state: Partial<AppState> = {},
): Harness {
  const store = createStore<AppState>({ ...initialState, ...state });
  const controller = new Controller({
    store,
    fetch: fixtureFetch(overrides),
    evidenceUrl: "/evidence/",
    validators: VALIDATORS,
  });
  return { store, controller };
}

export function renderApp(harness: Harness) {
  return render(
    <StoreContext.Provider value={harness.store}>
      <ControllerContext.Provider value={harness.controller}>
        <App />
      </ControllerContext.Provider>
    </StoreContext.Provider>,
  );
}

export function reportFile(name: string, content: string, size = content.length) {
  return { name, size, text: () => Promise.resolve(content) };
}
