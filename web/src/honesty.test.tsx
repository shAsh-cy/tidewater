// Data honesty (docs/design/REVIEW_RUBRIC.md, items H1 to H3). Every narration sentence and every
// view sentence that states a fact about data is rendered against every published evidence
// document and every sample document, and the fact is checked against a count this file makes
// itself from the raw document. A fixed sentence is listed with the condition under which it is
// true, and that condition is checked for every document. A view sentence that holds a number
// and that no check here claims fails the test, so a new sentence needs a new check.
import { readdirSync } from "node:fs";
import { resolve } from "node:path";
import { act } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { mistakeWords } from "./bugs/words";
import { datasetFromDocument, playbackKey } from "./data/dataset";
import { formatBytes, formatCount, formatDecimal, formatDuration } from "./format/format";
import { frameSnapshots, groupSteps, narrate, narrateFrame } from "./format/narrate";
import type { Bundle, Cell, Frame, Mutant, Playback, Scenario, Step } from "./generated/report";
import { initialState, type AppState, type ViewId } from "./state/store";
import { bundle as sampleBundle, makeHarness, readValidated, renderApp } from "./testing/harness";

// The documents: the published evidence file by file, the published bundle, the sample files, the sample bundle.

function documentsIn(dir: string): Bundle {
  const all = <K extends "scenario" | "playback">(sub: string, kind: K) =>
    readdirSync(resolve(dir, sub))
      .filter((name) => name.endsWith(".json"))
      .sort()
      .map((name) => readValidated(resolve(dir, sub), name, kind));
  return {
    schema_version: "1.0",
    kind: "bundle",
    summary: readValidated(dir, "summary.json", "summary"),
    matrix: readValidated(dir, "matrix.json", "matrix"),
    cost: readValidated(dir, "cost.json", "cost"),
    mutants: readValidated(dir, "mutants.json", "mutants"),
    benchmarks: readValidated(dir, "benchmarks.json", "benchmarks"),
    soak: readValidated(dir, "soak.json", "soak"),
    scenarios: all("scenarios", "scenario"),
    playbacks: all("playbacks", "playback"),
  };
}

const EVIDENCE = resolve(process.cwd(), "../evidence");
const FIXTURES = resolve(process.cwd(), "src/fixtures");

const BUNDLES: readonly (readonly [string, Bundle])[] = [
  ["published evidence files", documentsIn(EVIDENCE)],
  ["published bundle", readValidated(EVIDENCE, "bundle.json", "bundle")],
  ["sample files", documentsIn(FIXTURES)],
  ["sample bundle", sampleBundle()],
];

// Counting from the raw documents, without the code under test.

const DONE = new Set(["committed", "ok"]);

function fileIds(frame: Frame | undefined): Set<number> {
  return new Set((frame?.partitions ?? []).flatMap((p) => p.files.map((file) => file[0])));
}

function drawn(frame: Frame): { files: number; bytes: number } {
  const files = frame.partitions.flatMap((p) => p.files);
  return { files: files.length, bytes: files.reduce((sum, file) => sum + file[1], 0) };
}

function number(text: string | undefined): number {
  return Number((text ?? "").replace(/,/g, ""));
}

/** The number a pattern captures in a text, or 0 when the text does not say it. */
function stated(text: string, pattern: RegExp): number {
  const match = pattern.exec(text);
  return match ? number(match[1]) : 0;
}

const ADDED_DATA = /(?:added|appended) ([\d,]+) data files?/;
const REMOVED_DATA = /removed ([\d,]+) data files?/;
const ADDED_DELETES = /added (?:[\d,]+ data files? and )?([\d,]+) delete files?/;
const REMOVED_DELETES = /removed (?:[\d,]+ data files? and )?([\d,]+) delete files?/;
const DELETED_OBJECTS = /deleted ([\d,]+) objects? from storage/;

function snapshotsBefore(frames: readonly Frame[], index: number): number | undefined {
  return frames
    .slice(0, index)
    .map((frame) => frame.step.snapshot_seq)
    .findLast((seq): seq is number => typeof seq === "number");
}

