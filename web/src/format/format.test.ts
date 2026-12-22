import { describe, expect, it } from "vitest";
import { fixture, published } from "../testing/harness";
import {
  formatBytes,
  formatCount,
  formatDecimal,
  formatPredictionError,
  formatDollars,
  formatDuration,
  formatPercent,
  orNotAvailable,
  plural,
  predictionError,
} from "./format";
import { invariantIds, invariantLabel } from "./invariants";
import { explainingSteps } from "../matrix/explain";
import {
  frameChange,
  frameSnapshots,
  groupSteps,
  narrate,
  narrateFrame,
  rawOutput,
  rowDetail,
  outcomeLabel,
  snapshotNote,
} from "./narrate";
import {
  factWords,
  faultName,
  groupDigits,
  notExercisedSentence,
  plainPlurals,
  plainReferences,
  reasonClauses,
  sentences,
  shortPath,
} from "./prose";
import type { Frame, Step } from "../generated/report";

describe("number formatting", () => {
  it("formats counts and decimals", () => {
    expect(formatCount(1234567)).toBe("1,234,567");
    expect(formatDecimal(1.456)).toBe("1.46");
    expect(formatDecimal(1234.5)).toBe("1,235");
  });

  it("formats bytes in binary units", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1536)).toBe("1.5 KiB");
    expect(formatBytes(128 * 1024 * 1024)).toBe("128 MiB");
    expect(formatBytes(2.5 * 1024 ** 3)).toBe("2.5 GiB");
    expect(formatBytes(1024 ** 5 * 3)).toBe("3,072 TiB");
  });

  it("keeps small dollar amounts visible", () => {
    expect(formatDollars(0)).toBe("$0");
    expect(formatDollars(12.345)).toBe("$12.35");
    expect(formatDollars(0.00041)).toBe("$0.00041");
    expect(formatDollars(-0.5)).toBe("-$0.50");
    expect(formatDollars(0.0000000123)).toBe("$1.2e-8");
  });

  it("uses one precision rule for every dollar amount", () => {
    expect(formatDollars(4.5)).toBe("$4.50");
    expect(formatDollars(1234.5)).toBe("$1,234.50");
    expect(formatDollars(0.36)).toBe("$0.36");
    expect(formatDollars(0.015)).toBe("$0.015");
    expect(formatDollars(0.0004)).toBe("$0.00040");
    expect(formatDollars(0.00028)).toBe("$0.00028");
    expect(formatDollars(0.999)).toBe("$1.00");
  });

  it("formats durations with at most two units", () => {
    expect(formatDuration(250)).toBe("250 ms");
    expect(formatDuration(0)).toBe("0 s");
    expect(formatDuration(30_000)).toBe("30 s");
    expect(formatDuration(60_000)).toBe("1 min");
    expect(formatDuration(90_061_000)).toBe("1 d 1 h");
  });

  it("formats percentages, deltas and plurals", () => {
    expect(formatPercent(0.851)).toBe("85.1%");
    // The definition of the report: 100 * (predicted - measured) / measured.
    expect(formatPredictionError(64, 66)).toBe("-3%");
    expect(formatPredictionError(120, 117)).toBe("+2.6%");
    expect(formatPredictionError(16, 32)).toBe("-50%");
    expect(formatPredictionError(0, 0)).toBe("0%");
    expect(formatPredictionError(3, 0)).toBe("n/a");
    expect(predictionError(256, 323)).toBeCloseTo((100 * (256 - 323)) / 323, 12);
    expect(plural(1, "file")).toBe("1 file");
    expect(plural(2, "file")).toBe("2 files");
    expect(orNotAvailable(null, formatCount)).toBe("n/a");
    expect(orNotAvailable(undefined, formatCount)).toBe("n/a");
    expect(orNotAvailable(5, formatCount)).toBe("5");
  });
});

const base: Step = { index: 9, lane: "maintainer", op: "compact", by: "tidewater", outcome: "committed" };

