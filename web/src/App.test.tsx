import { act, cleanup, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it } from "vitest";
import {
  bundle,
  fixture,
  fixtureText,
  makeHarness,
  renderApp,
  reportFile,
  type Harness,
  type Reply,
} from "./testing/harness";
import type { Dataset } from "./data/dataset";
import { selectScenario } from "./state/actions";
import { scrolledIntoView } from "./testing/setup";

// The views the page loads on demand. The first test to show one would wait for its modules, and on a
// loaded machine that takes longer than a query waits.
beforeAll(async () => {
  await Promise.all([
    import("./basin/LapseView"),
    import("./matrix/MatrixView"),
    import("./cost/CostView"),
    import("./bugs/BugsView"),
  ]);
}, 60_000);

async function started(
  overrides: Readonly<Record<string, Reply>> = {},
  view = "timelapse",
): Promise<Harness> {
  const harness = makeHarness(overrides, { view: view as "timelapse", reducedMotion: true });
  renderApp(harness);
  await act(() => harness.controller.start());
  return harness;
}

async function drop(harness: Harness, name: string, content: string): Promise<void> {
  await act(() => harness.controller.openFile(reportFile(name, content)));
}

function without<T extends object, K extends keyof T>(value: T, key: K): Omit<T, K> {
  return Object.fromEntries(Object.entries(value).filter(([k]) => k !== key)) as Omit<T, K>;
}

function changed(path: string, patch: Record<string, unknown>): string {
  return JSON.stringify({ ...(JSON.parse(fixtureText(path)) as Record<string, unknown>), ...patch });
}

describe("shell", () => {
  it("has a link for each view, and opens one without loading the page again", async () => {
    const harness = await started();
    const views = within(screen.getByRole("navigation", { name: "Views of the evidence" }));
    expect(views.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/explore/",
      "/explore/matrix/",
      "/explore/cost/",
      "/explore/bugs/",
    ]);
    await userEvent.click(views.getByRole("link", { name: "Cost" }));
    expect(harness.store.getSnapshot().view).toBe("cost");
    expect(views.getByRole("link", { current: "page" }).textContent).toBe("Cost");
    // A press that opens another tab is for the browser.
    fireEvent.click(views.getByRole("link", { name: "Matrix" }), { ctrlKey: true });
    expect(harness.store.getSnapshot().view).toBe("cost");
  });

  it("switches the theme", async () => {
    const harness = await started();
    await userEvent.click(screen.getByRole("button", { name: /Dark/ }));
    expect(harness.store.getSnapshot().theme).toBe("dark");
  });
});

describe("time-lapse view", () => {
  it("offers every scenario of the matrix, and loads the one that is chosen", async () => {
    await started();
    const choice = screen.getByRole("combobox", { name: "Scenario" });
    expect(within(choice).getAllByRole("option")).toHaveLength(
      fixture("matrix.json", "matrix").scenarios.length,
    );
    await userEvent.selectOptions(choice, "merge-pressure");
    const title = fixture("scenarios/merge-pressure.json", "scenario").title;
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeTruthy();
  });

  it("lists the files of the partition the reader picks", async () => {
    await started();
    const [, second] = within(screen.getByRole("main")).getAllByRole("button", { pressed: false });
    if (!second) throw new Error("no partition to pick");
    await userEvent.click(second);
    expect(second.getAttribute("aria-pressed")).toBe("true");
    const name = second.querySelector("strong")?.textContent ?? "";
    expect(screen.getByRole("heading", { level: 2, name: `${name}, file by file` })).toBeTruthy();
  });

  it("plays and pauses, and steps by the slider", async () => {
    const harness = await started();
    await userEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(harness.store.getSnapshot().lapse.playing).toBe(true);
    fireEvent.change(screen.getByRole("slider", { name: "Moment" }), { target: { value: "4" } });
    expect(harness.store.getSnapshot().lapse).toMatchObject({ frame: 4, playing: false });
  });

  it("says so when a scenario has no frames", async () => {
    const harness = await started();
    const empty = { ...fixture("scenarios/append-only.json", "scenario"), frames: [] };
    await drop(harness, "empty.json", JSON.stringify(empty));
    expect(screen.getByText("This scenario has no frames")).toBeTruthy();
    expect(screen.queryByRole("slider")).toBeNull();
  });

  it("names the file that is missing or broken, and offers to try again", async () => {
    const name = "scenarios/tidewater-fragment-and-heal.json";
    const harness = await started({ [name]: { status: 500 } });
    expect(screen.getByRole("alert").textContent).toContain("status 500");
    await userEvent.click(screen.getByRole("button", { name: /Try again/ }));
    expect(harness.store.getSnapshot().evidence.scenarios["fragment-and-heal"]).toBeDefined();
    cleanup();
    await started({ "*": "missing" });
    expect(screen.getByRole("main").textContent).toContain(name);
  });
});