/** Checks one narrated frame against the picture of the frame and the fields of its step. */
function checkFrameSentence(frames: readonly Frame[], index: number, sentence: string, note: string): void {
  const frame = frames[index];
  if (!frame) throw new Error("no frame");
  const step = frame.step;
  const now = fileIds(frame);
  const before = fileIds(frames[index - 1]);
  const added = [...now].filter((id) => !before.has(id)).length;
  const removed = [...before].filter((id) => !now.has(id)).length;
  const where = `frame ${String(index + 1)}: "${sentence}"`;
  if (index > 0 && DONE.has(step.outcome)) {
    // The data file counts of the sentence are the change in the picture.
    expect(stated(sentence, ADDED_DATA), where).toBe(added);
    expect(stated(sentence, REMOVED_DATA), where).toBe(removed);
  } else {
    // The first frame and a step that did not succeed are told by the step alone.
    expect(stated(sentence, ADDED_DATA), where).toBe(
      DONE.has(step.outcome) ? (step.added_data_files ?? 0) : 0,
    );
    expect(stated(sentence, REMOVED_DATA), where).toBe(
      DONE.has(step.outcome) ? (step.removed_data_files ?? 0) : 0,
    );
  }
  if (step.partition) expect(sentence, where).toContain(` in ${step.partition}`);
  // The snapshots the note names are the ones committed since the frame before.
  const seq = step.snapshot_seq;
  if (typeof seq !== "number") {
    expect(note, where).toBe("no new snapshot");
    expect(sentence, where).not.toMatch(/across \d+ commits/);
    return;
  }
  const last = snapshotsBefore(frames, index);
  const first = index > 0 && last !== undefined && last < seq ? last + 1 : seq;
  const numbers = [...note.matchAll(/\d+/g)].map((m) => Number(m[0]));
  expect(numbers.at(-1), where).toBe(seq);
  expect(numbers[0], where).toBe(first);
  const commits = seq - first + 1;
  const spans = index > 0 && DONE.has(step.outcome) && commits > 1;
  expect(stated(sentence, /across (\d+) commits/), where).toBe(
    spans && sentence.includes("across") ? commits : 0,
  );
}

/**
 * Steps that the sentence tells without their file counts: creating a tag or a branch, and a run
 * that started or paused. The published playbacks carry counts on some of these (a tag step with
 * one added data file, a paused expiry with deleted objects), which the sentence leaves out. It
 * must still not state a count the step does not carry.
 */
function toldWithoutCounts(step: Step): boolean {
  const reason = step.reason ?? "";
  return (
    step.outcome === "ok" &&
    (step.op === "tag" ||
      step.op === "branch" ||
      reason === "started" ||
      reason === "parked at its first write")
  );
}

/** Checks the sentence of one playback step against the fields of the step. */
function checkStepSentence(step: Step, sentence: string): void {
  const where = `step ${String(step.index)}: "${sentence}"`;
  const done = DONE.has(step.outcome);
  const facts: readonly (readonly [RegExp, number | null | undefined])[] = [
    [ADDED_DATA, step.added_data_files],
    [REMOVED_DATA, step.removed_data_files],
    [ADDED_DELETES, step.added_delete_files],
    [REMOVED_DELETES, step.removed_delete_files],
    [DELETED_OBJECTS, step.deleted_objects],
  ];
  for (const [pattern, field] of facts) {
    const said = stated(sentence, pattern);
    // A count the sentence states is the count of the step, and a step that succeeded states all of its counts.
    if (said !== 0 || (done && !toldWithoutCounts(step))) expect(said, where).toBe(done ? (field ?? 0) : 0);
  }
  expect(sentence.includes("An invariant was violated at this step"), where).toBe(Boolean(step.violation));
  if (step.op === "advance-clock" && step.amount_ms !== undefined) {
    expect(sentence, where).toContain(`advanced the clock by ${formatDuration(step.amount_ms)}`);
  }
}

