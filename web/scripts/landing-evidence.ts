// Puts the evidence the landing page shows into its script, as the module "virtual:landing-evidence".
// Only what the page shows is kept. A document that does not match the report schema ends the build.
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { Plugin } from "vite";
import type { TidewaterDocument } from "../src/generated/report";
import type { Validators } from "../src/data/parse.ts";
import { VALIDATORS } from "../src/data/validators.ts";
import type { LandingEvidence } from "../src/landing/evidence.ts";
import { outcome } from "../src/bugs/outcome.ts";

const MODULE = "virtual:landing-evidence";
const RESOLVED = `\0${MODULE}`;

/** The published scenario of the hero and of the time-lapse. */
export const LANDING_SCENARIO = "scenarios/tidewater-fragment-and-heal.json";

type Kind = TidewaterDocument["kind"];
type DocumentOf<K extends Kind> = Extract<TidewaterDocument, { kind: K }>;

function reader(dir: string, validators: Validators) {
  return async <K extends Kind>(path: string, kind: K): Promise<DocumentOf<K> | null> => {
    const file = resolve(dir, path);
    if (!existsSync(file)) return null;
    const value: unknown = JSON.parse(readFileSync(file, "utf8"));
    const valid = await validators[kind]();
    if (!valid(value)) throw new Error(`${file} does not match the report schema (${kind})`);
    return value as DocumentOf<K>;
  };
}

export async function readLandingEvidence(dir: string, validators: Validators): Promise<LandingEvidence> {
  const read = reader(dir, validators);
  const [scenario, matrix, mutants, cost] = await Promise.all([
    read(LANDING_SCENARIO, "scenario"),
    read("matrix.json", "matrix"),
    read("mutants.json", "mutants"),
    read("cost.json", "cost"),
  ]);
  return {
    scenario,
    matrix: matrix && {
      engines: matrix.engines,
      scenarios: matrix.scenarios,
      cells: matrix.cells.map(({ engine, scenario, status, disclosure }) => ({
        engine,
        scenario,
        status,
        ...(disclosure ? { disclosure } : {}),
      })),
    },
    bugs: mutants?.mutants.map((bug) => ({ id: bug.id, name: bug.name, outcome: outcome(bug) })) ?? null,
    cost: cost && { operations: cost.operations, price_tables: cost.price_tables },
  };
}

export function landingEvidence(dir: string): Plugin {
  return {
    name: "tidewater:landing-evidence",
    resolveId: (id) => (id === MODULE ? RESOLVED : null),
    async load(id) {
      if (id !== RESOLVED) return null;
      const text = JSON.stringify(await readLandingEvidence(dir, VALIDATORS));
      return `export default JSON.parse(${JSON.stringify(text)});`;
    },
  };
}