describe("narration", () => {
  it("narrates a committed write with its snapshot and partition", () => {
    const step: Step = {
      ...base,
      lane: "writer",
      op: "merge",
      by: "DuckDB",
      snapshot_seq: 41,
      partition: "ts_day=2026-12-01",
      added_data_files: 2,
      added_delete_files: 3,
    };
    expect(narrate(step)).toBe("DuckDB merge added 2 data files and 3 delete files in ts_day=2026-12-01");
    expect(snapshotNote(step)).toBe("snapshot 41");
    expect(snapshotNote(base)).toBe("");
  });

  it("narrates a classified refusal with its reason", () => {
    const step: Step = {
      ...base,
      outcome: "validation",
      reason: "a concurrent commit added position deletes for a file in the group",
    };
    expect(narrate(step)).toBe(
      "tidewater compact, validation conflict: a concurrent commit added position deletes for a file in the group",
    );
  });

  it("narrates removals, deletions, phases and violations", () => {
    expect(
      narrate({
        ...base,
        phase: "commit",
        added_data_files: 1,
        removed_data_files: 7,
        removed_delete_files: 1,
        violation: true,
      }),
    ).toBe(
      "tidewater compact (commit phase) added 1 data file and removed 7 data files and 1 delete file. An invariant was violated at this step",
    );
    expect(narrate({ ...base, op: "expire", deleted_objects: 344 })).toBe(
      "tidewater expire deleted 344 objects from storage",
    );
    expect(narrate({ ...base, op: "read", outcome: "ok" })).toBe("tidewater read the table");
  });

  it("says what the operations of the directed scenarios did", () => {
    const harness: Step = { ...base, lane: "storage", by: "harness", outcome: "ok", op: "plant" };
    expect(narrate({ ...harness, reason: "planted stray.parquet" })).toBe(
      "harness put a file that no metadata references into the table's data directory: planted stray.parquet",
    );
    expect(narrate({ ...harness, op: "move-ref" })).toBe("harness moved a tag or branch to another snapshot");
    expect(narrate({ ...harness, op: "drop-ref" })).toBe("harness dropped a tag or branch");
    expect(narrate({ ...harness, op: "rollback" })).toBe("harness rolled main back to an earlier snapshot");
    expect(narrate({ ...harness, op: "neighbour" })).toBe(
      "harness created another table at an overlapping location",
    );
    expect(narrate({ ...harness, op: "hostile" })).toBe(
      "harness left an unreferenced snapshot that names a file by a misleading path",
    );
    // A step that did not succeed keeps the operation name and says how it ended.
    expect(narrate({ ...harness, op: "rollback", outcome: "refused" })).toBe("harness rollback, refused");
  });

  it("keeps tool output out of the sentence and offers it as raw output", () => {
    const failed: Step = { ...base, lane: "maintainer", op: "compact", by: "engine-x", outcome: "failed" };
    const trace = `exit 7; stdout: '' stderr: '${"File x.py, line 1\\n".repeat(5)}pkg.errors.SlotTakenException: slot 4 is taken'`;
    expect(narrate({ ...failed, reason: trace })).toBe("engine-x compact, failed (slot taken)");
    expect(rawOutput({ ...failed, reason: trace })?.split("\n")).toHaveLength(6);
    // The leading clause of a mixed reason is kept when it is a sentence.
    const conflict =
      "0 of 3 group(s) committed; first problem: ValidationConflictError: snapshot 7 added s3://b/wh/t/f.parquet";
    expect(narrate({ ...failed, outcome: "validation", reason: conflict })).toBe(
      "engine-x compact, validation conflict: 0 of 3 groups committed",
    );
    expect(narrate({ ...failed, outcome: "conflict", reason: "x: RetriesExhaustedError: 5 attempts" })).toBe(
      "engine-x compact, commit conflict (retries exhausted)",
    );
    // A success with tool output says what happened from the counts alone.
    const done: Step = {
      ...failed,
      outcome: "committed",
      added_data_files: 2,
      reason: "exit 0; stdout: 'ok' stderr: ''",
    };
    expect(narrate(done)).toBe("engine-x compact added 2 data files");
    expect(rawOutput(done)).toBe("exit 0; stdout: 'ok' stderr: ''");
    // A sentence stays in the narration, with its plural fixed, and is not raw output.
    const plain: Step = { ...done, reason: "deleted 1 orphan file(s), 37 bytes" };
    expect(narrate(plain)).toBe("engine-x compact added 2 data files");
    expect(narrate({ ...plain, reason: "expired 3 snapshot(s), removed 0 ref(s)" })).toBe(
      "engine-x compact added 2 data files: expired 3 snapshots, removed 0 refs",
    );
    expect(narrate({ ...plain, reason: "2 of 2 group(s) committed" })).toBe(
      "engine-x compact added 2 data files",
    );
    expect(narrate({ ...plain, reason: "1 of 2 group(s) committed" })).toBe(
      "engine-x compact added 2 data files: 1 of 2 groups committed",
    );
    expect(rawOutput(plain)).toBeNull();
    expect(rawOutput(base)).toBeNull();
    expect(rawOutput({ ...done, reason: "x".repeat(161) })).toBe("x".repeat(161));
    expect(narrate({ ...failed, reason: "ValueError: bad" })).toBe("engine-x compact, failed");
  });

  it("says in words what a step that changed no file did", () => {
    const ok: Step = { ...base, lane: "maintainer", op: "compact", by: "engine-x", outcome: "ok" };
    expect(narrate({ ...ok, reason: "started" })).toBe("engine-x started a compaction run");
    expect(narrate({ ...ok, op: "orphans", reason: "started" })).toBe(
      "engine-x started an orphan cleanup run",
    );
    expect(narrate({ ...ok, op: "expire", reason: "started" })).toBe(
      "engine-x started a snapshot expiry run",
    );
    expect(narrate({ ...ok, op: "dangling", reason: "started" })).toBe(
      "engine-x started a dangling-delete removal run",
    );
    expect(narrate({ ...ok, phase: "write", reason: "parked at its first write" })).toBe(
      "engine-x compaction paused at its first write (write phase)",
    );
    expect(narrate({ ...ok, op: "upsert", reason: "parked at its first write" })).toBe(
      "engine-x upsert paused at its first write",
    );
    expect(
      narrate({
        ...ok,
        by: "harness",
        op: "ambiguous-commit",
        reason: "armed: ambiguous-commit: the next commit is applied and answered 500",
      }),
    ).toBe("The harness armed a fault: the next commit is applied and answered 500");
    // The report names the engine the fault is aimed at in `by`; the harness is the one that arms it.
    expect(
      narrate({
        ...ok,
        lane: "storage",
        op: "ambiguous-commit",
        reason: "armed: ambiguous-commit: the next commit is applied and answered 500",
      }),
    ).toBe("The harness armed a fault for engine-x: the next commit is applied and answered 500");
    expect(narrate({ ...ok, by: "harness", op: "read", reason: "skipped: no such run in flight" })).toBe(
      "harness skipped this step: no such run in flight",
    );
    expect(narrate({ ...ok, by: "harness", op: "tag", reason: "release" })).toBe(
      "harness created the tag release",
    );
    expect(narrate({ ...ok, by: "harness", op: "branch", reason: "audit" })).toBe(
      "harness created the branch audit",
    );
    expect(narrate({ ...ok, op: "expire" })).toBe("engine-x expire finished");
    expect(narrate({ ...ok, op: "tag", reason: "two words" })).toBe("engine-x tag finished: two words");
  });

  it("narrates clock steps", () => {
    const clock: Step = { ...base, lane: "storage", op: "advance-clock", by: "harness", outcome: "ok" };
    expect(narrate({ ...clock, amount_ms: 60_000 })).toBe("harness advanced the clock by 1 min");
    expect(narrate(clock)).toBe("harness advanced the clock");
  });

  it("labels outcomes, falling back to the raw value", () => {
    expect(outcomeLabel("nothing-to-do")).toBe("nothing to do");
    expect(outcomeLabel("something-new")).toBe("something-new");
  });

  it("says what a reader saw for an affected row", () => {
    expect(rowDetail({ key: "1842", detail: "resurrected", deleted_at_step: 7, seen_at_step: 9 })).toBe(
      "reappears after its delete",
    );
    expect(rowDetail({ key: "7", detail: "missing" })).toBe("is missing");
    expect(rowDetail({ key: "7", detail: "unexpected" })).toBe("appears unexpectedly");
    expect(rowDetail({ key: "7", detail: "changed" })).toBe("has changed");
  });

  it("narrates every step of the sample playbacks without leaving a placeholder", () => {
    for (const name of ["engine-b--race-the-merge", "tidewater--race-the-merge"]) {
      const steps = fixture(`playbacks/${name}.json`, "playback").steps;
      expect(steps.length).toBeGreaterThan(0);
      for (const step of steps) {
        expect(narrate(step)).not.toMatch(/undefined|null|NaN/);
      }
    }
  });
});