describe.each(BUNDLES)("narration of the %s", (_, docs) => {
  const scenarios = docs.scenarios ?? [];
  const playbacks = docs.playbacks ?? [];

  it("has documents to narrate", () => {
    expect(scenarios.length).toBeGreaterThan(0);
    expect(playbacks.length).toBeGreaterThan(0);
  });

  it.each(scenarios.map((s) => [s.name, s] as const))("time-lapse %s: every frame", (_name, scenario) => {
    scenario.frames.forEach((_frame, index) => {
      checkFrameSentence(
        scenario.frames,
        index,
        narrateFrame(scenario.frames, index),
        frameSnapshots(scenario.frames, index),
      );
    });
  });

  it.each(playbacks.map((p) => [playbackKey(p), p] as const))(
    "playback %s: every step",
    (_name, playback) => {
      for (const step of playback.steps) checkStepSentence(step, narrate(step));
      // A row that stands for several steps says so only when each of them reads the same.
      for (const group of groupSteps(playback.steps)) {
        for (const step of playback.steps.slice(group.first, group.last + 1)) {
          expect(narrate(step)).toBe(group.text);
        }
      }
    },
  );
});

// The views, rendered with a set of documents as the published evidence.

async function show(docs: Bundle, view: ViewId, lapse: Partial<AppState["lapse"]> = {}) {
  const harness = makeHarness(
    {},
    {
      view,
      reducedMotion: true,
      evidence: datasetFromDocument(docs),
      lapse: { ...initialState.lapse, ...lapse },
    },
  );
  const rendered = renderApp(harness);
  // The views other than the time-lapse are separate chunks; wait until the one asked for is on screen.
  await act(async () => {
    await Promise.all([
      import("./basin/LapseView"),
      import("./matrix/MatrixView"),
      import("./cost/CostView"),
      import("./bugs/BugsView"),
    ]);
  });
  return { ...harness, container: rendered.container };
}

function text(root: ParentNode, selector: string): string {
  const element = root.querySelector(selector);
  if (!element) throw new Error(`nothing matches ${selector}`);
  return element.textContent.replace(/\s+/g, " ").trim();
}

function texts(root: ParentNode, selector: string): string[] {
  return [...root.querySelectorAll(selector)].map((el) => el.textContent.replace(/\s+/g, " ").trim());
}

