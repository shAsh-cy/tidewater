// Data honesty (docs/design/REVIEW_RUBRIC.md, items H1 to H3). Every narration sentence and every
// view sentence that states a fact about data is rendered against every published evidence
// document and every sample document, and the fact is checked against a count this file makes
// itself from the raw document. A fixed sentence is listed with the condition under which it is
// true, and that condition is checked for every document. A view sentence that holds a number
// and that no check here claims fails the test, so a new sentence needs a new check.
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { datasetFromDocument, playbackKey } from "./data/dataset";
import type { DocumentKind } from "./data/parse";
import { formatBytes, formatCount, formatDecimal, formatDuration, formatPercent } from "./format/format";
import { frameSnapshots, groupSteps, narrate, narrateFrame } from "./format/narrate";
import type {
  Bundle,
  Cell,
  Frame,
  Mutant,
  Playback,
  Scenario,
  Step,
  TidewaterDocument,
} from "./generated/report";
import { initialState, type AppState, type ViewId } from "./state/store";
import { bundle as sampleBundle, makeHarness, renderApp, validators, type Reply } from "./testing/harness";

// The documents: the published evidence file by file, the published bundle, the sample files, the sample bundle.

function readDocument<K extends DocumentKind>(
  path: string,
  kind: K,
): Extract<TidewaterDocument, { kind: K }> {
  const value: unknown = JSON.parse(readFileSync(path, "utf8"));
  const validator = validators[kind];
  if (!validator(value)) throw new Error(`${path}: ${JSON.stringify(validator.errors)}`);
  return value as Extract<TidewaterDocument, { kind: K }>;
}

function documentsIn(dir: string): Bundle {
  const all = <K extends "scenario" | "playback">(sub: string, kind: K) =>
    readdirSync(resolve(dir, sub))
      .filter((name) => name.endsWith(".json"))
      .sort()
      .map((name) => readDocument(resolve(dir, sub, name), kind));
  return {
    schema_version: "1.0",
    kind: "bundle",
    summary: readDocument(resolve(dir, "summary.json"), "summary"),
    matrix: readDocument(resolve(dir, "matrix.json"), "matrix"),
    cost: readDocument(resolve(dir, "cost.json"), "cost"),
    mutants: readDocument(resolve(dir, "mutants.json"), "mutants"),
    benchmarks: readDocument(resolve(dir, "benchmarks.json"), "benchmarks"),
    soak: readDocument(resolve(dir, "soak.json"), "soak"),
    scenarios: all("scenarios", "scenario"),
    playbacks: all("playbacks", "playback"),
  };
}

const EVIDENCE = resolve(process.cwd(), "../evidence");
const FIXTURES = resolve(process.cwd(), "src/fixtures");

