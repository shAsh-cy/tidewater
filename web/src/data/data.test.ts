import { describe, expect, it } from "vitest";
import { bundle, fixture, fixtureText, reportFile } from "../testing/harness";
import { VALIDATORS } from "./validators";
import { datasetFromDocument, loadingDataset, playbackKey, readyData } from "./dataset";
import {
  MAX_ARRAY_ITEMS,
  MAX_REPORT_BYTES,
  MAX_VALUES,
  parseDocument,
  parseReportFile,
  sizeProblem,
} from "./parse";

const FIXTURES = [
  ["summary.json", "summary"],
  ["matrix.json", "matrix"],
  ["cost.json", "cost"],
  ["mutants.json", "mutants"],
  ["benchmarks.json", "benchmarks"],
  ["soak.json", "soak"],
  ["scenarios/fragment-and-heal.json", "scenario"],
  ["scenarios/merge-pressure.json", "scenario"],
  ["scenarios/append-only.json", "scenario"],
  ["playbacks/engine-b--race-the-merge.json", "playback"],
  ["playbacks/tidewater--race-the-merge.json", "playback"],
] as const;

describe("sample fixtures", () => {
  it.each(FIXTURES)("%s is a valid %s document", async (path, kind) => {
    const result = await parseDocument(fixtureText(path), VALIDATORS);
    expect(result).toMatchObject({ ok: true, doc: { kind } });
  });

  it("gives the hero sample a realistic shape", () => {
    const scenario = fixture("scenarios/fragment-and-heal.json", "scenario");
    const peak = Math.max(...scenario.frames.map((f) => f.totals.data_files));
    expect(scenario.frames.length).toBeGreaterThanOrEqual(55);
    expect(scenario.frames.length).toBeLessThanOrEqual(65);
    expect(scenario.frames[0]?.partitions).toHaveLength(8);
    expect(peak).toBeGreaterThanOrEqual(200);
    expect(scenario.frames.at(-1)?.totals.data_files).toBeLessThan(peak / 5);
  });

  it("marks every sample title as sample data", () => {
    for (const [path, kind] of FIXTURES) {
      if (kind === "scenario") expect(fixture(path, kind).title).toContain("(sample data)");
    }
    expect(fixture("summary.json", "summary").tidewater_version).toContain("sample");
  });

  it("accepts a bundle of the samples", async () => {
    expect((await parseDocument(JSON.stringify(bundle()), VALIDATORS)).ok).toBe(true);
  });
});

describe("parseDocument", () => {
  const reason = async (text: string) => {
    const result = await parseDocument(text, VALIDATORS);
    return result.ok ? "accepted" : result.reason;
  };

  it("rejects text that is not JSON", async () => {
    expect(await reason("{ nope")).toMatch(/^The file is not valid JSON \(/);
  });

  it("refuses a document with a list or a value count that could freeze the tab", async () => {
    const longList = JSON.stringify({
      schema_version: "1.0",
      kind: "matrix",
      cells: new Array(MAX_ARRAY_ITEMS + 1).fill(0),
    });
    expect(await reason(longList)).toBe("The file holds a list of 100,001 items; the limit is 100,000.");
    const rows = Array.from({ length: 40 }, () => Array.from({ length: MAX_ARRAY_ITEMS }, () => 0));
    expect(40 * MAX_ARRAY_ITEMS).toBeGreaterThan(MAX_VALUES);
    expect(sizeProblem({ rows })).toBe("The file holds more than 3,000,000 values.");
    expect(sizeProblem({ a: [1, { b: null }], c: "text" })).toBeNull();
    // Every sample document is far inside both limits.
    for (const [path] of FIXTURES) expect(sizeProblem(JSON.parse(fixtureText(path)))).toBeNull();
  });

  it("rejects JSON that is not an object", async () => {
    expect(await reason("[1, 2]")).toBe("The file is JSON but not a report document (expected an object).");
    expect(await reason("null")).toContain("expected an object");
  });

  it("rejects an unsupported schema version", async () => {
    expect(await reason('{"schema_version": "2.0", "kind": "summary"}')).toBe(
      'Unsupported report schema version "2.0"; this page reads version 1.0.',
    );
    expect(await reason("{}")).toContain("Unsupported report schema version null");
  });

  it("rejects an unknown kind", async () => {
    expect(await reason('{"schema_version": "1.0", "kind": "toString"}')).toBe(
      'Unknown document kind "toString".',
    );
    expect(await reason('{"schema_version": "1.0"}')).toBe("Unknown document kind null.");
  });

  it("reports where a document breaks the schema", async () => {
    expect(await reason('{"schema_version": "1.0", "kind": "summary", "generated_at": "x"}')).toBe(
      "The summary document does not match the report schema at the top level: must have required property 'metrics'.",
    );
    const soak = { ...fixture("soak.json", "soak"), steps: "many" };
    expect(await reason(JSON.stringify(soak))).toBe(
      "The soak document does not match the report schema at /steps: must be integer.",
    );
  });

  it("falls back to a generic message when the validator gives no detail", async () => {
    const silent = { ...VALIDATORS, soak: () => Promise.resolve(() => false) };
    const result = await parseDocument(fixtureText("soak.json"), silent);
    expect(result).toEqual({
      ok: false,
      reason: "The soak document does not match the report schema at the top level: invalid.",
    });
  });
});

describe("parseReportFile", () => {
  it("refuses a file over the cap without reading it", async () => {
    let read = false;
    const file = {
      name: "big.json",
      size: MAX_REPORT_BYTES + 1,
      text: () => {
        read = true;
        return Promise.resolve("{}");
      },
    };
    expect(await parseReportFile(file, VALIDATORS)).toEqual({
      ok: false,
      reason: "The file is 20 MiB, over the limit of 20 MiB.",
    });
    expect(read).toBe(false);
  });

  it("parses a file at the cap", async () => {
    const result = await parseReportFile(
      reportFile("soak.json", fixtureText("soak.json"), MAX_REPORT_BYTES),
      VALIDATORS,
    );
    expect(result.ok).toBe(true);
  });
});

describe("datasetFromDocument", () => {
  it("spreads a bundle over the dataset", () => {
    const data = datasetFromDocument(bundle());
    expect(data.cost.status).toBe("ready");
    expect(Object.keys(data.scenarios)).toEqual(["merge-pressure"]);
    expect(Object.keys(data.playbacks)).toEqual([
      "engine-b/race-the-merge/model",
      "engine-c/race-the-merge/model",
    ]);
  });

  it("marks what a minimal bundle lacks as missing", () => {
    const data = datasetFromDocument({
      schema_version: "1.0",
      kind: "bundle",
      summary: fixture("summary.json", "summary"),
    });
    expect(data.matrix).toEqual({ status: "missing", path: "matrix (not in this report)" });
    expect(data.scenarios).toEqual({});
  });

  it.each(FIXTURES.filter(([, kind]) => kind !== "summary"))(
    "places a single %s document in its slot",
    (path, kind) => {
      const doc = fixture(path, kind);
      const data = datasetFromDocument(doc);
      if (doc.kind === "scenario") expect(readyData(data.scenarios[doc.name])).toBe(doc);
      else if (doc.kind === "playback") expect(readyData(data.playbacks[playbackKey(doc)])).toBe(doc);
      else expect(readyData(data[doc.kind as "cost"])).toBe(doc);
      expect(data.cost.status).toBe(kind === "cost" ? "ready" : "missing");
    },
  );

  it("starts the evidence dataset in the loading state", () => {
    expect(loadingDataset().matrix).toEqual({ status: "loading" });
    expect(readyData(undefined)).toBeNull();
  });
});