function checkLapseFrame(container: HTMLElement, scenario: Scenario, index: number): void {
  const frame = scenario.frames[index];
  if (!frame) throw new Error("no frame");
  const where = `${scenario.name} frame ${String(index + 1)}`;
  const picture = drawn(frame);
  const files = `${formatCount(picture.files)} ${picture.files === 1 ? "file" : "files"}`;
  expect(text(container, ".lapse__count"), where).toBe(
    `${String(index + 1)} of ${String(scenario.frames.length)}`,
  );

  // The sentence under the picture: what came and went, and what a query opens now.
  const now = fileIds(frame);
  const before = fileIds(scenario.frames[index - 1]);
  const came = [...now].filter((id) => !before.has(id)).length;
  const went = [...before].filter((id) => !now.has(id)).length;
  const told = text(container, ".lapse__tell");
  expect(told, where).toContain(`A query over the whole table now opens ${files}`);
  expect(told.includes("the delete files that apply"), where).toBe(
    frame.partitions.some((p) => p.files.some((file) => file[4] > 0)),
  );
  const added = stated(told, /added ([\d,]+) (?:small |well-sized )?files?/);
  const replaced = /replaced ([\d,]+) .*?files? with ([\d,]+) /.exec(told);
  const removed = stated(told, /removed ([\d,]+) (?:small |well-sized )?files?/);
  if (replaced) expect([number(replaced[1]), number(replaced[2])], where).toEqual([went, came]);
  else if (came > 0) expect(added, where).toBe(came);
  else expect(removed, where).toBe(went);
  const deleted = stated(told, /deleted ([\d,]+) files? that/);
  if (deleted > 0) expect(deleted, where).toBe(frame.step.deleted_objects);
  const deletes = /(?:and|adding) ([\d,]+) delete files?/.exec(told)?.[1];
  if (deletes !== undefined) expect(number(deletes), where).toBe(frame.step.added_delete_files);

  // Each partition with its files and bytes. One without a file is not in the frame.
  const notes = texts(container, ".lapse__names span");
  const names = [...new Set(scenario.frames.flatMap((f) => f.partitions.map((p) => p.partition)))].sort();
  expect(notes, where).toHaveLength(names.length);
  names.forEach((name, k) => {
    const held = frame.partitions.find((p) => p.partition === name)?.files ?? [];
    const count = `${formatCount(held.length)} ${held.length === 1 ? "file" : "files"}`;
    const bytes = held.reduce((sum, file) => sum + file[1], 0);
    expect(notes[k], `${where} ${name}`).toBe(
      held.length === 0 ? "no files yet" : `${count}, ${formatBytes(bytes)}`,
    );
  });

  // The picked partition file by file.
  const picked =
    names[
      [...container.querySelectorAll(".lapse__names button")].findIndex(
        (button) => button.getAttribute("aria-pressed") === "true",
      )
    ];
  const listed = frame.partitions.find((p) => p.partition === picked)?.files ?? [];
  const rows = [...container.querySelectorAll(".moment tbody tr")].map((row) => texts(row, "th, td"));
  expect(rows, where).toEqual(
    listed.map(([id, bytes, ...counts]) => [String(id), formatBytes(bytes), ...counts.map(formatCount)]),
  );

  // The totals, the requests and the record.
  const [table = "", requests = "", record = ""] = texts(container, ".moment__words p");
  expect(table, where).toContain(`${formatCount(picture.files)} data file`);
  expect(table, where).toContain(formatBytes(picture.bytes));
  expect(stated(table, /([\d,]+) delete files?/), where).toBe(frame.totals.delete_files);
  expect(stated(table, /([\d,]+) manifests?/), where).toBe(frame.totals.manifests);
  const maintained = (frames: readonly Frame[]) => frames.some((f) => f.step.lane === "maintainer");
  if (!maintained(scenario.frames)) expect(requests, where).toBe("No maintenance ran in this scenario.");
  else if (!maintained(scenario.frames.slice(0, index + 1)))
    expect(requests, where).toBe("Maintenance has not run yet.");
  else {
    expect(stated(requests, /sent ([\d,]+) write/), where).toBe(frame.totals.class_a);
    expect(stated(requests, /([\d,]+) read requests?/), where).toBe(frame.totals.class_b);
  }
  expect(record, where).toContain(`Engine ${scenario.engine}, ${scenario.tier} tier.`);
  const narration = text(container, ".moment__record");
  const note = /\(([^()]*)\)$/.exec(narration)?.[1] ?? "";
  checkFrameSentence(scenario.frames, index, narration.slice(0, narration.lastIndexOf(" (")), note);
}

/** Sentences of the time-lapse that hold a number and are read by a check above, or come from the document. */
const LAPSE_CLAIMED: readonly RegExp[] = [
  /A query over the whole table now opens [\d,]+ files?/,
  /^Too small: under half the .+ target/,
  /^The whole table has /,
  /^Maintenance has sent /,
  /^From the record, /,
];

describe.each(BUNDLES)("time-lapse view of the %s", (_, docs) => {
  it.each((docs.scenarios ?? []).map((s) => [s.name, s] as const))(
    "%s: every frame",
    async (_name, scenario) => {
      const { container, store } = await show(docs, "timelapse", { scenario: scenario.name });
      expect(text(container, "h1")).toBe(scenario.title);
      expect(text(container, ".lapse__key")).toContain(
        `under half the ${formatBytes(scenario.target_file_size_bytes)} target`,
      );
      scenario.frames.forEach((_frame, index) => {
        act(() => {
          store.update((s) => ({ ...s, lapse: { ...s.lapse, frame: index } }));
        });
        checkLapseFrame(container, scenario, index);
      });
      // Every sentence of the view that holds a number is one a check above reads.
      const unclaimed = texts(container, "main p")
        .filter((sentence) => /\d/.test(sentence) && sentence !== scenario.description?.trim())
        .filter((sentence) => !LAPSE_CLAIMED.some((pattern) => pattern.test(sentence)));
      expect(unclaimed).toEqual([]);
    },
  );
});