describe("invariant names", () => {
  it("names invariants by id", () => {
    expect(invariantLabel("I1")).toBe("I1 (logical content invariant)");
    expect(invariantLabel("reader-disagreement")).toBe("readers disagree");
  });
});

describe("report text as prose", () => {
  it("writes plurals out", () => {
    expect(plainPlurals("2 invented file(s) moved, 1 run(s), I5 in 4 of 4 run(s)")).toBe(
      "2 invented files moved, 1 run, I5 in 4 of 4 runs",
    );
    expect(plainPlurals("ignored option(s) of 1,000 file(s)")).toBe("ignored options of 1,000 files");
  });

  it("names references and drops internal keys", () => {
    expect(plainReferences("Masked by the proof (docs/adr/0035): see docs/adr/0071-one-parser.md")).toBe(
      "Masked by the proof (ADR 0035): see ADR 0071",
    );
    expect(plainReferences("tests/engine/test_proof.py does; a run reads as not_exercised")).toBe(
      "the proof unit test does; a run reads as not exercised",
    );
    expect(
      plainReferences("The subject check (expire:removed-snapshot) reports (not offered: compact)"),
    ).toBe("The subject check reports (not offered: compact)");
  });

  it("splits a reason into its headline and the rest", () => {
    const reason =
      "the subject of the scenario did not occur: not seen: a removal committed a snapshot (dangling:committed), two runs overlapped (maintainers:overlapped>=2); no invariant violated in 48 steps; 1 run(s) ended";
    expect(reasonClauses(reason)).toEqual({
      headline:
        "the subject of the scenario did not occur: not seen: a removal committed a snapshot, two runs overlapped",
      rest: ["no invariant violated in 48 steps", "1 run ended"],
    });
    expect(reasonClauses("")).toEqual({ headline: "", rest: [] });
    expect(factWords(reason, "dangling:committed")).toBe("a removal committed a snapshot");
    expect(factWords(reason, "maintainers:overlapped>=2")).toBe("two runs overlapped");
    expect(factWords(reason, "compact:raced")).toBe("compact raced");
    expect(notExercisedSentence(reason, ["dangling:committed", "maintainers:overlapped>=2"])).toBe(
      "No removal committed a snapshot, and no case of: two runs overlapped, so what this scenario tests did not happen.",
    );
    expect(
      notExercisedSentence("x: not seen: an expiry removed a snapshot (expire:removed)", ["expire:removed"]),
    ).toBe("No expiry removed a snapshot, so what this scenario tests did not happen.");
  });

  it("names faults and shortens paths", () => {
    expect(faultName("applied-500")).toBe("commit applied, answered HTTP 500");
    expect(faultName("applied-dropped")).toBe("commit applied, connection dropped");
    expect(faultName("rejected-early")).toBe("rejected early");
    expect(shortPath("s3://bucket/wh/t/data/ts_day=2025-12-01/00000-0-a.parquet")).toBe(
      "ts_day=2025-12-01/00000-0-a.parquet",
    );
    expect(shortPath("a.parquet")).toBe("a.parquet");
  });

  it("splits a note into sentences and groups digits in labels", () => {
    expect(sentences("One recipe (docs/adr/0043). It ships none; so 7 snapshot(s) differ.")).toEqual([
      "One recipe (ADR 0043).",
      "It ships none.",
      "So 7 snapshots differ.",
    ]);
    expect(sentences("")).toEqual([]);
    expect(groupDigits("Orphan scan over 2373 listed objects (100 found)")).toBe(
      "Orphan scan over 2,373 listed objects (100 found)",
    );
  });
});

