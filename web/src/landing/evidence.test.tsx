// Every number and status on the page against the evidence files, counted here without the code of
// the page, and what the page says when the evidence is another one.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeBrowser } from "../water/testing/fakeBrowser";
import type { LandingEvidence } from "./evidence";
import { openLanding, readPublished } from "./testing/openLanding";

/** Texts of evidence files that a test puts in place of the published ones. Null is a missing file. */
const replaced = vi.hoisted(() => new Map<string, string | null>());
vi.mock("node:fs", async (original) => {
  const fs = await original<typeof import("node:fs")>();
  const reply = (path: string) => [...replaced].find(([name]) => path.endsWith(`/evidence/${name}`))?.[1];
  const existsSync = (path: string) => reply(path) !== null && fs.existsSync(path);
  const read = (path: string, encoding: "utf8") => reply(path) ?? fs.readFileSync(path, encoding);
  return { ...fs, existsSync, readFileSync: read, default: { ...fs, existsSync, readFileSync: read } };
});

const HEAL = "scenarios/tidewater-fragment-and-heal.json";

beforeEach(() => {
  vi.useFakeTimers();
  fakeBrowser();
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: false }));
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:,");
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  replaced.clear();
});

/** The page text of a part, with every run of white space as one space. */
const textOf = (id: string) => document.getElementById(id)?.textContent.replace(/\s+/g, " ") ?? "";

function raw(path: string): unknown {
  return JSON.parse(readFileSync(resolve(process.cwd(), "../evidence", path), "utf8"));
}

interface MatrixFile {
  scenarios: { name: string; title: string }[];
  cells: { engine: string; scenario: string; status: string; disclosure?: string; reason: string }[];
}
interface CostFile {
  operations: { tier: string; measured: { class_a: number; class_b: number; free_ops: number } }[];
  price_tables: { verify_before_use: boolean; class_a_per_million: number; class_b_per_million: number }[];
}
interface MutantsFile {
  mutants: { status: string; detected: number; required: number }[];
}
interface ScenarioFile {
  frames: { partitions: { partition: string; files: number[][] }[] }[];
}

interface Files {
  "matrix.json": MatrixFile & Versioned;
  "cost.json": CostFile & Versioned;
  "mutants.json": MutantsFile & Versioned;
  [HEAL]: ScenarioFile & Versioned;
}
interface Versioned {
  schema_version: string;
}

/** Reads the evidence as the build does, with one document changed. */
function changed<K extends keyof Files>(
  path: K,
  change: (value: Files[K]) => void,
): Promise<LandingEvidence> {
  const value = raw(path) as Files[K];
  change(value);
  replaced.set(path, JSON.stringify(value));
  return readPublished();
}

describe("the published numbers", () => {
  it("shows the status of every run in its own row and column", async () => {
    openLanding(await readPublished());
    const { cells, scenarios } = raw("matrix.json") as MatrixFile;
    const words: Record<string, string> = {
      pass: "Pass",
      finding: "Finding, report pending",
      not_exercised: "Not exercised",
    };
    const table = document.querySelector<HTMLTableElement>(".runs");
    const rows = [...(table?.rows ?? [])].map((row) => [...row.cells].map((cell) => cell.textContent));
    for (const { engine, scenario, status } of cells) {
      const title = scenarios.find(({ name }) => name === scenario)?.title;
      const row = rows.find(([name]) => name === title);
      expect(row?.[rows[0]?.indexOf(engine) ?? -1], `${engine} ${scenario}`).toBe(words[status]);
    }
    const count = (status: string) => cells.filter((cell) => cell.status === status).length;
    expect(textOf("findings")).toContain(
      `${count("pass")} pass, ${count("finding")} finding and ${count("not_exercised")} not exercised.`,
    );
  });

  it("says that the scenario of the story sets up the case only for the engines where it did", async () => {
    openLanding(await readPublished());
    const { cells } = raw("matrix.json") as MatrixFile;
    const runs = cells.filter(({ scenario }) => scenario === "race-the-merge");
    const missed = runs.filter(({ status }) => ["not_exercised", "not_run", "unsupported"].includes(status));
    // One run ended without the race, and the table further down says so.
    expect(missed.length).toBeGreaterThan(0);
    expect(textOf("story")).not.toContain("for every engine");
  });

  it("does not say that every query opens all files, because the files belong to two days", async () => {
    openLanding(await readPublished());
    const { frames } = raw(HEAL) as ScenarioFile;
    // A query for one day opens the files of that day, as the time-lapse says of the whole table.
    expect(frames.at(-1)?.partitions).toHaveLength(2);
    expect(document.querySelector(".hero__files")?.textContent).not.toMatch(/every query/i);
  });

  it("shows the requests and the price of the run, row by row and in total", async () => {
    openLanding(await readPublished());
    const { operations, price_tables: tables } = raw("cost.json") as CostFile;
    const price = tables.find((table) => !table.verify_before_use);
    const rows = [...(document.querySelector<HTMLTableElement>(".bill")?.rows ?? [])].slice(1);
    const shown = rows.map((row) =>
      [...row.cells].slice(1, 4).map((cell) => Number(cell.textContent.replaceAll(",", ""))),
    );
    const run = operations.filter(({ tier }) => tier === "model").map(({ measured }) => measured);
    const wanted = run.map((m) => [m.class_a, m.class_b, m.free_ops]);
    const total = [0, 1, 2].map((i) => wanted.reduce((sum, row) => sum + (row[i] ?? 0), 0));
    expect(shown).toEqual([...wanted, total]);
    const [writes = 0, reads = 0] = total;
    const dollars =
      (writes * (price?.class_a_per_million ?? 0) + reads * (price?.class_b_per_million ?? 0)) / 1e6;
    expect(textOf("cost")).toContain(`$${dollars.toPrecision(2)} in requests for one run.`);
    expect(textOf("cost")).toContain(`${Math.floor(1 / dollars).toLocaleString("en-US")} runs.`);
  });

  it("shows one mark for each planted bug that ran", async () => {
    openLanding(await readPublished());
    const { mutants } = raw("mutants.json") as MutantsFile;
    const ran = mutants.filter(({ status }) => status !== "not_applicable");
    const caught = ran.filter(({ detected, required }) => detected > 0 && detected >= required);
    expect(document.querySelectorAll(".bugs li")).toHaveLength(ran.length);
    expect(document.querySelectorAll(".bugs .square--good")).toHaveLength(caught.length);
    expect(textOf("findings")).toContain(`${ran.length} bugs planted on purpose`);
    expect(textOf("findings")).toContain(
      `${caught.length} caught and ${ran.length - caught.length} not caught`,
    );
  });
});