// The conformance matrix and its playbacks.

const STATUS_LABELS: Readonly<Record<Cell["status"], string>> = {
  pass: "Pass",
  finding: "Finding",
  unsupported: "Unsupported",
  observed: "Observed",
  not_exercised: "Not exercised",
  not_run: "Not run",
};

describe.each(BUNDLES)("matrix view of the %s", (_, docs) => {
  const matrix = docs.matrix;
  if (!matrix) throw new Error("no matrix");

  it("counts its cells per status, names its engines and its tiers", async () => {
    const { container } = await show(docs, "matrix");
    const counts = new Map<string, number>();
    for (const cell of matrix.cells) counts.set(cell.status, (counts.get(cell.status) ?? 0) + 1);
    // The sentence above the table and the key below it both state the counts.
    const lead = text(container, ".view__head p");
    const key = texts(container, ".results li");
    expect(key).toHaveLength(counts.size);
    for (const [status, count] of counts) {
      const label = STATUS_LABELS[status as Cell["status"]];
      expect(key.filter((line) => line.startsWith(`${label}, ${formatCount(count)} run`))).toHaveLength(1);
      expect(lead).toContain(`${formatCount(count)} ${label.toLowerCase()}`);
    }
    expect(texts(container, ".engines dt")).toEqual(matrix.engines.map((e) => `${e.name} ${e.version}`));
    const tiers = new Set(matrix.cells.map((c) => c.tier));
    expect(
      texts(container, "#reading .source")
        .map((line) => /^The runs of the (\w+) tier/.exec(line)?.[1])
        .sort(),
    ).toEqual([...tiers].sort());
    // One square per cell, with its status. A pending report has nothing to open and says no more.
    const pending = matrix.cells.filter((cell) => cell.disclosure === "pending");
    for (const cell of matrix.cells.filter((one) => !pending.includes(one))) {
      const start = `${cell.engine} on ${cell.scenario}, ${cell.tier} tier: ${STATUS_LABELS[cell.status]}`;
      const buttons = [...container.querySelectorAll(".runs button")].filter((b) =>
        (b.getAttribute("aria-label") ?? "").startsWith(start),
      );
      expect(buttons, start).toHaveLength(1);
    }
    expect(container.querySelectorAll(".runs button")).toHaveLength(matrix.cells.length - pending.length);
    expect(texts(container, ".runs span.square").filter((said) => said.includes("pending"))).toHaveLength(
      pending.length,
    );
  });

  it('"a cell that did not run says why": every cell that did not run carries a reason', () => {
    for (const cell of matrix.cells.filter((c) => c.status === "not_run" || c.status === "unsupported")) {
      expect(cell.reason.trim(), `${cell.engine} on ${cell.scenario}`).not.toBe("");
    }
  });

  it.each((docs.playbacks ?? []).map((p) => [playbackKey(p), p] as const))(
    "playback %s: the headline, the step count and the violating step",
    async (_name, playback: Playback) => {
      const { container, store } = await show(docs, "matrix");
      act(() => {
        store.update((s) => ({ ...s, matrix: { cell: playback, step: null } }));
      });
      const panel = container.querySelector(".run");
      if (!panel) throw new Error("no playback panel");
      const page = panel.textContent;
      if (playback.steps.length === 0) {
        expect(page).toContain("This playback has no steps");
        return;
      }
      expect(page).toContain(`${formatCount(playback.steps.length)} steps`);
      expect(page).toContain(`${playback.tier} tier`);
      if (playback.seed !== undefined) expect(page).toContain(`seed ${String(playback.seed)}`);
      const violation = playback.violation;
      expect(page.includes("The table is wrong")).toBe(
        Boolean(violation) && page.includes("violated at step"),
      );
      expect(Boolean(panel.querySelector(".run__violation"))).toBe(Boolean(violation));
      if (violation) {
        const position = playback.steps.findIndex((s) => s.index === violation.step);
        const said = /violated at step ([\d,]+) of ([\d,]+)$/.exec(
          text(panel, ".run__violation .state__title"),
        );
        if (position < 0) expect(page).toContain("at a step this playback does not hold");
        else expect([number(said?.[1]), number(said?.[2])]).toEqual([position + 1, playback.steps.length]);
      }
      // The slider names the step on screen by its place in the list.
      const slider = panel.querySelector('input[type="range"]');
      const at = /^Step (\d+) of (\d+)$/.exec(slider?.getAttribute("aria-valuetext") ?? "");
      expect(Number(at?.[2])).toBe(playback.steps.length);
      expect(Number(at?.[1])).toBeGreaterThanOrEqual(1);
      expect(Number(at?.[1])).toBeLessThanOrEqual(playback.steps.length);
    },
  );
});