describe("time-lapse frames", () => {
  const drawn = (frame: Frame | undefined) =>
    (frame?.partitions ?? []).reduce((sum, partition) => sum + partition.files.length, 0);
  /** The data file count a sentence states after a verb, or 0 when the sentence has no such clause. */
  const stated = (sentence: string, verb: string) =>
    Number(new RegExp(`${verb} ([\\d,]+) data files?`).exec(sentence)?.[1]?.replace(/,/g, "") ?? 0);

  it("narrates, for every frame of the published scenario, the change that the picture shows", () => {
    const { frames } = published("scenarios/tidewater-fragment-and-heal.json", "scenario");
    expect(frames.length).toBeGreaterThan(10);
    frames.forEach((frame, index) => {
      const sentence = narrateFrame(frames, index);
      const change = drawn(frame) - drawn(frames[index - 1]);
      expect(stated(sentence, "(?:added|appended)") - stated(sentence, "removed"), sentence).toBe(change);
      const counted = frameChange(frames, index);
      expect(counted.added - counted.removed, sentence).toBe(change);
    });
  });

  it("says how many commits a frame spans and names their snapshots", () => {
    const { frames } = published("scenarios/tidewater-fragment-and-heal.json", "scenario");
    const healing = frames.findIndex((frame) => frame.step.op === "compact");
    // The compaction committed twice, once per partition; the document keeps one frame for the run.
    expect(frames[healing]?.step).toMatchObject({ added_data_files: 1, removed_data_files: 15 });
    expect(narrateFrame(frames, healing)).toBe(
      "tidewater compact (cleanup phase) added 2 data files and removed 30 data files across 2 commits",
    );
    expect(frameSnapshots(frames, healing)).toBe("snapshots 17 and 18");
    expect(frameSnapshots(frames, 0)).toBe("snapshot 1");
    expect(frameSnapshots(frames, 3)).toBe("snapshot 4");
    expect(frameSnapshots(frames, frames.length - 1)).toBe("no new snapshot");
    expect(narrateFrame(frames, 3)).toBe("writer w0 appended 1 data file");
    expect(narrateFrame(frames, frames.length)).toBe("");
  });

  it("takes the counts from the picture when the step disagrees with it, and keeps a failed step", () => {
    const step: Step = { index: 1, lane: "writer", op: "append", by: "w0", outcome: "committed" };
    const file = (id: number): [number, number, number, number, number] => [id, 10, 1, 0, 0];
    const frame = (ids: number[], more: Partial<Step>): Frame => ({
      step: { ...step, ...more },
      partitions: [{ partition: "p", files: ids.map(file) }],
      totals: {
        data_files: ids.length,
        delete_files: 0,
        manifests: 1,
        bytes: 0,
        class_a: 0,
        class_b: 0,
        free_ops: 0,
      },
    });
    const frames = [
      frame([1, 2], { snapshot_seq: 1, added_data_files: 2 }),
      frame([1, 2, 3, 4], { snapshot_seq: 2, added_data_files: 1 }),
      frame([1, 2, 3, 4], { op: "orphans", by: "tidewater", deleted_objects: 2 }),
      frame([5], {
        snapshot_seq: 6,
        op: "compact",
        by: "tidewater",
        added_data_files: 1,
        removed_data_files: 4,
      }),
      frame([5], { op: "compact", by: "tidewater", outcome: "failed", added_data_files: 9 }),
    ];
    // One commit, but the step counts one file where the picture gained two.
    expect(narrateFrame(frames, 1)).toBe("writer w0 appended 2 data files");
    expect(frameSnapshots(frames, 1)).toBe("snapshot 2");
    // The span is counted from the last frame that committed a snapshot, across a frame that did not.
    expect(frameChange(frames, 3)).toEqual({ added: 1, removed: 4, snapshots: [3, 4, 5, 6] });
    expect(narrateFrame(frames, 3)).toBe(
      "tidewater compact added 1 data file and removed 4 data files across 4 commits",
    );
    expect(frameSnapshots(frames, 3)).toBe("snapshots 3 to 6");
    expect(narrateFrame(frames, 4)).toBe("tidewater compact, failed");
  });
});

