// The sentences of the landing page against counts this file makes itself from the documents.
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { readLandingEvidence } from "../../scripts/landing-evidence.ts";
import type { Frame, Scenario } from "../generated/report";
import { VALIDATORS } from "../data/validators";
import { fixture, published } from "../testing/harness";
import { matrixCounts } from "../matrix/counts";
import { bugCounts } from "../bugs/outcome";
import type { LandingCell } from "./evidence";
import { costFacts, engineNotes, enginesWithCase, heroFacts, planted } from "./facts";

const evidence = await readLandingEvidence(resolve(process.cwd(), "../evidence"), VALIDATORS);
const heal = published("scenarios/tidewater-fragment-and-heal.json", "scenario");
const files = (frame: Frame | undefined) => frame?.partitions.flatMap((p) => p.files) ?? [];

describe("the evidence the build reads", () => {
  it("holds the published documents, and of a cell only what the page shows", () => {
    expect(evidence.scenario).toEqual(heal);
    const cells = published("matrix.json", "matrix").cells;
    expect(evidence.matrix?.cells.map((c) => [c.engine, c.scenario, c.status, c.disclosure])).toEqual(
      cells.map((c) => [c.engine, c.scenario, c.status, c.disclosure]),
    );
    const shown = new Set(evidence.matrix?.cells.flatMap((cell) => Object.keys(cell)));
    expect([...shown].sort()).toEqual(["disclosure", "engine", "scenario", "status"]);
    expect(evidence.bugs).toHaveLength(published("mutants.json", "mutants").mutants.length);
  });

  it("is empty where nothing was generated, and refuses a document that breaks the schema", async () => {
    const nothing = { scenario: null, matrix: null, bugs: null, cost: null };
    expect(await readLandingEvidence(resolve(process.cwd(), "src/landing"), VALIDATORS)).toEqual(nothing);
    const broken = { ...VALIDATORS, matrix: () => Promise.resolve(() => false) };
    await expect(readLandingEvidence(resolve(process.cwd(), "../evidence"), broken)).rejects.toThrow(
      /matrix/,
    );
  });
});

describe("the hero", () => {
  it("shows the files of the first compaction and counts them", () => {
    const facts = heroFacts(heal);
    const at = heal.frames.findIndex((frame) => frame.step.op === "compact");
    const [before, after] = [files(heal.frames[at - 1]), files(heal.frames[at])];
    expect(facts?.groups.flatMap((g) => g.small)).toEqual(before.map((file) => file[1]));
    expect(facts?.groups.flatMap((g) => g.merged)).toEqual(after.map((file) => file[1]));
    expect(facts?.before).toBe(`${before.length} small files`);
    expect(facts?.after).toBe(`${after.length} well-sized files`);
    const rows = before.reduce((sum, file) => sum + file[2], 0);
    expect(facts?.became).toBe(`${before.length} small files became ${after.length}.`);
    expect(facts?.rows).toBe(`The same ${rows.toLocaleString("en-US")} rows.`);
  });

  it("claims the same rows only when they are", () => {
    const changed = structuredClone(heal) as { frames: { partitions: { files: number[][] }[] }[] };
    const at = heal.frames.findIndex((frame) => frame.step.op === "compact");
    const file = changed.frames[at]?.partitions[0]?.files[0];
    if (file) file[2] = 1;
    expect(heroFacts(changed as unknown as Scenario)?.rows).toBe("");
  });

  it("has nothing to show without a scenario or without a compaction", () => {
    expect(heroFacts(null)).toBeNull();
    expect(heroFacts({ ...heal, frames: [] })).toBeNull();
    expect(heroFacts(fixture("scenarios/append-only.json", "scenario"))).toBeNull();
  });
});

describe("the findings", () => {
  const { matrix, bugs } = evidence;
  if (!matrix || !bugs) throw new Error("no evidence");

  it("counts the cells and folds none into the passes", () => {
    const count = (status: string) => matrix.cells.filter((c) => c.status === status).length;
    expect(matrixCounts(matrix)).toBe(
      `${count("pass")} pass, ${count("finding")} finding and ${count("not_exercised")} not exercised`,
    );
    expect(matrix.cells).toHaveLength(matrix.engines.length * matrix.scenarios.length);
    expect(matrixCounts({ ...matrix, cells: [] })).toBe("");
  });

  it("says for how many engines a scenario ran into its case", () => {
    const race = (statuses: readonly LandingCell["status"][]) =>
      enginesWithCase(
        {
          ...matrix,
          cells: statuses.map((status, i) => ({ engine: String(i), scenario: "race", status })),
        },
        "race",
      );
    expect(race(["pass", "finding", "observed"])).toBe("every engine");
    expect(race(["pass", "not_exercised", "unsupported", "not_run"])).toBe("1 of 4 engines");
    expect(race([])).toBe("0 of 0 engines");
  });

  it("says what a column does not judge", () => {
    expect(engineNotes(matrix).join(" ")).toMatch(/^pyiceberg: .*does not judge PyIceberg's maintenance\.$/);
  });

  it("counts the planted bugs", () => {
    const caught = published("summary.json", "summary").metrics.find((m) => m.id === "mutants_caught");
    expect(bugCounts(bugs.map((bug) => bug.outcome))).toMatch(new RegExp(`^${caught?.value ?? 0} caught`));
    expect(planted(bugs)).toHaveLength(caught?.of ?? 0);
  });

  it("may say that Spark was not tested", () => {
    expect(matrix.engines.some(({ name }) => /spark/i.test(name))).toBe(false);
  });
});

describe("the cost of a run", () => {
  const cost = published("cost.json", "cost");

  it("adds up the operations of one run at a price list that was checked", () => {
    const facts = costFacts(cost);
    const run = cost.operations.filter((op) => op.tier === "model");
    const [writes, reads] = [
      run.reduce((sum, op) => sum + op.measured.class_a, 0),
      run.reduce((sum, op) => sum + op.measured.class_b, 0),
    ];
    expect(new Set(run.map((op) => op.scenario)).size).toBe(1);
    expect(facts?.prices.verify_before_use).toBe(false);
    expect(facts?.total.requests).toMatchObject({ class_a: writes, class_b: reads });
    const dollars =
      (writes * (facts?.prices.class_a_per_million ?? 0) + reads * (facts?.prices.class_b_per_million ?? 0)) /
      1e6;
    expect(facts?.total.dollars).toBeCloseTo(dollars, 12);
    expect(facts?.runsPerDollar).toBe(Math.floor(1 / dollars));
    expect(facts?.payback).toBe("2.85 full reads");
  });

  it("has no bill without a checked price list or without a run", () => {
    expect(costFacts(null)).toBeNull();
    expect(costFacts({ ...cost, operations: [] })).toBeNull();
    const unchecked = cost.price_tables.map((table) => ({ ...table, verify_before_use: true }));
    expect(costFacts({ ...cost, price_tables: unchecked })).toBeNull();
  });
});