// Injected bugs, the control searches, and the soak run.

function outcomeOf(m: Mutant): "missed" | "by_decision" | "not_applicable" | "detected" {
  if (m.status === "not_applicable") return "not_applicable";
  if (m.detected > 0 && m.detected >= (m.required ?? 1)) return "detected";
  const decided = m.required === undefined ? Boolean(m.decision) : m.required === 0;
  return m.detected === 0 && decided ? "by_decision" : "missed";
}

describe.each(BUNDLES)("injected-bug view of the %s", (_, docs) => {
  const mutants = docs.mutants;
  if (!mutants) throw new Error("no mutants");
  const rows = mutants.mutants;
  const of = (kind: string) => rows.filter((m) => outcomeOf(m) === kind).length;

  it("states the counts of its rows", async () => {
    const { container } = await show(docs, "bugs");
    const lead = text(container, ".view__head p");
    const planted = rows.length - of("not_applicable");
    expect(stated(lead, /Of ([\d,]+) bugs?:/)).toBe(planted);
    // A bug that was caught less often than required is a miss and is not among the caught.
    expect(stated(lead, /([\d,]+) caught/)).toBe(of("detected"));
    expect(stated(lead, /([\d,]+) not caught/)).toBe(of("by_decision"));
    expect(stated(lead, /([\d,]+) missed/)).toBe(of("missed"));
    expect(text(container, "main")).toContain(
      `Each search may take ${formatCount(mutants.budget_steps)} steps.`,
    );
    const shown = [...container.querySelectorAll(".bug")];
    expect(shown).toHaveLength(rows.length);
    for (const m of rows) {
      const row = shown.find((one) => one.querySelector("summary span")?.textContent === ` of ${m.id}`);
      if (!row) throw new Error(`no row for ${m.id}`);
      const result = text(row, ".bug__result p");
      if (outcomeOf(m) === "not_applicable") {
        expect(result, m.id).toBe("Does not apply to this engine");
        continue;
      }
      const all = `${formatCount(m.searches)} search`;
      expect(result, m.id).toContain(
        outcomeOf(m) === "by_decision"
          ? `Not caught in any of ${all}`
          : `aught in ${formatCount(m.detected)} of ${all}`,
      );
      // "Each with a written reason" holds for every one of them, and the marks are the searches.
      if (outcomeOf(m) === "by_decision") expect(m.decision?.trim(), m.id).toBeTruthy();
      expect(row.querySelectorAll(".mark"), m.id).toHaveLength(m.searches);
      expect(row.querySelectorAll(".mark--detected"), m.id).toHaveLength(m.detected);
      expect(row.textContent, m.id).toContain(m.mistake);
      // The check said to have caught the bug is one that spoke up, by the document.
      const said = texts(row, ".bug__checks strong");
      const caught = m.expected.filter((id) => m.fired.includes(id));
      expect(said, m.id).toHaveLength(m.detected > 0 ? caught.length : m.expected.length);
    }
  });

  it("has plain words for every published bug that is not a pair", () => {
    for (const m of rows)
      if (!m.mistake.includes("Sample")) expect(mistakeWords(m), m.id).not.toBe(`${m.mistake}.`);
  });

  it("reads the control searches as their rows show them", async () => {
    const control = mutants.control;
    if (!control) return;
    const { container } = await show(docs, "bugs");
    const reading = text(container, "#control .reading__text");
    const head = /no bug injected: ([\d,]+) search(?:es)?, ([\d,]+) violations?\./.exec(reading);
    expect([number(head?.[1]), number(head?.[2])]).toEqual([control.searches, control.violations]);
    const known = ["compact", "dangling", "expire", "orphans"];
    const work = new Map(control.work.map((w) => [w.op, w]));
    const ops = [...new Set([...control.work.map((w) => w.op), ...known])];
    const worked = ops.filter((op) => (work.get(op)?.with_work ?? 0) > 0);
    // The conclusion that nothing was idle is stated only when every operation had work.
    expect(reading.includes("Every maintenance operation had work to do in some of its runs")).toBe(
      worked.length === ops.length,
    );
    expect(reading.includes("so the clean result is not an idle one")).toBe(
      worked.length === ops.length && control.violations === 0,
    );
    // An operation without work, or without a finished run, is named as saying nothing.
    expect((reading.match(/had no work in any of its/g) ?? []).length).toBe(
      ops.filter((op) => (work.get(op)?.runs ?? 0) > 0 && (work.get(op)?.with_work ?? 0) === 0).length,
    );
    expect((reading.match(/did not finish a run in these searches/g) ?? []).length).toBe(
      ops.filter((op) => (work.get(op)?.runs ?? 0) === 0).length,
    );
    for (const w of control.work.filter((item) => item.runs > 0)) {
      const cells = texts(container, "#control tbody tr").join(" | ");
      expect(cells).toContain(`${formatCount(w.with_work)} of ${formatCount(w.runs)} run`);
    }
  });

  it("states the soak run as recorded", async () => {
    const soak = docs.soak;
    if (!soak) return;
    const { container } = await show(docs, "bugs");
    const stats = new Map(
      [...container.querySelectorAll("#soak .facts > div")].map((div) => [
        div.querySelector("dt")?.textContent ?? "",
        div.querySelector("dd")?.textContent ?? "",
      ]),
    );
    expect(number(stats.get("Steps"))).toBe(soak.steps);
    expect(number(stats.get("Seeds"))).toBe(soak.seeds);
    expect(number(stats.get("Violations"))).toBe(soak.violations);
    expect(stats.get("Duration")).toBe(formatDuration(soak.seconds * 1000));
    expect(stats.get("Speed")).toBe(`${formatDecimal(soak.steps_per_second)} steps per second`);
  });
});

// The cost view: the comparison against the floor and the baseline of the what-if panel.

describe.each(BUNDLES)("cost view of the %s", (_, docs) => {
  it("marks a benchmark as met or missed as the document records it", async () => {
    const { container } = await show(docs, "cost");
    const results = docs.benchmarks?.results ?? [];
    const pills = texts(container, "#benchmarks td");
    expect(pills.filter((pill) => pill.startsWith("met (")).length).toBe(
      results.filter((r) => r.met === true).length,
    );
    expect(pills.filter((pill) => pill.startsWith("missed (")).length).toBe(
      results.filter((r) => r.met === false).length,
    );
    // A result measured against the floor is met exactly when its ratio is within its target.
    for (const result of results) {
      const { ratio_to_floor: ratio, target_ratio: goal, met: recorded } = result;
      if (typeof ratio !== "number" || typeof goal !== "number" || typeof recorded !== "boolean") continue;
      if (result.floor) expect(ratio <= goal, result.id).toBe(recorded);
    }
  });
});