describe("repeated steps", () => {
  it("groups consecutive steps that read the same, and never a step with a violation", () => {
    const parked: Step = {
      index: 4,
      lane: "maintainer",
      op: "compact",
      by: "tidewater",
      outcome: "ok",
      phase: "write",
      reason: "parked at its first write",
    };
    const steps: Step[] = [
      { index: 3, lane: "writer", op: "append", by: "w0", outcome: "committed", added_data_files: 1 },
      parked,
      { ...parked, index: 5 },
      { ...parked, index: 6 },
      { ...parked, index: 7, violation: true },
      { ...parked, index: 8, lane: "storage" },
      {
        index: 9,
        lane: "writer",
        op: "append",
        by: "w0",
        outcome: "committed",
        added_data_files: 1,
        snapshot_seq: 2,
      },
      {
        index: 10,
        lane: "writer",
        op: "append",
        by: "w0",
        outcome: "committed",
        added_data_files: 1,
        snapshot_seq: 3,
      },
    ];
    expect(groupSteps(steps).map((group) => [group.first, group.last, group.step.index])).toEqual([
      [0, 0, 3],
      [1, 3, 4],
      [4, 4, 7],
      [5, 5, 8],
      // Two commits that read alike stay two rows.
      [6, 6, 9],
      [7, 7, 10],
    ]);
    expect(groupSteps(steps)[1]?.text).toBe("tidewater compaction paused at its first write (write phase)");
    expect(groupSteps([])).toEqual([]);
  });
});
describe("review round 7 rules", () => {
  const step: Step = { index: 1, lane: "writer", op: "append", by: "w0", outcome: "committed" };

  it("names a harness writer as a writer and reads an append as one verb", () => {
    expect(narrate({ ...step, added_data_files: 2 })).toBe("writer w0 appended 2 data files");
    expect(narrate({ ...step, by: "duckdb", added_data_files: 1 })).toBe("duckdb appended 1 data file");
    expect(narrate({ ...step, added_data_files: 1, added_delete_files: 1 })).toBe(
      "writer w0 append added 1 data file and 1 delete file",
    );
    expect(narrate({ ...step, op: "delete", added_delete_files: 2 })).toBe(
      "writer w0 delete added 2 delete files",
    );
  });

  it("finds the steps that explain why the published zamboni cell was not exercised", () => {
    const matrix = published("matrix.json", "matrix");
    const cell = matrix.cells.find((c) => c.engine === "zamboni" && c.scenario === "merge-pressure");
    const playback = published("playbacks/zamboni-merge-pressure.json", "playback");
    expect(cell?.missing).toEqual(["dangling:committed"]);
    const explained = explainingSteps(playback, cell ?? null);
    const outcomes = explained.map((index) => playback.steps.find((s) => s.index === index)?.outcome);
    // The two dangling-delete runs, each of which ended with nothing to do.
    expect(outcomes).toEqual(["nothing-to-do", "nothing-to-do"]);
    expect(explained.map((index) => playback.steps.findIndex((s) => s.index === index) + 1)).toEqual([
      23, 43,
    ]);
  });

  it("explains nothing for a pass, the violating step for a violation, and falls back in order", () => {
    const playback = fixture("playbacks/tidewater--race-the-merge.json", "playback");
    const matrix = fixture("matrix.json", "matrix");
    const cell = matrix.cells.find((c) => c.engine === "tidewater" && c.scenario === "race-the-merge");
    if (!cell) throw new Error("the matrix fixture changed shape");
    expect(explainingSteps(playback, cell)).toEqual([]);
    expect(explainingSteps(playback, null)).toEqual([]);
    const idle = { ...cell, status: "not_exercised" as const };
    expect(explainingSteps(playback, { ...idle, missing: ["compact:raced"] })).toEqual([8, 9]);
    expect(explainingSteps(playback, { ...idle, missing: ["expire:removed-snapshot"] })).toEqual([11]);
    expect(explainingSteps(playback, idle)).toEqual([11]);
    // Only runs that began: the steps of the named operation are taken as they are.
    const begun = {
      ...playback,
      steps: playback.steps.filter((s) => s.lane !== "maintainer" || s.outcome === "ok"),
    };
    expect(explainingSteps(begun, { ...idle, missing: ["compact:raced"] })).toEqual([5]);
    expect(explainingSteps(begun, { ...idle, missing: ["x:y"] })).toEqual([5]);
    const none = { ...playback, steps: playback.steps.filter((s) => s.lane !== "maintainer") };
    expect(explainingSteps(none, idle)).toEqual([]);
    const violated = fixture("playbacks/engine-b--race-the-merge.json", "playback");
    expect(explainingSteps(violated, idle)).toEqual([8]);
  });

  it("meters no request before the first maintenance run, in the published scenario and in the samples", () => {
    const scenarios = [
      published("scenarios/tidewater-fragment-and-heal.json", "scenario"),
      fixture("scenarios/fragment-and-heal.json", "scenario"),
      fixture("scenarios/merge-pressure.json", "scenario"),
      fixture("scenarios/append-only.json", "scenario"),
    ];
    for (const scenario of scenarios) {
      const first = scenario.frames.findIndex((frame) => frame.step.lane === "maintainer");
      const before = first < 0 ? scenario.frames : scenario.frames.slice(0, first);
      expect(before.length, scenario.name).toBeGreaterThan(0);
      for (const frame of before) {
        expect([frame.totals.class_a, frame.totals.class_b], scenario.name).toEqual([0, 0]);
      }
    }
  });
});

describe("invariant ids", () => {
  it("lists ids in the order of the key, whatever order the report gives", () => {
    expect(invariantIds(["I7", "I1", "I5"])).toBe("I1, I5, I7");
    expect(invariantIds(["I3", "reader-disagreement", "I2"])).toMatch(/^I2, I3, /);
    expect(invariantIds([])).toBe("none");
  });
});