const BUNDLES: readonly (readonly [string, Bundle])[] = [
  ["published evidence files", documentsIn(EVIDENCE)],
  ["published bundle", readDocument(resolve(EVIDENCE, "bundle.json"), "bundle")],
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

/** Share of bytes in files of at least half and under one and a half times the target, or null. */
function wellSized(frame: Frame, target: number): number | null {
  const files = frame.partitions.flatMap((p) => p.files);
  const all = files.reduce((sum, file) => sum + file[1], 0);
  const well = files
    .filter((file) => file[1] / target >= 0.5 && file[1] / target < 1.5)
    .reduce((sum, file) => sum + file[1], 0);
  return all > 0 ? well / all : null;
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

async function show(docs: Bundle, view: ViewId, hero: Partial<AppState["hero"]> = {}) {
  const harness = makeHarness(
    {},
    {
      view,
      reducedMotion: true,
      evidence: datasetFromDocument(docs),
      hero: { ...initialState.hero, ...hero },
    },
  );
  const rendered = renderApp(harness);
  // The views other than the time-lapse are separate chunks; wait until the one asked for is on screen.
  await act(async () => {
    await Promise.all([
      import("./matrix/MatrixView"),
      import("./cost/CostView"),
      import("./teeth/TeethView"),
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

/** The value of a labelled stat of the side panel, for example "Data files" gives "30 files". */
function stat(root: ParentNode, label: string): string {
  const found = [...root.querySelectorAll(".hero__stat")].find(
    (el) => el.querySelector("dt")?.textContent === label,
  );
  if (!found) throw new Error(`no stat ${label}`);
  return (found.querySelector("dd")?.textContent ?? "").trim();
}

function checkHeroFrame(container: HTMLElement, scenario: Scenario, index: number): void {
  const frame = scenario.frames[index];
  if (!frame) throw new Error("no frame");
  const where = `${scenario.name} frame ${String(index + 1)}`;
  const picture = drawn(frame);
  const count = scenario.frames.length;

  // The narration under the picture is the sentence checked above, with its snapshot note.
  const narration = text(container, ".hero__narration");
  const note = /\(([^()]*)\)$/.exec(narration)?.[1] ?? "";
  checkFrameSentence(scenario.frames, index, narration.slice(0, narration.lastIndexOf(" (")), note);

  // The label of the picture.
  const label = container.querySelector("canvas")?.getAttribute("aria-label") ?? "";
  const said = /frame ([\d,]+) of ([\d,]+): ([\d,]+) data files?, (.+?), in ([\d,]+) partitions?\./.exec(
    label,
  );
  expect(said?.slice(1), where).toEqual([
    formatCount(index + 1),
    formatCount(count),
    formatCount(picture.files),
    formatBytes(picture.bytes),
    formatCount(frame.partitions.length),
  ]);

  // The side panel: files and size are those of the picture, the rest are the totals of the frame.
  expect(number(stat(container, "Data files").split(" ")[0]), where).toBe(picture.files);
  expect(stat(container, "Data size"), where).toBe(formatBytes(picture.bytes));
  expect(number(stat(container, "Delete files").split(" ")[0]), where).toBe(frame.totals.delete_files);
  expect(number(stat(container, "Manifests").split(" ")[0]), where).toBe(frame.totals.manifests);
  const maintained = scenario.frames.slice(0, index + 1).some((f) => f.step.lane === "maintainer");
  const ever = scenario.frames.some((f) => f.step.lane === "maintainer");
  for (const [name, requests] of [
    ["Class A", frame.totals.class_a],
    ["Class B", frame.totals.class_b],
  ] as const) {
    const shown = stat(container, name);
    if (requests > 0) expect(number(shown.split(" ")[0]), where).toBe(requests);
    else if (maintained) expect(shown, where).toBe("0 requests");
    else expect(shown, where).toBe(ever ? "none yet" : "none");
  }

  // The gauge: the share of bytes in well-sized files, as a level and as text.
  const share = wellSized(frame, scenario.target_file_size_bytes);
  const gauge = container.querySelector(".hero__panel .tw-gauge");
  if (!gauge) throw new Error("no gauge");
  expect(text(gauge, ".tw-gauge__value"), where).toBe(share === null ? "n/a" : formatPercent(share));
  if (share !== null) {
    // The note is brief; its tooltip says in full what the value is a share of, with the definition.
    expect(text(gauge, ".tw-gauge__note .tw-tooltip__bubble"), where).toBe(
      `At this frame, ${formatPercent(share)} of data bytes are in well-sized files (1/2 to 1.5 times the ${formatBytes(scenario.target_file_size_bytes)} target).`,
    );
    const water = gauge.querySelector(".tw-gauge__water");
    expect(Number(water?.getAttribute("height")) / 40, where).toBeCloseTo(share, 6);
  }

  // The highlighted partition.
  const focus = /^(.*): ([\d,]+) data files?, (.+)$/.exec(text(container, ".hero__focus"));
  const partition = frame.partitions.find((p) => p.partition === focus?.[1]);
  // A partition that holds no file in this frame is not in the frame; the sentence then says 0 files.
  expect(number(focus?.[2]), where).toBe(partition?.files.length ?? 0);
  expect(focus?.[3], where).toBe(formatBytes(partition?.files.reduce((sum, f) => sum + f[1], 0) ?? 0));

  // The partition labels: the file count of each band, and which bands this frame changed.
  const previous = new Map((scenario.frames[index - 1]?.partitions ?? []).map((p) => [p.partition, p.files]));
  const labels = texts(container, ".hero__label");
  expect(labels, where).toEqual(
    frame.partitions.map((p) => {
      const changed = JSON.stringify(p.files) !== JSON.stringify(previous.get(p.partition) ?? []);
      const files = `${formatCount(p.files.length)} ${p.files.length === 1 ? "file" : "files"}`;
      return `${p.partition}${changed ? ", changed in this frame" : ""}${files}`;
    }),
  );

  // The frame counter and the fixed sentences about maintenance.
  expect(text(container, ".hero__controls output"), where).toBe(
    `Frame ${String(index + 1)} of ${String(count)}`,
  );
  const page = container.textContent;
  expect(page.includes("No maintenance ran in this scenario."), where).toBe(!ever);
  expect(page.includes("No maintenance runs in this scenario."), where).toBe(!ever);
}

function checkHeroScenario(container: HTMLElement, scenario: Scenario): void {
  const page = container.textContent;
  expect(page).toContain(`engine ${scenario.engine}, ${scenario.tier} tier`);
  expect(page).toContain(
    `File color: size against the ${formatBytes(scenario.target_file_size_bytes)} target.`,
  );

  // "Well-sized" in the note of the gauge is the one legend class the test above counts with.
  expect(texts(container, ".hero__legend li").filter((item) => item.includes("well-sized"))).toEqual([
    "1/2 to 1.5 times target (well-sized)",
    "1/2 to 1.5 times target (well-sized)",
  ]);

  // The tide timeline: the peak of the files the writers added, and the frames with a compaction.
  const written = scenario.frames.map((f) =>
    f.step.lane === "writer" && DONE.has(f.step.outcome)
      ? (f.step.added_data_files ?? 0) + (f.step.added_delete_files ?? 0)
      : 0,
  );
  const peak = Math.max(0, ...written);
  const compactions = scenario.frames.flatMap((f, i) =>
    f.step.lane === "maintainer" && f.step.op === "compact" && DONE.has(f.step.outcome) ? [i + 1] : [],
  );
  const label = container.querySelector("svg.tide")?.getAttribute("aria-label") ?? "";
  if (peak === 0) expect(label).toContain("the writers added no file in any frame");
  else {
    const said = /the most, ([\d,]+) files?, in frame ([\d,]+)\./.exec(label);
    expect([number(said?.[1]), number(said?.[2])]).toEqual([peak, written.indexOf(peak) + 1]);
  }
  const named = /A compaction committed in frames? (.*)\.$/.exec(label)?.[1] ?? "";
  expect([...named.matchAll(/[\d,]+/g)].map((m) => number(m[0]))).toEqual(compactions);
  expect(label.includes("No compaction committed in this scenario.")).toBe(compactions.length === 0);
  // One tick per frame, and one longer mark per compaction.
  expect(container.querySelectorAll(".tide__tick")).toHaveLength(scenario.frames.length);
  expect(container.querySelectorAll(".tide__tick--low")).toHaveLength(compactions.length);

  // The peak of the sparkline is the largest number of files any frame draws.
  const mostFiles = Math.max(...scenario.frames.map((f) => drawn(f).files));
  expect(text(container, ".hero__spark figcaption")).toBe(
    `Data files per frame (peak ${formatCount(mostFiles)} files)`,
  );

  // The strip gauge is the health of the last frame.
  const last = scenario.frames.at(-1);
  if (!last) throw new Error("no frames");
  const share = wellSized(last, scenario.target_file_size_bytes);
  expect(text(container, ".strip__gauge .tw-gauge__value")).toBe(
    share === null ? "n/a" : formatPercent(share),
  );
}

/** Sentences of the time-lapse that hold a number and are claimed by a check above, or are definitions. */
const HERO_CLAIMED: readonly RegExp[] = [
  /^Frame \d+ of \d+$/,
  /\((?:snapshots? \d+(?: (?:and|to) \d+)?|no new snapshot)\)$/, // the narration, checked per frame
  /^File color: size against the .+ target\./,
  /^(?:under|over|1\/8 to|1\/2 to) .*target(?: \(well-sized\))?$/, // the four size classes of the legend
  /^.*: [\d,]+ data files?, .+$/, // the highlighted partition
  /^Files in .+ \([\d,]+\)$/,
  /^Data files per frame \(peak [\d,]+ files\)$/,
  /^Simulated time: /,
  /^[\w=.-]+(?:, changed in this frame)?[\d,]+ files?$/, // a partition label, checked per frame
  /^(?:frame 1|frame \d+|baseline: 0 files)$/, // the axis of the sparkline
];

describe.each(BUNDLES)("time-lapse view of the %s", (_, docs) => {
  it.each((docs.scenarios ?? []).map((s) => [s.name, s] as const))(
    "%s: every frame",
    async (_name, scenario) => {
      const { container, store } = await show(docs, "timelapse", { scenario: scenario.name });
      checkHeroScenario(container, scenario);
      scenario.frames.forEach((_frame, index) => {
        act(() => {
          store.update((s) => ({ ...s, hero: { ...s.hero, frame: index } }));
        });
        checkHeroFrame(container, scenario, index);
      });
      // Every sentence of the view that holds a number is one a check above reads.
      const hero = container.querySelector("section.hero");
      if (!hero) throw new Error("no hero");
      const unclaimed = texts(
        hero,
        "p, li, figcaption, summary, output, .hero__label, .hero__spark-axis span",
      )
        .filter((sentence) => /\d/.test(sentence))
        .filter((sentence) => !HERO_CLAIMED.some((pattern) => pattern.test(sentence)));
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
    const legend = texts(container, ".matrix__legend li");
    expect(legend).toHaveLength(counts.size);
    for (const [status, count] of counts) {
      const label = STATUS_LABELS[status as Cell["status"]];
      expect(legend.filter((line) => line.startsWith(`${label}${formatCount(count)} cell`))).toHaveLength(1);
    }
    expect(text(container, ".matrix__engines")).toBe(
      `Engines: ${matrix.engines.map((e) => `${e.name} ${e.version}${e.note ? " *" : ""}`).join(", ")}.`,
    );
    const tiers = new Set(matrix.cells.map((c) => c.tier));
    const tierNote = text(container, ".matrix__tiers");
    expect(/Every cell belongs to the (\w+) tier/.exec(tierNote)?.[1]).toBe(
      tiers.size === 1 ? [...tiers][0] : undefined,
    );
    expect(tierNote.includes("Cells belong to two tiers")).toBe(tiers.size > 1);
    // One button per cell, and its label is the status of that cell.
    for (const cell of matrix.cells) {
      const start = `${cell.engine} on ${cell.scenario}, ${cell.tier} tier: ${STATUS_LABELS[cell.status]}`;
      const buttons = [...container.querySelectorAll("button.matrix__cell")].filter((b) =>
        (b.getAttribute("aria-label") ?? "").startsWith(start),
      );
      expect(buttons, start).toHaveLength(1);
    }
    expect(container.querySelectorAll("button.matrix__cell")).toHaveLength(matrix.cells.length);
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
      const panel = container.querySelector(".playback");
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
      const clean = text(panel, ".playback__clean, .playback__violation").includes(
        "No invariant was violated",
      );
      expect(clean).toBe(!violation);
      if (violation) {
        const position = playback.steps.findIndex((s) => s.index === violation.step);
        const said = /violated at step ([\d,]+) of ([\d,]+)$/.exec(
          text(panel, ".playback__violation .tw-state__title"),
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

// Injected bugs, the control searches, the soak run and the evidence strip.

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
  const ran = rows.filter((m) => m.status !== "not_applicable").length;

  it("states the counts of its rows", async () => {
    const { container } = await show(docs, "teeth");
    const summary = text(container, ".teeth__summary");
    const head = /^([\d,]+) of ([\d,]+) injected bugs that ran were detected in at least one search\./.exec(
      summary,
    );
    expect([number(head?.[1]), number(head?.[2])]).toEqual([
      rows.filter((m) => m.status === "ran" && m.detected > 0).length,
      ran,
    ]);
    const same = rows
      .filter((m) => m.status === "ran")
      .every((m) => m.searches === mutants.searches_per_mutant);
    expect(
      summary.includes(`Each ran ${formatCount(mutants.searches_per_mutant)} independent searches`),
    ).toBe(same);
    expect(summary).toContain(`with a budget of ${formatCount(mutants.budget_steps)} steps.`);
    const counts = texts(container, ".teeth__counts li").map((line) => number(/^[\d,]+/.exec(line)?.[0]));
    expect(counts).toEqual([
      of("missed"),
      of("by_decision"),
      of("not_applicable"),
      rows.filter((m) => (m.other ?? 0) > 0).length,
    ]);
    const caption = texts(container, ".tw-table__caption")[0] ?? "";
    const said = /: ([\d,]+) rows? \(([\d,]+) ran, ([\d,]+) not applicable\)/.exec(caption);
    expect(said?.slice(1).map(number)).toEqual([rows.length, ran, of("not_applicable")]);
    // Each row states its own detections and searches.
    for (const m of rows.filter((row) => row.status !== "not_applicable")) {
      const row = [...container.querySelectorAll("tbody tr")].find(
        (tr) => tr.querySelector("th")?.textContent === m.id,
      );
      expect(row?.textContent ?? "", m.id).toContain(
        `${formatCount(m.detected)} of ${formatCount(m.searches)} search`,
      );
    }
    // The strip counts the rows left undetected by decision from the same table.
    const strip = text(container, ".strip");
    expect(stated(strip, /([\d,]+) undetected by decision/)).toBe(of("by_decision"));
  });

  it("reads the control searches as their rows show them", async () => {
    const control = mutants.control;
    if (!control) return;
    const { container } = await show(docs, "teeth");
    const reading = text(container, ".teeth__control > p");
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
      const cells = texts(container, ".teeth__control tbody tr").join(" | ");
      expect(cells).toContain(`${formatCount(w.with_work)} of ${formatCount(w.runs)} run`);
    }
  });

  it("states the soak run as recorded", async () => {
    const soak = docs.soak;
    if (!soak) return;
    const { container } = await show(docs, "teeth");
    const stats = new Map(
      [...container.querySelectorAll(".soak__stats > div")].map((div) => [
        div.querySelector("dt")?.textContent ?? "",
        div.querySelector("dd")?.textContent ?? "",
      ]),
    );
    expect(number(stats.get("Steps"))).toBe(soak.steps);
    expect(number(stats.get("Seeds"))).toBe(soak.seeds);
    expect(number(stats.get("Violations"))).toBe(soak.violations);
    expect(stats.get("Duration")).toBe(formatDuration(soak.seconds * 1000));
    expect(stats.get("Rate")).toBe(`${formatDecimal(soak.steps_per_second)} steps per second`);
  });
});

describe.each(BUNDLES)("evidence strip of the %s", (_, docs) => {
  it("shows each metric as the summary states it", async () => {
    const { container } = await show(docs, "cost");
    const tiles = new Map(
      [...container.querySelectorAll(".strip__tile")].map((tile) => [
        tile.querySelector(".strip__label")?.textContent ?? "",
        (tile.querySelector(".strip__value")?.textContent ?? "").replace(/\s+/g, " "),
      ]),
    );
    const shown: readonly (readonly [string, string])[] = [
      ["seeds_explored", "Seeds explored"],
      ["scenarios_run", "Scenarios run"],
      ["engines_tested", "Engines tested"],
      ["mutants_caught", "Injected bugs caught"],
      ["compaction_vs_floor", "Rewrite time over the floor"],
    ];
    for (const [id, label] of shown) {
      const metric = docs.summary.metrics.find((m) => m.id === id);
      const value = tiles.get(label) ?? "";
      if (metric?.value == null) {
        expect(value, label).toBe("n/a");
        continue;
      }
      if (value === "unavailable") continue; // the file the metric cites holds no rows; the tile says so
      const expected =
        typeof metric.of === "number"
          ? `${formatDecimal(metric.value)} of ${formatDecimal(metric.of)}`
          : formatDecimal(metric.value);
      expect(value.startsWith(`${expected} `), `${label}: ${value}`).toBe(true);
    }
  });
});

// The table-health tile of the strip, in every state a scenario can be in. The tile never shows a
// number without the scenario it was computed from, and never names a file the number did not
// come from.

const HEALTH_FILE = "scenarios/tidewater-fragment-and-heal.json";

async function fetched(overrides: Readonly<Record<string, Reply>>) {
  const harness = makeHarness(overrides, { reducedMotion: true });
  const rendered = renderApp(harness);
  await act(() => harness.controller.start());
  return { ...harness, container: rendered.container };
}

function healthTile(container: HTMLElement): Element {
  const tile = [...container.querySelectorAll(".strip__tile")].find((t) =>
    t.textContent.includes("Table health, last frame"),
  );
  if (!tile) throw new Error("the strip has no table-health tile");
  return tile;
}

function checkHealthTile(tile: Element, scenario: Scenario, source: string): void {
  const last = scenario.frames.at(-1);
  if (!last) throw new Error("no frames");
  const share = wellSized(last, scenario.target_file_size_bytes);
  expect(text(tile, ".tw-gauge__value")).toBe(share === null ? "n/a" : formatPercent(share));
  // The tile names the scenario the number was computed from, by the name the document gives itself.
  expect(text(tile, "[role=tooltip]")).toContain(`In the last frame of the ${scenario.name} time-lapse, `);
  expect(text(tile, ".strip__source")).toBe(source);
}

describe("table-health tile of the strip, state by state", () => {
  const sample = readDocument("src/fixtures/scenarios/fragment-and-heal.json", "scenario");
  const other = readDocument("src/fixtures/scenarios/append-only.json", "scenario");

  it("states the scenario it read and links the file the number came from", async () => {
    const { container } = await fetched({});
    const tile = healthTile(container);
    checkHealthTile(tile, sample, "source: fragment-and-heal.json");
    expect(tile.querySelector("a")?.getAttribute("href")).toBe("/evidence/scenarios/fragment-and-heal.json");
  });

  it("follows the document when a file holds another scenario than its name says", async () => {
    // The file is the one the harness would write for fragment-and-heal, and it holds append-only.
    const { container } = await fetched({ [HEALTH_FILE]: JSON.stringify(other) });
    const tile = healthTile(container);
    // The number and the scenario named are those of the document; the file is the one it was read from.
    checkHealthTile(tile, other, "source: tidewater-fragment-and-heal.json");
    expect(tile.querySelector("a")?.getAttribute("href")).toBe(`/evidence/${HEALTH_FILE}`);
    expect(container.querySelector(".hero h2")?.textContent).toBe(other.title);
  });

  it("shows no number and no file while the scenario loads, is missing, or cannot be read", async () => {
    const states: readonly (readonly [string, Reply, string, string])[] = [
      ["loading", "hang", "loading", "source not read yet"],
      ["missing", "missing", "unavailable", "no scenario to read"],
      ["unreadable", "{ not a report", "unavailable", "no scenario to read"],
    ];
    for (const [state, reply, value, source] of states) {
      const harness = makeHarness(
        { [HEALTH_FILE]: reply, "scenarios/fragment-and-heal.json": reply },
        { reducedMotion: true },
      );
      const { container, unmount } = renderApp(harness);
      void harness.controller.start();
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 20));
      });
      const tile = healthTile(container);
      expect(text(tile, ".strip__value"), state).toBe(value);
      expect(text(tile, ".strip__source"), state).toBe(source);
      expect(tile.textContent, state).not.toMatch(/\d/);
      expect(tile.querySelector("a"), state).toBeNull();
      unmount();
    }
  });

  it("names a report the user opened as the source, and links no published file", async () => {
    const harness = makeHarness({}, { reducedMotion: true });
    const { container } = renderApp(harness);
    await act(() => harness.controller.start());
    const open = (name: string, doc: TidewaterDocument) =>
      act(() =>
        harness.controller.openFile({ name, size: 1, text: () => Promise.resolve(JSON.stringify(doc)) }),
      );
    const report = sampleBundle();
    const scenario = report.scenarios?.[0];
    if (!scenario) throw new Error("the sample bundle has no scenario");
    await open("my-report.json", report);
    expect(text(container, ".strip__title")).toContain("Your report");
    const tile = healthTile(container);
    checkHealthTile(tile, scenario, `your report, ${scenario.name}`);
    expect(tile.querySelector("a")).toBeNull();
    // A report that is one scenario has no summary, so the strip shows no tile and no number at all.
    await open("append-only.json", other);
    expect(container.querySelectorAll(".strip__tile")).toHaveLength(0);
    expect(text(container, ".strip")).not.toMatch(/\d/);
    // Back on the published evidence the tile is that of the published scenario again.
    act(() => {
      harness.controller.backToEvidence();
    });
    checkHealthTile(healthTile(container), sample, "source: fragment-and-heal.json");
  });

  it("follows the scenario the picker selects", async () => {
    const harness = makeHarness({}, { reducedMotion: true });
    const { container } = renderApp(harness);
    await act(() => harness.controller.start());
    await act(async () => {
      harness.controller.selectScenario("append-only");
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    checkHealthTile(healthTile(container), other, "source: append-only.json");
  });
});

// The cost view: the comparison against the floor and the baseline of the what-if panel.

describe.each(BUNDLES)("cost view of the %s", (_, docs) => {
  it("marks a benchmark as met or missed as the document records it", async () => {
    const { container } = await show(docs, "cost");
    const results = docs.benchmarks?.results ?? [];
    const pills = texts(container, ".tw-badge");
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
