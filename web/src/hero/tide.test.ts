import { describe, expect, it } from "vitest";
import type { FileBox, Frame, Scenario, Step } from "../generated/report";
import { fixture } from "../testing/harness";
import { healthBrief, healthNote, healthValue, wellSizedShare } from "./scale";
import { isCompaction, lowTideText, swellText, tide, writerFiles } from "./tide";

function frame(step: Partial<Step>): Frame {
  return {
    step: { index: 0, lane: "writer", op: "append", by: "w0", outcome: "committed", ...step },
    partitions: [],
    totals: { data_files: 0, delete_files: 0, manifests: 0, bytes: 0, class_a: 0, class_b: 0, free_ops: 0 },
  };
}

function scenarioOf(frames: Frame[]): Scenario {
  return { ...fixture("scenarios/append-only.json", "scenario"), frames };
}

const COMPACT = { lane: "maintainer", op: "compact", by: "tidewater" } as const;

describe("tide", () => {
  it("counts the files a writer added per frame and finds the peak", () => {
    const marks = tide(
      scenarioOf([
        frame({ added_data_files: 2 }),
        frame({ added_data_files: 3, added_delete_files: 2 }),
        frame({ ...COMPACT, added_data_files: 1, removed_data_files: 5 }),
        frame({ added_data_files: 5 }),
        frame({ added_data_files: 9, outcome: "conflict" }),
      ]),
    );
    expect(marks.swell).toEqual([2, 5, 0, 5, 0]);
    expect(marks.peak).toBe(5);
    expect(marks.peakFrame).toBe(1);
    expect(marks.lowTides).toEqual([2]);
    expect(swellText(marks)).toBe(
      "Files written per frame: the writers added the most, 5 files, in frame 2.",
    );
    expect(lowTideText(marks)).toBe("A compaction committed in frame 3.");
  });

  it("marks only a compaction that committed", () => {
    expect(isCompaction(frame(COMPACT))).toBe(true);
    expect(isCompaction(frame({ ...COMPACT, outcome: "failed" }))).toBe(false);
    expect(isCompaction(frame({ ...COMPACT, op: "expire" }))).toBe(false);
    expect(isCompaction(frame({ op: "compact" }))).toBe(false);
    expect(writerFiles(frame({ ...COMPACT, added_data_files: 4 }))).toBe(0);
    expect(writerFiles(frame({}))).toBe(0);
  });

  it("says so when the writers added nothing and when no compaction committed", () => {
    const marks = tide(scenarioOf([frame({ ...COMPACT, outcome: "failed" })]));
    expect(marks).toEqual({ swell: [0], peak: 0, peakFrame: 0, lowTides: [] });
    expect(swellText(marks)).toBe("Files written per frame: the writers added no file in any frame.");
    expect(lowTideText(marks)).toBe("No compaction committed in this scenario.");
    expect(tide(scenarioOf([])).peak).toBe(0);
  });

  it("lists several compaction frames", () => {
    const marks = tide(scenarioOf([frame(COMPACT), frame({}), frame(COMPACT), frame(COMPACT)]));
    expect(lowTideText(marks)).toBe("A compaction committed in frames 1, 3 and 4.");
    expect(lowTideText({ ...marks, lowTides: [0, 2] })).toBe("A compaction committed in frames 1 and 3.");
  });

  it("reads the sample scenario", () => {
    const scenario = fixture("scenarios/fragment-and-heal.json", "scenario");
    const marks = tide(scenario);
    expect(marks.swell).toHaveLength(scenario.frames.length);
    expect(marks.lowTides.length).toBeGreaterThan(0);
    for (const i of marks.lowTides) expect(scenario.frames[i]?.step.op).toBe("compact");
  });
});

describe("table health", () => {
  const MB = 1024 * 1024;
  const file = (id: number, megabytes: number): FileBox => [id, megabytes * MB, 1, 0, 0];
  const partitions = [
    { partition: "p=a", files: [file(1, 10)] },
    { partition: "p=b", files: [file(2, 64), file(3, 126), file(4, 200)] },
  ];

  it("is the share of bytes in files of the class at about the target size", () => {
    // 64 and 126 of 400 MiB are in files of 1/2 to 1.5 times the 128 MiB target.
    expect(wellSizedShare(partitions, 128 * MB)).toBeCloseTo(190 / 400, 10);
    // Against a 16 MiB target only the 10 MiB file is.
    expect(wellSizedShare(partitions, 16 * MB)).toBeCloseTo(10 / 400, 10);
  });

  it("has no value for a table without data bytes", () => {
    expect(wellSizedShare([], 128 * MB)).toBeNull();
    expect(wellSizedShare([{ partition: "p=a", files: [] }], 128 * MB)).toBeNull();
    expect(healthValue(null)).toBe("n/a");
    expect(healthNote(null, 128 * MB)).toBe("the table holds no data bytes");
    expect(healthBrief(null)).toBe("no data bytes");
  });

  it("states the value with its unit and the definition of a well-sized file", () => {
    expect(healthValue(0.475)).toBe("47.5%");
    expect(healthBrief(0.475)).toBe("of bytes well-sized");
    expect(healthNote(0.475, 128 * MB)).toBe(
      "of data bytes are in well-sized files (1/2 to 1.5 times the 128 MiB target)",
    );
  });
});