describe("other evidence than the published one", () => {
  it.each([
    [HEAL, "lapse", "make demo"],
    ["matrix.json", "findings", "make engines"],
    ["mutants.json", "findings", "make mutants-full"],
    ["cost.json", "cost", "make bench"],
  ])("names the command that writes %s when only that file is missing", async (path, section, command) => {
    replaced.set(path, null);
    openLanding(await readPublished());
    expect(screen.getAllByText(/has not been generated yet/)).toHaveLength(1);
    expect(textOf(section)).toContain(`has not been generated yet. ${command} writes it.`);
  });

  it.each([HEAL, "matrix.json", "mutants.json", "cost.json"] as const)(
    "ends the build when %s has a version it does not know",
    async (path) => {
      const build = () =>
        changed(path, (value) => {
          value.schema_version = "9.0";
        });
      await expect(build()).rejects.toThrow(/does not match the report schema/);
    },
  );

  it("ends the build at a status that the schema does not have", async () => {
    const build = () =>
      changed("matrix.json", ({ cells }) => {
        if (cells[0]) cells[0].status = "mostly_fine";
      });
    await expect(build()).rejects.toThrow(/does not match the report schema/);
  });

  it("claims no finding when there is none, and never counts another status as a pass", async () => {
    openLanding(
      await changed("matrix.json", ({ cells }) => {
        cells.forEach((cell, i) => {
          delete cell.disclosure;
          cell.status = ["observed", "unsupported", "not_run"][i] ?? "pass";
          cell.reason = "changed";
        });
      }),
    );
    expect(textOf("findings")).toContain("25 pass, 1 observed, 1 unsupported and 1 not run.");
    expect(textOf("findings")).not.toMatch(/finding/i);
  });

  it.each([
    [1, "1 day of small"],
    [3, "3 days of small"],
  ])("tells the time-lapse of %i partitions", async (days, title) => {
    openLanding(
      await changed(HEAL, ({ frames }) => {
        for (const frame of frames) {
          const files = frame.partitions[0]?.files ?? [];
          frame.partitions = Array.from({ length: days }, (_, day) => ({
            ...structuredClone(frame.partitions[0]),
            partition: `ts_day=2025-12-0${day + 1}`,
            files: files.map(([id = 0, ...rest]) => [id + day * 1000, ...rest]),
          }));
        }
      }),
    );
    expect(textOf("lapse")).toContain(`${title} writes, then one compaction`);
    expect(document.querySelectorAll(".lapse__names li")).toHaveLength(days);
    expect(screen.getByText(`${15 * days} small files`)).toBeTruthy();
  });

  it("writes whole sentences about a run without cells and without bugs", async () => {
    const { matrix } = await changed("matrix.json", (value) => {
      value.cells = [];
    });
    const { bugs } = await changed("mutants.json", (value) => {
      value.mutants = [];
    });
    openLanding({ ...(await readPublished()), matrix, bugs });
    const sentences = [...document.querySelectorAll("#findings h3 + p")].map((p) => p.textContent);
    expect(sentences).toHaveLength(2);
    for (const text of sentences) expect(text).not.toMatch(/^\.|\s\.$/);
  });

  it("writes a name from a report as text", async () => {
    const name = `<img src=x onerror=alert(1)>${"region".repeat(30)}`;
    openLanding(
      await changed("matrix.json", ({ scenarios }) => {
        if (scenarios[0]) scenarios[0].title = name;
      }),
    );
    expect(screen.getByRole("rowheader", { name })).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();
  });
});