describe("your report", () => {
  it("shows a report in the place of the evidence, and goes back", async () => {
    const harness = await started();
    await drop(harness, "mine.json", JSON.stringify(bundle()));
    expect(screen.getByRole("status").textContent).toContain("mine.json");
    const title = fixture("scenarios/merge-pressure.json", "scenario").title;
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeTruthy();
    // A report with one scenario leaves nothing to choose.
    expect(screen.queryByRole("combobox", { name: "Scenario" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Back to published evidence" }));
    expect(harness.store.getSnapshot().user).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("link", { name: "Time-lapse" }));
  });

  it("says that a live run is one, with its time and commit, and not the published evidence", async () => {
    const harness = await started();
    const source = {
      query: "report=/live/report.json",
      name: "/live/report.json",
      path: "/live/report.json",
      live: true,
      at: "2026-12-22 19:36 UTC",
      commit: "abc1234aa",
    };
    await act(() => harness.controller.openSource({ ...source, path: "/evidence/matrix.json" }));
    expect(document.querySelector(".own p")?.textContent).toBe(
      "Live run on this machine, 2026-12-22 19:36 UTC, commit abc1234. This is not the published evidence.",
    );
    expect(document.querySelector(".own")?.className).toContain("own--live");
  });

  it("opens the file of the picker", async () => {
    const harness = await started();
    const text = fixtureText("soak.json");
    await userEvent.upload(
      screen.getByLabelText("Open your report"),
      Object.assign(new File([text], "soak.json", { type: "application/json" }), {
        text: () => Promise.resolve(text),
      }),
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(harness.store.getSnapshot()).toMatchObject({ view: "bugs", user: { fileName: "soak.json" } });
  });

  it("says why a file is refused, keeps what was shown, and moves the focus on", async () => {
    const harness = await started();
    await drop(harness, "broken.json", "{ nope");
    expect(screen.getByRole("alert").textContent).toMatch(/broken\.json: The file is not valid JSON/);
    expect(screen.getByRole("alert").textContent).toContain("Nothing was loaded from this file.");
    await userEvent.click(screen.getByRole("button", { name: "Close this message" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("link", { name: "Time-lapse" }));
    await drop(harness, "report.json", JSON.stringify(bundle()));
    await drop(harness, "broken.json", "{ nope");
    await userEvent.click(screen.getByRole("button", { name: "Back to your report" }));
    expect(harness.store.getSnapshot().user?.fileName).toBe("report.json");
  });
});

const title = (name: string) =>
  fixture("matrix.json", "matrix").scenarios.find((scenario) => scenario.name === name)?.title ?? name;

/** Opens a run by its square and gives its panel, once the steps are there. */
async function openRun(engine: string, scenario: string): Promise<HTMLElement> {
  await userEvent.click(await screen.findByRole("button", { name: new RegExp(`^${engine} on ${scenario}`) }));
  return screen.findByRole("region", { name: `${title(scenario)} on ${engine}` });
}

const slider = async (panel: HTMLElement) => within(panel).findByRole("slider", { name: "Step" });
const place = async (panel: HTMLElement) => (await slider(panel)).getAttribute("aria-valuetext");
const stepButtons = (panel: HTMLElement) => [
  ...panel.querySelectorAll<HTMLButtonElement>(".story__steps button"),
];

/** The matrix with the race on the reference engine changed. */
function raceAs(patch: Record<string, unknown>): string {
  const { cells } = fixture("matrix.json", "matrix");
  return changed("matrix.json", {
    cells: cells.map((cell) =>
      cell.engine === "tidewater" && cell.scenario === "race-the-merge" ? { ...cell, ...patch } : cell,
    ),
  });
}

const RACE = "playbacks/tidewater--race-the-merge.json";

it("says that a scenario of an unknown name does not exist, and offers the others", async () => {
  const { store, controller } = makeHarness({}, { reducedMotion: true });
  store.update(selectScenario("no-such-scenario"));
  renderApp({ store, controller });
  await act(() => controller.start());
  expect(screen.getByText("There is no scenario of this name")).toBeTruthy();
  expect(screen.queryByText(/has been generated yet/)).toBeNull();
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Scenario" }), "merge-pressure");
  expect(await screen.findByRole("slider", { name: "Moment" })).toBeTruthy();
});

describe("matrix view", () => {
  it("shows a square per engine and scenario, and only a pass looks like one", async () => {
    await started({}, "matrix");
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(8);
    expect(within(table).getAllByRole("button")).toHaveLength(28);
    const square = (name: RegExp) => within(table).getByRole("button", { name });
    expect(
      square(/^engine-b on race-the-merge, model tier: Finding: I5 \(no resurrection\)\./).className,
    ).toBe("square square--critical");
    expect(square(/^engine-c on merge-pressure, model tier: Not exercised\./).className).not.toContain(
      "good",
    );
    expect(square(/^engine-c on race-the-merge, model tier: Observed: I2/).className).not.toContain("good");
    expect(table.querySelectorAll(".square--good")).toHaveLength(18);
    expect(screen.getByText(/^18 pass, /).textContent).toBe(
      "18 pass, 2 finding, 1 observed, 2 unsupported, 1 not exercised and 4 not run. Only a pass counts as a pass. Choose a square to open its run.",
    );
    // No two results share an icon, and the engines are listed with their versions and notes.
    const icons = [...document.querySelectorAll(".results .square path")].map((path) =>
      path.getAttribute("d"),
    );
    expect(new Set(icons).size).toBe(6);
    expect(document.querySelector(".engines")?.textContent).toContain(
      "engine-a 1.2.3-sampleInvented engine for interface tests.",
    );
    expect(screen.getByText(/^The runs of the model tier use a SQLite catalog/)).toBeTruthy();
  });

  it("opens a finding at the step that broke the table, and goes step by step", async () => {
    const { store } = await started({}, "matrix");
    const panel = await openRun("engine-b", "race-the-merge");
    expect(document.activeElement).toBe(within(panel).getByRole("heading", { level: 2 }));
    expect(scrolledIntoView).toHaveBeenCalledTimes(1);
    expect(await place(panel)).toBe("Step 8 of 10");
    expect(within(panel).getByText("Invariant I5 (no resurrection) violated at step 8 of 10")).toBeTruthy();
    expect(panel.querySelector(".story__verdict")?.textContent).toBe(
      "The table is wrong: I5 (no resurrection).",
    );
    expect(
      within(panel).getByText("pending report (not yet reported to the maintainers of the engine)"),
    ).toBeTruthy();
    const rows = within(panel).getByRole("table", { name: "Affected rows" });
    expect(within(rows).getByRole("row", { name: /^1842/ }).textContent).toBe(
      "1842reappears after its delete68",
    );
    expect(within(panel).getByText("data/ts_day=2026-12-01/00007-sample.parquet")).toBeTruthy();
    expect(stepButtons(panel)).toHaveLength(10);

    fireEvent.change(await slider(panel), { target: { value: "4" } });
    expect(store.getSnapshot().matrix.step).toBe(4);
    expect(panel.querySelector(".story__verdict")?.textContent).toBe("No invariant is violated.");
    await userEvent.click(within(panel).getByRole("button", { name: "Next step" }));
    expect(store.getSnapshot().matrix.step).toBe(5);
    const [first] = stepButtons(panel);
    if (!first) throw new Error("no first step");
    await userEvent.click(first);
    expect(first.getAttribute("aria-current")).toBe("step");
    expect(first.textContent).toBe("1 DuckDB appended 4 data files in ts_day=2026-12-01");
    expect(panel.querySelector(".step")?.textContent).toBe("A writer4 data files added");
    expect(panel.querySelectorAll(".step__box--data")).toHaveLength(4);
    fireEvent.change(await slider(panel), { target: { value: "10" } });
    expect(panel.querySelector(".story__verdict")?.textContent).toBe("The table was wrong before this step.");
    await userEvent.click(within(panel).getByRole("button", { name: "Start again" }));
    expect(await place(panel)).toBe("Step 1 of 10");
    expect(scrolledIntoView).toHaveBeenCalledTimes(1);
  });

  it("closes a run, by its button or its square, and leaves the focus on the square", async () => {
    await started({}, "matrix");
    const panel = await openRun("tidewater", "race-the-merge");
    const square = screen.getByRole("button", { name: /^tidewater on race-the-merge/ });
    expect(square.getAttribute("aria-expanded")).toBe("true");
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(document.activeElement).toBe(square);
    expect(square.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(square);
    await userEvent.click(square);
    expect(square.getAttribute("aria-expanded")).toBe("false");
  });

  it("says when a run has no playback, and when its file is missing", async () => {
    await started({ "playbacks/engine-b--race-the-merge.json": "missing" }, "matrix");
    const absent = await openRun("engine-c", "crash-mid-rewrite");
    expect(absent.textContent).toContain("Sample: engine not installed on this machine.");
    expect(absent.textContent).toContain("No playback was recorded for this run.");
    await openRun("engine-b", "race-the-merge");
    expect(await screen.findByText("No scenario playback has been generated yet")).toBeTruthy();
  });

  it("says that a report is pending, and nothing more", async () => {
    const { controller } = await started(
      {
        "matrix.json": raceAs({
          status: "finding",
          reason: "report pending",
          disclosure: "pending",
          playback: undefined,
        }),
      },
      "matrix",
    );
    const table = await screen.findByRole("table");
    const pending = within(table).getByText("Finding, report pending");
    expect(pending.closest("button")).toBeNull();
    expect(within(table).queryByRole("button", { name: /^tidewater on race-the-merge/ })).toBeNull();
    // An address can still name the run.
    act(() => {
      controller.openCell({ engine: "tidewater", scenario: "race-the-merge", tier: "model" });
    });
    expect(document.querySelector(".run p")?.textContent).toBe(
      "Finding, report pending. The details follow when the report is made.",
    );
    expect(document.querySelectorAll(".run :is(p, dl, table, .state)")).toHaveLength(1);
  });

  it("covers a matrix without cells, one with two tiers, and a run without steps", async () => {
    const harness = await started({ "matrix.json": changed("matrix.json", { cells: [] }) }, "matrix");
    expect(await screen.findByText("The matrix has no cells")).toBeTruthy();
    const matrix = fixture("matrix.json", "matrix");
    const cell = matrix.cells.find((c) => c.playback === "tidewater--race-the-merge");
    if (!cell) throw new Error("fixture has no tidewater playback cell");
    act(() => {
      harness.store.update((s) => ({
        ...s,
        evidence: {
          ...s.evidence,
          matrix: { status: "ready", data: { ...matrix, cells: [cell, { ...cell, tier: "engine" }] } },
          playbacks: {
            "tidewater/race-the-merge/model": {
              status: "ready",
              data: { ...fixture(RACE, "playback"), steps: [] },
            },
          },
        },
      }));
    });
    expect(screen.getAllByText("No run").length).toBeGreaterThan(0);
    // A row with both tiers names the tier in each of its squares.
    expect(screen.getByText("Pass, model tier")).toBeTruthy();
    expect(screen.getByText("Pass, engine tier")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^tidewater on race-the-merge, model tier/ }));
    expect(screen.getByText("This playback has no steps")).toBeTruthy();
  });

  it("shows the matrix error and missing states", async () => {
    const harness = await started({ "matrix.json": { status: 503 } }, "matrix");
    expect((await screen.findByRole("alert")).textContent).toContain("The server answered with status 503.");
    act(() => {
      harness.store.update((s) => ({
        ...s,
        evidence: { ...s.evidence, matrix: { status: "missing", path: "matrix.json" } },
      }));
    });
    expect(screen.getByText("No conformance matrix has been generated yet")).toBeTruthy();
  });

  it("says what did not occur, and shows each fault on its own", async () => {
    await started({}, "matrix");
    const idle = await openRun("engine-c", "merge-pressure");
    expect(idle.textContent).toContain(
      "Recorded reasonNo dangling-delete removal committed a snapshot, and no compaction committed a snapshot, so what this scenario tests did not happen.",
    );
    expect(idle.textContent).not.toContain("dangling:committed");
    const panel = await openRun("engine-a", "ambiguous-commit");
    const faults = within(panel).getByRole("table", { name: /^Each fault on its own/ });
    const row = (name: RegExp) => within(faults).getByRole("row", { name }).textContent;
    expect(row(/^commit applied, answered HTTP 500/)).toBe(
      "commit applied, answered HTTP 500 applied-500the state of the commit is unknown1 of 3 runsI1 (logical content invariant)",
    );
    expect(row(/^commit applied, answered HTTP 503/)).toBe(
      "commit applied, answered HTTP 503 applied-503the commit failed0 of 3 runsnone",
    );
    expect(row(/^commit applied, connection dropped/)).toContain("the fault did not fire");
    expect(within(panel).getByText(/can in fact have been applied/)).toBeTruthy();
    expect(panel.textContent).not.toContain("Seeds explored");
  });

  it("reads like a pass only when the run passed", async () => {
    const said = async (patch: Record<string, unknown>) => {
      cleanup();
      await started({ "matrix.json": raceAs(patch) }, "matrix");
      const panel = await openRun("tidewater", "race-the-merge");
      await slider(panel);
      return panel.querySelector(".run__cell dd")?.textContent;
    };
    expect(await said({})).toBe("Pass. Every invariant held after every step.");
    expect(await said({ status: "not_exercised" })).toBe(
      "Not exercised. No invariant was violated, and the behaviour this scenario tests did not occur.",
    );
    expect(await said({ status: "observed" })).toMatch(/^Observed/);
  });

  it("counts steps by their place, whether the document numbers them from 0 or from 1", async () => {
    const name = "playbacks/engine-b--race-the-merge.json";
    const sample = fixture(name, "playback");
    const back = (step: number | null | undefined) => (typeof step === "number" ? step - 1 : undefined);
    const fromZero = {
      steps: sample.steps.map((step) => ({ ...step, index: step.index - 1 })),
      violation: sample.violation && {
        ...sample.violation,
        step: sample.violation.step - 1,
        rows: sample.violation.rows.map((row) => ({
          ...row,
          deleted_at_step: back(row.deleted_at_step),
          seen_at_step: back(row.seen_at_step),
        })),
      },
    };
    const read = async (overrides: Record<string, string>) => {
      cleanup();
      await started(overrides, "matrix");
      const panel = await openRun("engine-b", "race-the-merge");
      await slider(panel);
      return panel.textContent;
    };
    const fromOne = await read({});
    expect(await read({ [name]: changed(name, fromZero) })).toBe(fromOne);
    expect(fromOne).toContain("violated at step 8 of 10");
  });

  it("puts tool output behind a disclosure and keeps the sentence plain", async () => {
    const trace =
      "exit 1; stdout: '' stderr: 'File a.py, line 1\\n  raise x\\npkg.errors.SlotTakenException: invented'";
    const steps = fixture(RACE, "playback").steps.map((step, at) =>
      at === 0 ? { ...step, outcome: "failed", reason: trace } : step,
    );
    await started({ [RACE]: changed(RACE, { steps }) }, "matrix");
    const panel = await openRun("tidewater", "race-the-merge");
    await slider(panel);
    const [first] = stepButtons(panel);
    expect(first?.textContent).toMatch(/failed in \S+ \(slot taken\)/);
    expect(first?.textContent).not.toContain("stderr");
    const raw = panel.querySelector(".run__raw");
    expect(raw?.querySelector("pre")?.textContent.split("\n")).toHaveLength(3);
    await userEvent.click(within(panel).getByRole("button", { name: "Next step" }));
    expect(panel.querySelector(".run__raw")).toBeNull();
  });

  it("shows identical consecutive steps as one row with a count", async () => {
    const [first] = fixture(RACE, "playback").steps;
    if (!first) throw new Error("the playback fixture changed shape");
    const parked = {
      ...first,
      lane: "maintainer",
      op: "compact",
      by: "tidewater",
      outcome: "ok",
      phase: "write",
      reason: "parked at its first write",
      added_data_files: 0,
      snapshot_seq: null,
      snapshot_id: null,
    };
    const steps = [first, ...[101, 102, 103].map((index) => ({ ...parked, index }))];
    await started({ [RACE]: changed(RACE, { steps }) }, "matrix");
    const panel = await openRun("tidewater", "race-the-merge");
    await slider(panel);
    const [, row] = stepButtons(panel);
    if (!row) throw new Error("no second row");
    expect(stepButtons(panel)).toHaveLength(2);
    expect(row.textContent).toBe(
      "2 to 4 tidewater compaction paused at its first write (write phase) in ts_day=2026-12-01 (3 times)",
    );
    // The row is marked while any step of it is shown.
    await userEvent.click(row);
    await userEvent.click(within(panel).getByRole("button", { name: "Next step" }));
    expect(row.getAttribute("aria-current")).toBe("step");
    expect(await place(panel)).toBe("Step 3 of 4");
  });

  it("opens a run that was not exercised on the first step that explains it, and marks those steps", async () => {
    const opened = async (missing: string[]) => {
      cleanup();
      await started({ "matrix.json": raceAs({ status: "not_exercised", missing }) }, "matrix");
      const panel = await openRun("tidewater", "race-the-merge");
      return { panel, at: await place(panel) };
    };
    const marked = (panel: HTMLElement) =>
      stepButtons(panel)
        .filter((step) => step.textContent.includes("This explains the result."))
        .map((step) => step.querySelector("b")?.textContent);
    // The compaction runs that ended: steps 8 and 9. Step 5 only planned.
    const raced = await opened(["compact:raced"]);
    expect(raced.at).toBe("Step 8 of 11");
    expect(marked(raced.panel)).toEqual(["8", "9"]);
    // A fact that names no operation of the playback points at the last maintenance step.
    const other = await opened(["maintainers:overlapped>=2"]);
    expect(other.at).toBe("Step 11 of 11");
    expect(marked(other.panel)).toEqual(["11"]);
    cleanup();
    await started({}, "matrix");
    const pass = await openRun("tidewater", "race-the-merge");
    expect(await place(pass)).toBe("Step 1 of 11");
    expect(marked(pass)).toEqual([]);
    const finding = await openRun("engine-b", "race-the-merge");
    await slider(finding);
    expect(marked(finding)).toEqual([]);
  });
});

describe("cost view", () => {
  it("compares predicted and measured per operation, with units", async () => {
    await started({}, "cost");
    const table = await screen.findByRole("table", { name: "All operations" });
    const row = within(table).getByRole("row", { name: /^Compact 288 small files/ });
    for (const said of [
      "64 predicted66 measurederror -3%",
      "2.2 GiB measurederror 0%",
      "$0.00041 measured",
      "40 writes296 reads",
      "41 full reads",
    ])
      expect(row.textContent).toContain(said);
    expect(screen.getByText(/\$4\.50 per million writes and lists \(class A\)/)).toBeTruthy();
    expect(
      screen.getByText(/is 5.2% for writes and lists, 2.5% for reads and 0% for bytes written\./),
    ).toBeTruthy();
    expect(screen.getAllByText("66 requests")).toHaveLength(1);
  });

  it("switches the measure and the prices", async () => {
    const { store } = await started({}, "cost");
    const bars = () => document.querySelector(".bars")?.textContent;
    await userEvent.click(await screen.findByRole("button", { name: "Dollars" }));
    expect(store.getSnapshot().cost.measure).toBe("dollars");
    expect(bars()).toContain("$0.00041");
    await userEvent.click(screen.getByRole("button", { name: "Bytes written" }));
    expect(bars()).toContain("2.2 GiB");
    expect(screen.queryByText(/prices were not checked/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Amazon S3 Standard (sample data)" }));
    expect(screen.getByText(/prices were not checked/)).toBeTruthy();
    expect(screen.getByText(/^Request dollars use the prices of Amazon S3 Standard/)).toBeTruthy();
  });

  it("recomputes the payback when the sliders move", async () => {
    await started({}, "cost");
    const payback = () => document.querySelector(".whatif__headline dd")?.textContent;
    await screen.findByRole("heading", { name: /^When does a compaction/ });
    expect(payback()).toBe("after 1.90 full reads, which is 27 min 21 s at 100 reads per day");
    // The engine comparison records this run (same bytes, same Class B requests), so its count is used.
    expect(document.querySelector(".whatif__results")?.textContent).toContain(
      "288 before (recorded), 18 after at this target (the run itself ended with 22)",
    );
    expect(
      screen.getByText(
        "2.2 GiB rewritten from 288 input files, the count recorded for this run in the engine comparison below.",
      ),
    ).toBeTruthy();
    // The table and the panel count different things; both figures are shown with what each counts.
    const bases = screen.getByText("Two payback figures, two bases").parentElement;
    expect(bases?.textContent).toContain("Report, as measured41 full reads, for $0.00041 of requests");
    expect(bases?.textContent).toContain(
      "This model, at your settings1.90 full reads, for $0.00037 of requests",
    );
    const chart = screen.getByRole("img", {
      name: "Cumulative saving crosses the compaction cost after 27 min 21 s.",
    });
    expect(chart.querySelector("text")?.textContent).toBe("paid back after 27 min 21 s, at $0.00037");
    const figure = chart.closest("figure");
    expect([...(figure?.querySelectorAll(".payback__y span") ?? [])].map((e) => e.textContent)).toEqual([
      "$0.0010",
      "$0.00050",
      "$0",
    ]);
    expect([...(figure?.querySelectorAll(".payback__x span") ?? [])].map((e) => e.textContent)).toEqual([
      "0 s",
      "30 min",
      "1 h",
    ]);
    fireEvent.change(screen.getByRole("slider", { name: "Full reads of this data per day" }), {
      target: { value: "0" },
    });
    expect(payback()).toBe("after 1.90 full reads, which is 1 d 21 h at 1 read per day");
    fireEvent.change(screen.getByRole("slider", { name: "Target file size" }), { target: { value: "0" } });
    // 288 recorded files become 287 at the smallest target, so the payback is long but finite.
    expect(payback()).toBe("after 3,875.50 full reads, which is 3875 d 12 h at 1 read per day");
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Start from this measured run" }),
      "compact-merge",
    );
    expect(
      screen.getByText(
        /^1 GiB rewritten from an estimated 52 input files\. No document here records the input file count/,
      ),
    ).toBeTruthy();
    expect(payback()).toBe("never: this target does not reduce the file count");
    expect(
      screen.getByRole("img", { name: "The saving stays at zero, below the compaction cost." }),
    ).toBeTruthy();
    expect(screen.getByText(/Files after = rewritten bytes \/ target size/)).toBeTruthy();
  });

  it("shows the benchmarks with their floor and target", async () => {
    await started({}, "cost");
    const table = await screen.findByRole("table", { name: "Each benchmark against its floor" });
    const row = within(table).getByRole("row", { name: /^Compact 1 GB of small files/ });
    expect(row.textContent).toContain("4.90 s (4.60 to 5.20)");
    expect(row.textContent).toContain("1.4 x");
    expect(row.textContent).toContain("met (at most 1.5 x the floor)");
    const engines = screen.getByRole("table", { name: "The same compaction on each engine" });
    expect(within(engines).getByRole("row", { name: /^tidewater/ }).textContent).toContain("288 to 22");
    expect(within(engines).getByRole("row", { name: /^engine-c/ }).textContent).toContain(
      "not run: Sample: engine not installed on this machine.",
    );
  });

  it("states a target without a floor in the unit of its own row, and a flat range as one value", async () => {
    const benchmarks = fixture("benchmarks.json", "benchmarks");
    const [first] = benchmarks.results;
    const ran = benchmarks.engines.find((e) => e.query_ms_before && e.query_ms_after);
    if (!first || !ran?.query_ms_before) throw new Error("the benchmarks fixture changed shape");
    const memory = {
      id: "memory",
      label: "Rewrite peak memory",
      suite: "memory",
      unit: "x target file size",
      stat: { median: 4.863, min: 4.5, max: 5.04 },
      floor: null,
      ratio_to_floor: null,
      target_ratio: 3,
      met: false,
    };
    const flat = {
      ...first,
      id: "flat",
      label: "Flat",
      stat: { median: 58, min: 58, max: 58 },
      unit: "requests",
    };
    const same = { ...ran, engine: "same", query_ms_after: ran.query_ms_before };
    await started(
      {
        "benchmarks.json": changed("benchmarks.json", {
          results: [
            memory,
            { ...memory, id: "limit", label: "Limit", unit: "MiB", target_ratio: 400, met: true },
            flat,
          ],
          engines: [same],
        }),
      },
      "cost",
    );
    await screen.findByRole("table", { name: "Each benchmark against its floor" });
    expect(screen.getByRole("row", { name: /^Rewrite peak/ }).textContent).toContain(
      "missed (at most 3 x target file size; measured 4.86 x)",
    );
    expect(screen.getByRole("row", { name: /^Limit/ }).textContent).toContain(
      "met (at most 400 MiB; measured 4.86 MiB)",
    );
    expect(screen.getByText("58 requests")).toBeTruthy();
    expect(screen.getByRole("row", { name: /^same/ }).textContent).toContain(" ms, unchanged");
  });

  it("covers the empty and error states, and optional fields left out", async () => {
    const harness = await started({ "cost.json": changed("cost.json", { operations: [] }) }, "cost");
    expect(await screen.findByText("The cost file has no measured operations")).toBeTruthy();
    const cost = fixture("cost.json", "cost");
    const benchmarks = fixture("benchmarks.json", "benchmarks");
    const [first] = benchmarks.results;
    const [ran] = benchmarks.engines;
    if (!first || !ran) throw new Error("the benchmarks fixture changed shape");
    const set = (evidence: Partial<Dataset>) => {
      act(() => {
        harness.store.update((s) => ({ ...s, evidence: { ...s.evidence, ...evidence } }));
      });
    };
    set({
      cost: {
        status: "ready",
        data: {
          schema_version: "1.0",
          kind: "cost",
          price_tables: cost.price_tables,
          coefficients: without(cost.coefficients, "note"),
          operations: cost.operations.filter((o) => o.op !== "compact").map((o) => without(o, "tier")),
        },
      },
      benchmarks: {
        status: "ready",
        data: {
          ...benchmarks,
          results: [{ ...first, met: false }],
          engines: [{ engine: "x", status: "failed" }, without(ran, "class_a")],
        },
      },
    });
    expect(screen.getByText("No compaction to start from")).toBeTruthy();
    expect(screen.queryByText(/^The median error of the prediction/)).toBeNull();
    expect(screen.getByText("missed (at most 1.5 x the floor)")).toBeTruthy();
    expect(screen.getByRole("row", { name: /^x/ }).textContent).toContain("failed: no reason recorded");
    set({
      cost: { status: "error", path: "cost.json", reason: "broken" },
      benchmarks: { status: "missing", path: "benchmarks.json" },
    });
    expect(screen.getByRole("alert").textContent).toContain("broken");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("region", { name: "How long it takes" }).textContent).toContain(
      "The benchmark report has not been generated yet.",
    );
  });
});

describe("injected bugs", () => {
  /** The row of a bug, found by the id in its record. */
  const bug = (id: string): HTMLElement => {
    const row = [...document.querySelectorAll<HTMLElement>(".bug")].find(
      (one) => one.querySelector("summary span")?.textContent === ` of ${id}`,
    );
    if (!row) throw new Error(`no row for ${id}`);
    return row;
  };
  const part = (id: string, name: string) => bug(id).querySelector(`.bug__${name}`)?.textContent;
  const marks = (id: string) =>
    [...bug(id).querySelectorAll(".mark")].map((mark) => mark.className.replace("mark mark--", ""));
  const many = (count: number, kind: string) => Array.from({ length: count }, () => kind);

  it("says of each bug whether it was caught, how often and by which check", async () => {
    await started({}, "bugs");
    await screen.findByRole("heading", { level: 1, name: "Bugs planted on purpose" });
    expect(screen.getByText(/^To test the tests/).textContent).toContain(
      "Of 17 bugs: 15 caught, 1 not caught, with a written reason and 1 missed.",
    );
    // A miss is first, and what does not apply is last.
    const ids = [...document.querySelectorAll(".bug summary span")].map((span) => span.textContent);
    expect(ids).toHaveLength(18);
    expect([ids[0], ids.at(-1)]).toEqual([" of B17", " of B13"]);
    expect(part("B17", "result")).toBe("Missed: caught in 0 of 20 searches");
    expect(bug("B17").querySelector(".square--critical")).not.toBeNull();
    expect(bug("B17").textContent).toContain("No reason is recorded for this miss.");
    expect(part("B01", "result")).toBe("Caught in 20 of 20 searches");
    expect(part("B01", "checks")).toBe("Caught by the checkNo deleted row comes back");
    expect(part("B06", "result")).toBe("Not caught in any of 20 searches");
    expect(part("B06", "checks")).toBe("The check that would show itNo file that is in use is missing");
    expect(bug("B06").querySelector("details p")?.textContent).toBe(
      "Sample decision: the race needs a commit during listing. A targeted fault was added for it.",
    );
    expect(part("B13", "result")).toBe("Does not apply to this engine");
    // Another violation is counted by itself and never as a detection.
    expect(part("B14", "result")).toBe("Caught in 17 of 20 searches");
    expect(marks("B14")).toEqual([...many(17, "detected"), "other", "clean", "clean"]);
    expect(part("B14", "more")).toContain("Other violations1 of 20 searches: I1");
  });

  it("says why an expected check is counted under other violations", async () => {
    const { mutants } = fixture("mutants.json", "mutants");
    const rows = mutants.map((m) => (m.id === "B14" ? { ...m, other_fired: m.expected } : m));
    await started({ "mutants.json": changed("mutants.json", { mutants: rows }) }, "bugs");
    await screen.findByRole("heading", { level: 1 });
    expect(part("B14", "more")).toContain("1 of 20 searches: I7; I7 outside a maintenance step");
  });

  it("shows the searches without a bug, and names the work they did not do", async () => {
    await started({}, "bugs");
    const control = await screen.findByRole("region", { name: "The same searches without a bug" });
    expect(control.textContent).toContain("20 searches, 0 violations.");
    const work = within(control).getByRole("table", { name: "Maintenance in these searches" });
    expect(within(work).getByRole("row", { name: /^Compaction/ }).textContent).toBe(
      "Compaction177 runs121 of 177 runs",
    );
    expect(within(work).getByRole("row", { name: /^Orphan cleanup/ }).textContent).toBe(
      "Orphan cleanup81 runs0 of 81 runs, no work",
    );
  });

  it("reads a document written before requirements, other violations and the control existed", async () => {
    const old = fixture("mutants.json", "mutants");
    const rows = old.mutants.map((mutant) => ({
      ...mutant,
      other: undefined,
      other_fired: undefined,
      required: undefined,
      results: undefined,
    }));
    await started({ "mutants.json": changed("mutants.json", { control: undefined, mutants: rows }) }, "bugs");
    await screen.findByRole("heading", { level: 1 });
    // Without a requirement, a bug nobody caught is a miss unless a decision is recorded for it.
    expect(part("B06", "result")).toBe("Not caught in any of 20 searches");
    expect(part("B17", "result")).toMatch(/^Missed/);
    expect(part("B14", "more")).not.toContain("Other violations");
    expect(marks("B14")).toEqual([...many(17, "detected"), ...many(3, "clean")]);
    expect(screen.queryByRole("region", { name: "The same searches without a bug" })).toBeNull();
  });

  it("keeps the long search in place while it loads, and says when it is absent or broken", async () => {
    const { store } = await started({ "soak.json": "missing" }, "bugs");
    const soak = await screen.findByRole("region", { name: "The long search" });
    expect(soak.textContent).toContain("The soak run has not been generated yet.");
    const set = (resource: Dataset["soak"]) => {
      act(() => {
        store.update((s) => ({ ...s, evidence: { ...s.evidence, soak: resource } }));
      });
    };
    set({ status: "loading" });
    expect(within(soak).getByRole("status").textContent).toBe("Loading the soak run.");
    set({ status: "error", path: "soak.json", reason: "broken" });
    expect(soak.textContent).toContain("The soak run could not be shown: broken");
  });

  it("shows the long search with units, and what was not recorded", async () => {
    await started({}, "bugs");
    const soak = await screen.findByRole("region", { name: "The long search" });
    expect(soak.textContent).toContain("Steps1,200,000Seeds3,000Violations0Duration30 min");
    expect(soak.textContent).toContain("667 steps per second");
    expect(soak.textContent).toContain("Stopped becauseit reached its step budget");
    cleanup();
    const minimal = { ...fixture("soak.json", "soak"), workloads: undefined, stopped_by: undefined };
    await started(
      { "mutants.json": changed("mutants.json", { mutants: [] }), "soak.json": JSON.stringify(minimal) },
      "bugs",
    );
    expect(await screen.findByText("No injected bug has been run")).toBeTruthy();
    expect(screen.getAllByText("not recorded")).toHaveLength(2);
  });
});
