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
import { canvasContext, resizeObservers, scrolledIntoView } from "./testing/setup";

// The views the page loads on demand. The first test to show one would wait for its modules, and on a
// loaded machine that takes longer than a query waits.
beforeAll(async () => {
  await Promise.all([import("./matrix/MatrixView"), import("./cost/CostView"), import("./teeth/TeethView")]);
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

function narration(): string | null | undefined {
  return document.querySelector(".hero__narration")?.textContent;
}

function stripTile(label: string): string | null | undefined {
  return screen.getByText(label, { selector: ".strip__label" }).parentElement?.textContent;
}

function changed(path: string, patch: Record<string, unknown>): string {
  return JSON.stringify({ ...(JSON.parse(fixtureText(path)) as Record<string, unknown>), ...patch });
}

describe("shell", () => {
  it("shows the evidence strip with each number linked to its source file", async () => {
    await started();
    const strip = screen.getByRole("region", { name: "Evidence summary" });
    const items = within(strip).getAllByRole("listitem");
    const values = items.map((li) => li.querySelector(".strip__value")?.textContent);
    expect(values.slice(0, 4)).toEqual([
      "3,000 seeds",
      "7 scenarios",
      "4 engines",
      "15 of 17 bugs1 undetected by decision",
    ]);
    // The tile labels are the ones shown while loading, whatever label the summary carries.
    expect(items.map((li) => li.querySelector(".strip__label, .tw-gauge__label")?.textContent)).toEqual([
      "Seeds explored",
      "Scenarios run",
      "Engines tested",
      "Injected bugs caught",
      "Rewrite time over the floor",
      "Table health, last frame",
    ]);
    // The gauge states its value and what it is a share of as text, and links to the scenario file.
    const gauge = items[5];
    if (!gauge) throw new Error("no gauge tile");
    expect(gauge.querySelector(".tw-gauge__value")?.textContent).toBe("93.4%");
    expect(within(gauge).getByRole("tooltip").textContent).toBe(
      "In the last frame of the fragment-and-heal time-lapse, 93.4% of data bytes are in well-sized files (1/2 to 1.5 times the 128 MiB target).",
    );
    expect(
      within(gauge)
        .getByRole("link", { name: /^source: ?fragment-and-heal\.json$/ })
        .getAttribute("href"),
    ).toBe("/evidence/scenarios/fragment-and-heal.json");
    expect(values[4]).toMatch(/^1\.4 x floor/);
    expect(
      within(strip)
        .getByText(/^Median rewrite time divided by the floor\./)
        .getAttribute("role"),
    ).toBe("tooltip");
    const link = within(strip).getByRole("link", { name: /^source: ?mutants\.json$/ });
    expect(link.getAttribute("href")).toBe("/evidence/mutants.json");
  });

  it("marks a tile unavailable when the file it cites failed, is absent or holds no rows", async () => {
    const { store } = await started({
      "matrix.json": "{ nope",
      "mutants.json": "missing",
      "benchmarks.json": changed("benchmarks.json", { results: [] }),
    });
    expect(stripTile("Scenarios run")).toBe("Scenarios rununavailablematrix.json could not be read");
    expect(stripTile("Engines tested")).toBe("Engines testedunavailablematrix.json could not be read");
    expect(stripTile("Injected bugs caught")).toBe(
      "Injected bugs caughtunavailablemutants.json has not been generated",
    );
    expect(stripTile("Rewrite time over the floor")).toBe(
      "Rewrite time over the floorunavailablebenchmarks.json holds no rows",
    );
    expect(stripTile("Seeds explored")).toContain("3,000 seeds");
    const emptyOf = { matrix: { cells: [] }, mutants: { mutants: [] }, cost: { operations: [] } };
    act(() => {
      store.update((s) => ({
        ...s,
        evidence: {
          ...s.evidence,
          matrix: { status: "ready", data: { ...fixture("matrix.json", "matrix"), ...emptyOf.matrix } },
          mutants: { status: "ready", data: { ...fixture("mutants.json", "mutants"), ...emptyOf.mutants } },
        },
      }));
    });
    expect(stripTile("Scenarios run")).toContain("matrix.json holds no rows");
    expect(stripTile("Injected bugs caught")).toContain("mutants.json holds no rows");
  });

  it("does not doubt a number whose source is not a top-level file or is still loading", async () => {
    const { store } = await started({ "cost.json": changed("cost.json", { operations: [] }) });
    const summary = fixture("summary.json", "summary");
    const metric = (id: string, source: string) => ({ id, label: id, value: 5, unit: "things", source });
    act(() => {
      store.update((s) => ({
        ...s,
        evidence: {
          ...s.evidence,
          soak: { status: "loading" },
          summary: {
            status: "ready",
            data: {
              ...summary,
              metrics: [
                metric("seeds_explored", "soak.json"),
                metric("scenarios_run", "raw/runs.jsonl"),
                metric("engines_tested", "cost.json"),
              ],
            },
          },
        },
      }));
    });
    expect(stripTile("Seeds explored")).toContain("5 seeds");
    expect(stripTile("Scenarios run")).toContain("5 scenarios");
    expect(stripTile("Engines tested")).toContain("cost.json holds no rows");
  });

  it("says so when no evidence has been generated, and shows no sample data", async () => {
    await started({ "*": "missing" });
    expect(
      screen.getByText("No evidence has been generated yet, so there are no numbers to show."),
    ).toBeTruthy();
    expect(screen.getByText("No scenario has been generated yet")).toBeTruthy();
    expect(screen.queryByText(/sample/i)).toBeNull();
    const picker = screen.getByRole<HTMLSelectElement>("combobox", { name: "Scenario" });
    expect(picker.disabled).toBe(true);
    expect(
      within(picker)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["none available"]);
  });

  it("shows loading states before the evidence arrives", () => {
    renderApp(makeHarness());
    expect(screen.getAllByText("source not read yet")).toHaveLength(6);
    expect(screen.getByRole<HTMLSelectElement>("combobox", { name: "Scenario" }).disabled).toBe(false);
    expect(screen.getByText("Loading the scenario")).toBeTruthy();
  });

  it("shows why the summary could not be read, and placeholders for absent metrics", async () => {
    const { store } = await started({ "summary.json": "{ nope" });
    expect(screen.getByText(/^The summary could not be read: The file is not valid JSON/)).toBeTruthy();
    const summary = fixture("summary.json", "summary");
    act(() => {
      store.update((s) => ({
        ...s,
        evidence: {
          ...s.evidence,
          summary: {
            status: "ready",
            data: {
              ...summary,
              metrics: [
                { id: "seeds_explored", label: "Seeds", value: null, unit: "seeds", source: "soak.json" },
              ],
            },
          },
        },
      }));
    });
    expect(screen.getAllByText("not in the summary")).toHaveLength(4);
    expect(stripTile("Seeds explored")).toContain("n/a");
  });

  it("switches views from the tab list and toggles the theme", async () => {
    const { store } = await started();
    await userEvent.click(screen.getByRole("tab", { name: "Injected bugs" }));
    expect(await screen.findByRole("heading", { name: "Injected bugs" })).toBeTruthy();
    expect(screen.getByRole("tabpanel", { name: "Injected bugs" })).toBeTruthy();
    expect(store.getSnapshot().view).toBe("teeth");
    await userEvent.click(screen.getByRole("switch", { name: "Dark theme" }));
    expect(store.getSnapshot().theme).toBe("dark");
    expect(screen.getByRole("switch", { name: "Dark theme" }).getAttribute("aria-checked")).toBe("true");
  });
});

describe("time-lapse view", () => {
  it("shows the scenario, the narration, the totals and the legend", async () => {
    await started();
    expect(screen.getByRole("heading", { name: "Fragment and heal (sample data)" })).toBeTruthy();
    expect(narration()).toBe("DuckDB appended 6 data files (snapshot 1)");
    const panel = screen.getByRole("complementary", { name: "Table totals at this frame" });
    expect(within(panel).getByText("Data files").nextElementSibling?.textContent).toBe("6 files");
    // Requests are those of maintenance runs; before the first run there are none to count.
    expect(within(panel).getByRole("heading", { name: "Maintenance requests so far" })).toBeTruthy();
    expect(within(panel).getByText("Class A").nextElementSibling?.textContent).toBe("none yet");
    expect(within(panel).getByText("Class B").nextElementSibling?.textContent).toBe("none yet");
    expect(within(panel).getByText(/the requests of the writers are not in these documents\.$/)).toBeTruthy();
    expect(screen.getByText("File color: size against the 128 MiB target.", { exact: false })).toBeTruthy();
    expect(within(panel).getByText(/^Class A: PUT, COPY, multipart and LIST requests\./)).toBeTruthy();
    expect(screen.getByText("Highlighted partition:")).toBeTruthy();
    expect(screen.getByText("Other partitions, shown muted:")).toBeTruthy();
    const swatches = screen
      .getAllByText("1/2 to 1.5 times target (well-sized)")
      .map((li) => li.firstElementChild?.className);
    expect(swatches).toEqual([
      "hero__swatch hero__swatch--near",
      "hero__swatch hero__swatch--near hero__swatch--muted",
    ]);
    expect(
      screen.getByText("textured share at the bottom of a file: rows removed by delete files"),
    ).toBeTruthy();
    expect(screen.getByText("bar at the left edge: this frame changed the partition")).toBeTruthy();
    expect(screen.getByText("baseline: 0 files")).toBeTruthy();
    expect(screen.getByRole("img", { name: /^Table state at frame 1 of 61: 6 data files/ })).toBeTruthy();
    expect(canvasContext.fillRect).toHaveBeenCalled();
  });

  it("steps with the buttons and the scrubber, and plays and pauses", async () => {
    const { store } = await started();
    const slider = screen.getByRole("slider", { name: /^Frame/ });
    expect(slider.getAttribute("aria-valuetext")).toBe("Frame 1 of 61");
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Previous frame" }).disabled).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Next frame" }));
    expect(narration()).toBe("DuckDB appended 6 data files (snapshot 2)");
    fireEvent.change(slider, { target: { value: "61" } });
    expect(narration()).toBe("tidewater orphans deleted 4 objects from storage (no new snapshot)");
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Next frame" }).disabled).toBe(true);
    expect(screen.getByText("Simulated time: 5 d 4 h")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(store.getSnapshot().hero).toMatchObject({ frame: 0, playing: true });
    expect(document.querySelector(".hero__narration")?.getAttribute("aria-live")).toBe("off");
    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(store.getSnapshot().hero.playing).toBe(false);
  });

  it("highlights one partition and lets the user pick another", async () => {
    await started();
    const group = screen.getByRole("group", { name: /^Partitions/ });
    const pressed = () =>
      within(group)
        .getAllByRole("button")
        .filter((b) => b.getAttribute("aria-pressed") === "true")
        .map((b) => b.getAttribute("title"));
    expect(pressed()).toEqual(["region=eu-west"]);
    await userEvent.click(within(group).getByRole("button", { name: /us-east/ }));
    expect(pressed()).toEqual(["region=us-east"]);
    expect(screen.getByText("region=us-east", { selector: "code" })).toBeTruthy();
  });

  it("marks the partitions the current frame changed, apart from the highlight", async () => {
    await started();
    const group = screen.getByRole("group", { name: /^Partitions/ });
    const marked = () =>
      within(group)
        .getAllByRole("button")
        .filter((b) => b.textContent.includes(", changed in this frame"))
        .map((b) => b.getAttribute("title"));
    const slider = screen.getByRole("slider", { name: /^Frame/ });
    fireEvent.change(slider, { target: { value: "55" } });
    expect(narration()).toContain("in region=eu-central");
    expect(marked()).toEqual(["region=eu-central"]);
    expect(within(group).getByRole("button", { pressed: true }).getAttribute("title")).toBe("region=eu-west");
  });

  it("lists the files of the highlighted partition as text, for keyboard and screen reader users", async () => {
    await started();
    fireEvent.change(screen.getByRole("slider", { name: /^Frame/ }), { target: { value: "55" } });
    const frame = fixture("scenarios/fragment-and-heal.json", "scenario").frames[54];
    const files = frame?.partitions.find((p) => p.partition === "region=eu-west")?.files ?? [];
    expect(files.length).toBeGreaterThan(0);
    const summary = screen.getByText(`Files in region=eu-west (${files.length})`);
    expect(summary.tagName).toBe("SUMMARY");
    const table = screen.getByRole("table", {
      name: "Data files in the highlighted partition at this frame",
    });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getByRole("rowheader").textContent)).toEqual(
      files.map((f) => String(f[0])),
    );
    expect(rows[0]?.textContent).toMatch(/MiB/);
  });

  it("stops drawing and listening when the scenario changes and when the view goes away", async () => {
    const { store, controller } = await started();
    const canvas = screen.getByRole<HTMLCanvasElement>("img", { name: /^Table state/ });
    expect(resizeObservers).toHaveLength(1);
    expect(resizeObservers[0]?.disconnected).toBe(false);
    // Another scenario is another binding: the first observer is let go and a second one made.
    await act(async () => {
      controller.selectScenario("append-only");
      await Promise.resolve();
    });
    await screen.findByRole("heading", {
      level: 2,
      name: fixture("scenarios/append-only.json", "scenario").title,
    });
    expect(resizeObservers).toHaveLength(2);
    expect(resizeObservers[0]?.disconnected).toBe(true);
    expect(resizeObservers[1]?.disconnected).toBe(false);
    // Away from the time-lapse nothing is left: no observer, no drawing on a store change, and
    // the canvas that was on screen no longer answers the pointer.
    act(() => {
      controller.navigate("matrix");
    });
    expect(resizeObservers[1]?.disconnected).toBe(true);
    canvasContext.clearRect.mockClear();
    act(() => {
      controller.setFrame(2);
      controller.toggleTheme();
    });
    expect(canvasContext.clearRect).not.toHaveBeenCalled();
    fireEvent.pointerMove(canvas, { clientX: 12, clientY: 4 });
    expect(store.getSnapshot().hero.hover).toBeNull();
  });

  it("redraws on resize and reports the file under the pointer", async () => {
    const { store } = await started();
    const canvas = screen.getByRole<HTMLCanvasElement>("img", { name: /^Table state/ });
    canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: 800, height: 320 }) as DOMRect;
    canvasContext.fillRect.mockClear();
    act(() => {
      resizeObservers.forEach((o) => {
        o.fire();
      });
    });
    expect(canvas.width).toBe(800);
    expect(canvasContext.fillRect).toHaveBeenCalled();
    fireEvent.pointerMove(canvas, { clientX: 12, clientY: 4 });
    expect(store.getSnapshot().hero.hover?.partition).toBe("region=ap-east");
    expect(
      screen.getByText(
        /^File \d+ in region=ap-east: .* MiB, .* rows, 0% of rows removed by 0 delete files\.$/,
      ),
    ).toBeTruthy();
    fireEvent.pointerLeave(canvas);
    expect(
      screen.getByText(
        "For one file's size and delete burden, point at it in the picture or open the file list in the totals panel.",
      ),
    ).toBeTruthy();
    fireEvent.click(canvas, { clientX: 4, clientY: 318 });
    expect(store.getSnapshot().hero.focus).toBe("region=us-west");
    fireEvent.click(canvas, { clientX: 4, clientY: 5000 });
    expect(store.getSnapshot().hero.focus).toBe("region=us-west");
  });

  it("offers the scenarios listed in the matrix and loads the one chosen", async () => {
    await started();
    const select = screen.getByRole("combobox", { name: "Scenario" });
    expect(within(select).getAllByRole("option")).toHaveLength(7);
    await userEvent.selectOptions(select, "merge-pressure");
    expect(await screen.findByRole("heading", { name: "Merge pressure (sample data)" })).toBeTruthy();
    await userEvent.selectOptions(select, "two-maintainers");
    expect(await screen.findByText("No scenario has been generated yet")).toBeTruthy();
  });

  it("explains a scenario with no maintenance", async () => {
    await started({ "scenarios/fragment-and-heal.json": fixtureText("scenarios/append-only.json") });
    expect(screen.getByText("No maintenance ran in this scenario.")).toBeTruthy();
    expect(screen.getByRole("slider", { name: /^Frame/ })).toBeTruthy();
    // The picker names the scenario on screen, and the picture is sized for its three bands.
    expect(screen.getByRole<HTMLSelectElement>("combobox", { name: "Scenario" }).value).toBe("append-only");
    expect(document.querySelector(".hero__picture")?.getAttribute("data-bands")).toBe("3");
  });

  it("explains a scenario with no frames", async () => {
    await started({
      "scenarios/fragment-and-heal.json": changed("scenarios/append-only.json", { frames: [] }),
    });
    expect(screen.getByText("This scenario has no frames")).toBeTruthy();
  });

  it("shows the reason when the scenario file is invalid", async () => {
    await started({
      "scenarios/fragment-and-heal.json": changed("scenarios/append-only.json", { frames: 3 }),
    });
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("The scenario could not be shown");
    expect(alert.textContent).toContain("at /frames: must be array");
    expect(alert.textContent).toContain("scenarios/fragment-and-heal.json");
  });

  it("offers to try again after a failed fetch, and not for a file that is itself at fault", async () => {
    const replies: Record<string, Reply> = { "scenarios/fragment-and-heal.json": { status: 503 } };
    const harness = await started(replies);
    expect(screen.getByRole("alert").textContent).toContain("The server answered with status 503.");
    replies["scenarios/fragment-and-heal.json"] = changed("scenarios/append-only.json", { frames: 3 });
    await userEvent.click(within(screen.getByRole("alert")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/at \/frames: must be array/)).toBeTruthy();
    const alert = screen.getByRole("alert");
    expect(within(alert).queryByRole("button", { name: "Try again" })).toBeNull();
    expect(alert.textContent).toContain("The file itself is at fault, so loading it again will not help.");
    replies["scenarios/fragment-and-heal.json"] = new Error("offline");
    await act(() => harness.controller.start());
    expect(screen.getByRole("alert").textContent).toContain("The file could not be fetched (offline).");
    expect(within(screen.getByRole("alert")).getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

describe("matrix view", () => {
  it("shows a cell per engine and scenario with a labelled result", async () => {
    await started({}, "matrix");
    const table = await screen.findByRole("table", { name: /^Rows are scenarios/ });
    expect(within(table).getAllByRole("row")).toHaveLength(8);
    expect(within(table).getAllByRole("button")).toHaveLength(28);
    const finding = within(table).getByRole("button", {
      name: /^engine-b on race-the-merge, model tier: Finding: I5 \(no resurrection\)\./,
    });
    expect(finding.textContent).toBe("Finding: I5 (no resurrection)");
    expect(finding.className).toContain("matrix__cell--finding");
    expect(within(table).getAllByText("Pass")[0]?.closest("button")?.className).toContain(
      "matrix__cell--pass",
    );
    // The tier is stated once for the table, not in every cell.
    expect(within(table).queryByText("model tier")).toBeNull();
    expect(
      screen.getByText(
        "Every cell opens its recorded reason and, where one was kept, its playback. Every cell belongs to the model tier: a SQLite catalog and local files behind a counting store, with a manual clock.",
      ),
    ).toBeTruthy();
    expect(within(table).getAllByText("Not run")).toHaveLength(4);
    // A cell whose subject did not occur, and a violation that did not repeat, are not passes.
    const idle = within(table).getByRole("button", {
      name: /^engine-c on merge-pressure, model tier: Not exercised\./,
    });
    expect(idle.className).toContain("matrix__cell--not_exercised");
    expect(idle.className).not.toContain("pass");
    const seen = within(table).getByRole("button", {
      name: /^engine-c on race-the-merge, model tier: Observed: I2 \(time travel\)\./,
    });
    expect(seen.className).toContain("matrix__cell--observed");
    // Every status is counted on its own line; the passes are 18 of the 28 cells.
    const legend = screen.getByRole("list", { name: /^Cell results/ });
    expect(
      within(legend)
        .getAllByRole("listitem")
        .map((li) => li.textContent.replace(/:.*/, "")),
    ).toEqual([
      "Finding2 cells",
      "Observed1 cell",
      "Unsupported2 cells",
      "Not exercised1 cell",
      "Not run4 cells",
      "Pass18 cells",
    ]);
    // No two statuses share an icon: an observed violation does not look like a finding.
    const icons = within(legend)
      .getAllByRole("listitem")
      .map((li) => li.querySelector(".tw-badge path")?.getAttribute("d"));
    expect(icons.every((d) => typeof d === "string")).toBe(true);
    expect(new Set(icons).size).toBe(6);
    // An engine's note is shown with its name, and its column says there is one.
    const notes = screen.getByRole("region", { name: "* Notes on engines" });
    // A secondary section starts under a wave divider.
    expect(notes.querySelector(":scope > .tw-wave")).not.toBeNull();
    expect(notes.textContent).toContain("engine-a 1.2.3-sampleInvented engine for interface tests.");
    expect(within(table).getByRole("columnheader", { name: /^engine-a 1\.2\.3-sample\s\*$/ })).toBeTruthy();
    expect(within(table).getAllByText("Unsupported")).toHaveLength(2);
    expect(screen.getByText(/every invariant held on every seed$/)).toBeTruthy();
  });

  it("opens the playback of a finding with the violating step selected and the affected rows", async () => {
    const { store } = await started({}, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^engine-b on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on engine-b" });
    expect(
      await within(panel).findByText("Invariant I5 (no resurrection) violated at step 8 of 10"),
    ).toBeTruthy();
    expect(
      within(panel).getByText("pending report (not yet reported to the maintainers of the engine)"),
    ).toBeTruthy();
    expect(scrolledIntoView).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(panel);
    const slider = within(panel).getByRole("slider", { name: /^Step/ });
    expect(slider.getAttribute("aria-valuetext")).toBe("Step 8 of 10");
    const rows = within(panel).getByRole("table", { name: "Affected rows" });
    expect(within(rows).getAllByText("reappears after its delete")).toHaveLength(3);
    expect(within(rows).getByRole("row", { name: /^1842/ }).textContent).toBe(
      "1842reappears after its delete68",
    );
    expect(within(panel).getByText("data/ts_day=2026-12-01/00007-sample.parquet")).toBeTruthy();
    const log = within(panel)
      .getAllByRole("listitem")
      .filter((li) => li.closest(".playback__log"));
    expect(log).toHaveLength(10);
    expect(panel.querySelector('[aria-current="step"]')?.textContent).toContain(
      "An invariant was violated at this step",
    );
    expect(panel.querySelectorAll(".lanes__mark--violation")).toHaveLength(2);

    fireEvent.change(slider, { target: { value: "4" } });
    expect(store.getSnapshot().matrix.step).toBe(4);
    expect(panel.querySelector(".playback__narration")?.textContent).toBe(
      "harness advanced the clock by 1 min",
    );
    expect(scrolledIntoView).toHaveBeenCalledTimes(1);
    // Step buttons give a full-size target where the lane columns are narrow.
    await userEvent.click(within(panel).getByRole("button", { name: "Next step" }));
    expect(store.getSnapshot().matrix.step).toBe(5);
    await userEvent.click(within(panel).getByRole("button", { name: "Previous step" }));
    expect(store.getSnapshot().matrix.step).toBe(4);
    const lanes = within(panel).getByRole("group", { name: /^Steps by lane/ });
    expect(within(lanes).getAllByRole("button")).toHaveLength(10);
    expect(within(lanes).getByRole("button", { pressed: true }).getAttribute("aria-label")).toBe(
      "Step 4, storage: harness advanced the clock by 1 min",
    );
    expect(within(lanes).queryByText(/scroll sideways/)).toBeNull();
    await userEvent.click(within(panel).getByRole("button", { name: /^Step 1 writer/ }));
    expect(panel.querySelector(".playback__narration")?.textContent).toBe(
      "DuckDB appended 4 data files in ts_day=2026-12-01 (snapshot 1)",
    );
    expect(store.getSnapshot().matrix.step).toBe(1);
    const sixth = panel.querySelectorAll(".lanes__step")[5];
    if (!sixth) throw new Error("no sixth step");
    fireEvent.click(sixth);
    expect(store.getSnapshot().matrix.step).toBe(6);
    fireEvent.change(slider, { target: { value: "10" } });
    expect(store.getSnapshot().matrix.step).toBe(10);

    await userEvent.click(within(panel).getByRole("button", { name: "Close playback" }));
    expect(screen.queryByRole("region", { name: "race-the-merge on engine-b" })).toBeNull();
  });

  it("shows a clean playback, and toggles a cell closed", async () => {
    await started({}, "matrix");
    const cell = await screen.findByRole("button", { name: /^tidewater on race-the-merge/ });
    await userEvent.click(cell);
    expect(await screen.findByText("No invariant was violated in this run")).toBeTruthy();
    expect(
      screen.getAllByText(
        /validation conflict in ts_day=2026-12-01: a concurrent commit added position deletes/,
      ).length,
    ).toBeGreaterThan(0);
    expect(cell.getAttribute("aria-expanded")).toBe("true");
    await userEvent.click(cell);
    expect(cell.getAttribute("aria-expanded")).toBe("false");
  });

  it("says when a cell has no playback, and shows playback load failures", async () => {
    await started({ "playbacks/engine-b--race-the-merge.json": "missing" }, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^engine-c on crash-mid-rewrite/ }));
    expect(screen.getByText("No playback was recorded for this cell")).toBeTruthy();
    expect(screen.getByText("Sample: engine not installed on this machine.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^engine-b on race-the-merge/ }));
    expect(await screen.findByText("No scenario playback has been generated yet")).toBeTruthy();
  });

  it("says that the report of a finding is pending, and offers no playback of it", async () => {
    const matrix = fixture("matrix.json", "matrix");
    const cells = matrix.cells.map((cell) =>
      cell.engine === "engine-b" && cell.scenario === "race-the-merge"
        ? {
            engine: cell.engine,
            scenario: cell.scenario,
            tier: cell.tier,
            status: cell.status,
            reason: "report pending",
            disclosure: "pending",
          }
        : cell,
    );
    await started({ "matrix.json": changed("matrix.json", { cells }) }, "matrix");
    const cell = await screen.findByRole("button", {
      name: "engine-b on race-the-merge, model tier: Finding, report pending. Show details.",
    });
    expect(cell.textContent).toContain("Finding, report pending");
    const legend = screen.getByRole("list", { name: "Cell results, with the number of cells of each" });
    expect(
      within(legend).getByText(/an invariant was violated; .*, or says that the report is pending/),
    ).toBeTruthy();
    await userEvent.click(cell);
    const panel = screen.getByRole("region", { name: "race-the-merge on engine-b" });
    expect(within(panel).getByText("The details of this result are withheld")).toBeTruthy();
    expect(within(panel).queryByRole("slider")).toBeNull();
    expect(within(panel).queryByText("Close playback")).toBeNull();
  });

  it("covers the empty, missing, error and playback-without-steps states", async () => {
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
              data: { ...fixture("playbacks/tidewater--race-the-merge.json", "playback"), steps: [] },
            },
          },
        },
      }));
    });
    expect(screen.getAllByText("no cell").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: /^tidewater on race-the-merge/ })).toHaveLength(2);
    // A row that mixes tiers names the tier in each of its cells, and the note explains both.
    expect(screen.getByText("model tier")).toBeTruthy();
    expect(screen.getByText("engine tier")).toBeTruthy();
    expect(screen.getByText(/Cells belong to two tiers, named in each row that mixes them\./)).toBeTruthy();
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
});

describe("cost view", () => {
  it("compares predicted and measured per operation, with units", async () => {
    await started({}, "cost");
    const table = await screen.findByRole("table", { name: /^All measures per operation/ });
    const row = within(table).getByRole("row", { name: /^Compact 288 small files/ });
    expect(row.textContent).toContain("64 predicted");
    expect(row.textContent).toContain("66 measured (error -3%)");
    expect(row.textContent).toContain("2.2 GiB measured (error 0%)");
    expect(row.textContent).toContain("$0.00041 measured");
    expect(row.textContent).toContain("40 Class A296 Class B");
    expect(row.textContent).toContain("41 full reads");
    expect(
      screen.getByText(/Class A is PUT, COPY, multipart and LIST requests; Class B is GET and HEAD/),
    ).toBeTruthy();
    expect(
      screen.getByText(/\$4\.50 per million Class A requests, \$0\.36 per million Class B requests/),
    ).toBeTruthy();
    expect(
      screen.getByText(
        /Median absolute prediction error over the \d+ operations below, as published in the report: Class A 5.2%, Class B 2.5%, bytes written 0%\./,
      ),
    ).toBeTruthy();
    expect(screen.getAllByText("66 requests").length).toBe(1);
    expect(screen.getByText("predicted by the cost model")).toBeTruthy();
  });

  it("switches the measure and the price table", async () => {
    const { store } = await started({}, "cost");
    await userEvent.click(await screen.findByRole("tab", { name: "Dollars" }));
    expect(store.getSnapshot().cost.measure).toBe("dollars");
    expect(screen.getByRole("tabpanel", { name: "Dollars" }).textContent).toContain("$0.00041");
    await userEvent.click(screen.getByRole("tab", { name: "Bytes written" }));
    expect(screen.getByRole("tabpanel", { name: "Bytes written" }).textContent).toContain("2.2 GiB");
    expect(screen.queryByText(/Prices not verified/)).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Amazon S3 Standard (sample data)" }));
    expect(screen.getByText(/Prices not verified against the source page/)).toBeTruthy();
    expect(
      screen.getByRole("table", {
        name: /Request dollars use the Amazon S3 Standard \(sample data\) prices/,
      }),
    ).toBeTruthy();
  });

  it("recomputes the payback when the sliders move", async () => {
    await started({}, "cost");
    const payback = () => document.querySelector(".whatif__headline dd")?.textContent;
    await screen.findByRole("heading", { name: /^What if/ });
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
    const bases = screen.getByRole("heading", { name: "Two payback figures, two bases" }).parentElement;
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
      screen.getByRole("combobox", { name: "Start from measured operation" }),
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
    const engines = screen.getByRole("table", { name: /^The same compaction on each engine\./ });
    expect(within(engines).getByRole("row", { name: /^tidewater/ }).textContent).toContain("288 to 22 files");
    const absent = within(engines).getByRole("row", { name: /^engine-c/ });
    expect(absent.textContent).toContain("not run: Sample: engine not installed on this machine.");
    // The status that is not "ran" has a badge too, with the icon of a row that did not run.
    expect(absent.querySelector(".tw-badge--neutral")?.textContent).toBe("not run");
    expect(
      within(engines)
        .getByRole("row", { name: /^tidewater/ })
        .querySelector(".tw-badge--good"),
    ).not.toBeNull();
  });

  it("covers the empty and error states, and optional fields left out", async () => {
    const harness = await started({ "cost.json": changed("cost.json", { operations: [] }) }, "cost");
    expect(await screen.findByText("The cost file has no measured operations")).toBeTruthy();
    const cost = fixture("cost.json", "cost");
    const benchmarks = fixture("benchmarks.json", "benchmarks");
    const first = benchmarks.results[0];
    const ran = benchmarks.engines[0];
    if (!first || !ran) throw new Error("the benchmarks fixture changed shape");
    act(() => {
      harness.store.update((s) => ({
        ...s,
        evidence: {
          ...s.evidence,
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
        },
      }));
    });
    expect(screen.getByText("No compaction to start from")).toBeTruthy();
    expect(screen.queryByText(/Median absolute prediction error/)).toBeNull();
    expect(screen.getByText("missed (at most 1.5 x the floor)")).toBeTruthy();
    // The status is a badge now, so the sentence is read from the cell that holds both parts.
    const failed = screen.getByText("failed").closest("td");
    expect(failed?.textContent).toBe("failed: no reason recorded");
    expect(failed?.querySelector(".tw-badge--critical")).not.toBeNull();
    act(() => {
      harness.store.update((s) => ({
        ...s,
        evidence: {
          ...s.evidence,
          cost: { status: "error", path: "cost.json", reason: "broken" },
          benchmarks: { status: "ready", data: { ...benchmarks, results: [], engines: [] } },
        },
      }));
    });
    expect(screen.getByRole("alert").textContent).toContain("broken");
    expect(screen.queryByRole("table")).toBeNull();
    // The benchmarks section keeps its heading and says so when its file is absent.
    act(() => {
      harness.store.update((s) => ({
        ...s,
        evidence: { ...s.evidence, benchmarks: { status: "missing", path: "benchmarks.json" } },
      }));
    });
    expect(screen.getByRole("region", { name: "Benchmarks" }).textContent).toContain(
      "No benchmark report has been generated yet. Run make report to write evidence/benchmarks.json.",
    );
  });
});

describe("teeth view", () => {
  it("lists every injected bug with its detections, other violations and decision", async () => {
    await started({}, "teeth");
    const table = await screen.findByRole("table", { name: /^Injected bugs, measured/ });
    // 18 bugs and the header; three rows carry a decision line under them.
    expect(within(table).getAllByRole("row")).toHaveLength(22);
    expect(document.querySelector(".teeth__summary")?.textContent).toBe(
      "15 of 17 injected bugs that ran were detected in at least one search. Each ran 20 independent searches with a budget of 4,000 steps.",
    );
    const counts = screen.getByRole("list", { name: "Rows by outcome" });
    expect(
      within(counts)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "1 miss (detected in fewer searches than required)",
      "1 left undetected by a recorded decision",
      "1 not applicable, left out of the count",
      "1 with other violations",
    ]);
    expect(screen.getByRole("heading", { name: "Injected bugs" })).toBeTruthy();
    expect(
      screen.getByText(/^Each row is a known bug patched into a copy of the maintenance code\./),
    ).toBeTruthy();
    // One order at every width: the miss, the detected rows, undetected by decision, not applicable.
    expect(screen.getByText(/^Injected bugs, measured: 18 rows /).textContent).toBe(
      "Injected bugs, measured: 18 rows (17 ran, 1 not applicable). Order: misses, detected, undetected by decision, not applicable.",
    );
    const ids = within(table)
      .getAllByRole("rowheader")
      .map((th) => th.textContent);
    expect(ids.slice(0, 3)).toEqual(["B17", "B01", "B02"]);
    expect(ids.slice(-2)).toEqual(["B06", "B13"]);
    expect(ids).toContain("B06+P01");
    const cell = (id: string, label: string) =>
      [...within(table).getAllByRole("row")]
        .find((row) => row.querySelector("th")?.textContent === id)
        ?.querySelector(`[data-label="${label}"]`);
    expect(cell("B01", "Detected")?.textContent).toBe("20 of 20 searches");
    expect(cell("B01", "Other violations")?.textContent).toBe("0 of 20 searches");
    expect(cell("B01", "Fired in detecting searches")?.textContent).toBe("I5");
    expect(screen.getByText(/^Invariants: I1: logical content invariant; /).textContent).toContain(
      "I5: no resurrection",
    );
    expect(screen.getByText(/^Strip under a count, one segment per search:/).textContent).toBe(
      "Strip under a count, one segment per search: detected other violation nothing found",
    );
    const noteOf = (id: string) =>
      [...within(table).getAllByRole("row")].find((row) => row.querySelector("th")?.textContent === id)
        ?.nextElementSibling;
    expect(cell("B01", "Median steps to detection")?.textContent).toMatch(/\d+ steps/);
    expect(cell("B01", "Detections required")?.textContent).toBe("at least 1 search");
    // A detected row has no decision line; the table has no Decision column.
    expect(noteOf("B01")?.className).not.toContain("tw-table__note");
    expect(within(table).queryByRole("columnheader", { name: "Decision" })).toBeNull();
    // Undetected by decision: the decision text is shown, and the row is not a miss.
    expect(cell("B06", "Detected")?.textContent).toBe("0 of 20 searches, by decision");
    expect(cell("B06", "Detections required")?.textContent).toBe("none, by decision");
    expect(noteOf("B06")?.className).toContain("tw-table__note");
    // The first sentence of the decision is in the row; the whole text is behind a disclosure.
    expect(noteOf("B06")?.querySelector(".teeth__decision-lead")?.textContent).toBe(
      "Why: Sample decision: the race needs a commit during listing.",
    );
    expect(noteOf("B06")?.querySelector("details")?.open).toBe(false);
    expect(noteOf("B06")?.querySelector("td")?.getAttribute("colspan")).toBe("10");
    // A miss against the requirement, with no decision in the document.
    expect(cell("B17", "Detected")?.textContent).toBe("0 of 20 searches");
    expect(cell("B17", "Detected")?.querySelector(".tw-badge--critical")).not.toBeNull();
    // The disclosure holds what follows the first sentence, and does not repeat it.
    expect(noteOf("B06")?.querySelector("details summary")?.textContent).toBe("The rest of the decision");
    expect(noteOf("B06")?.querySelector("details p")?.textContent).toBe("A targeted fault was added for it.");
    // A row without a decision says so in a plain line, with nothing to open.
    expect(noteOf("B17")?.textContent).toBe("Decision: none recorded.");
    expect(noteOf("B17")?.querySelector("details")).toBeNull();
    expect(noteOf("B06")?.className).toContain("teeth__row--by_decision");
    expect(noteOf("B17")?.className).toContain("teeth__row--missed");
    // Detected and other violations are two columns and are never added.
    expect(cell("B14", "Detected")?.textContent).toBe("17 of 20 searches");
    expect(cell("B14", "Other violations")?.textContent).toBe("1 of 20 searchesI1");
    const marks = [...(cell("B14", "Detected")?.querySelectorAll(".teeth__mark") ?? [])];
    expect(marks.map((mark) => mark.getAttribute("class")?.replace("teeth__mark teeth__mark--", ""))).toEqual(
      [...Array.from({ length: 17 }, () => "detected"), "other", "clean", "clean"],
    );
    expect(cell("B13", "Detected")?.textContent).toBe("not applicable");
    expect(cell("B13", "Other violations")?.textContent).toBe("n/a");
    expect(cell("B13", "Detections required")?.textContent).toBe("n/a");
    // A decision of one sentence is whole in the row and has no disclosure.
    expect(noteOf("B13")?.textContent).toBe("Why: Sample decision: format v3 is out of scope for this run.");
    expect(noteOf("B13")?.querySelector("details")).toBeNull();
    // The control searches: clean, and the maintenance in them had work.
    const control = screen.getByRole("region", { name: "Control searches" });
    expect(control.querySelector(":scope > .tw-wave")).not.toBeNull();
    expect(control.textContent).toContain("20 searches, 0 violations.");
    const work = within(control).getByRole("table", { name: "Maintenance in the control searches" });
    expect(within(work).getByRole("row", { name: /^Compaction/ }).textContent).toBe(
      "Compaction177 runs121 of 177 runs",
    );
    expect(within(work).getByRole("row", { name: /^Orphan cleanup/ }).textContent).toBe(
      "Orphan cleanup81 runs0 of 81 runs, no work",
    );
  });

  it("reads a document written before requirements, other violations and the control existed", async () => {
    const old = fixture("mutants.json", "mutants");
    const strip = (mutant: (typeof old.mutants)[number]) => ({
      ...mutant,
      other: undefined,
      other_fired: undefined,
      required: undefined,
      results: undefined,
    });
    await started(
      { "mutants.json": changed("mutants.json", { control: undefined, mutants: old.mutants.map(strip) }) },
      "teeth",
    );
    const table = await screen.findByRole("table", { name: /^Injected bugs, measured/ });
    const row = (id: string) =>
      [...within(table).getAllByRole("row")].find((r) => r.querySelector("th")?.textContent === id);
    // Without a requirement, an undetected bug with a decision is decided and one without is a miss.
    expect(row("B06")?.textContent).toContain("0 of 20 searches, by decision");
    expect(row("B17")?.querySelector(".tw-badge--critical")).not.toBeNull();
    expect(row("B14")?.querySelector('[data-label="Other violations"]')?.textContent).toBe("n/a");
    // Without per-search results the strip still has one segment per search, from the counts.
    const marks = [...(row("B14")?.querySelectorAll(".teeth__mark") ?? [])].map((mark) =>
      mark.getAttribute("class")?.replace("teeth__mark teeth__mark--", ""),
    );
    expect(marks).toEqual([...Array.from({ length: 17 }, () => "detected"), "clean", "clean", "clean"]);
    expect(screen.queryByRole("region", { name: "Control searches" })).toBeNull();
  });

  it("keeps the soak section in place while it loads, and says when it is absent or broken", async () => {
    const { store } = await started({ "soak.json": "missing" }, "teeth");
    const soak = await screen.findByRole("region", { name: "Soak run" });
    expect(soak.textContent).toContain(
      "No soak run has been generated yet. Run make report to write evidence/soak.json.",
    );
    const set = (resource: object) => {
      act(() => {
        store.update((s) => ({ ...s, evidence: { ...s.evidence, soak: resource as never } }));
      });
    };
    set({ status: "loading" });
    expect(within(soak).getByRole("status").textContent).toBe("Loading the soak run");
    set({ status: "error", path: "soak.json", reason: "broken" });
    expect(within(soak).getByRole("status").textContent).toBe("The soak run could not be shown: broken");
  });

  it("shows the soak run with units", async () => {
    await started({}, "teeth");
    const soak = await screen.findByRole("region", { name: "Soak run" });
    // The label is the unit of a count, so the value does not repeat it.
    expect(soak.textContent).toContain("Steps1,200,000Seeds3,000Violations0Duration");
    expect(soak.textContent).toContain("30 min");
    expect(soak.textContent).toContain("667 steps per second");
    expect(soak.textContent).toContain("Stopped becauseit reached its step budget");
  });

  it("covers the empty state and a soak run with optional fields left out", async () => {
    const soak = fixture("soak.json", "soak");
    const minimal = { ...soak, workloads: undefined, stopped_by: undefined };
    await started(
      { "mutants.json": changed("mutants.json", { mutants: [] }), "soak.json": JSON.stringify(minimal) },
      "teeth",
    );
    expect(await screen.findByText("No injected bug has been run")).toBeTruthy();
    expect(screen.getAllByText("not recorded")).toHaveLength(2);
  });
});

describe("your report", () => {
  it("labels the page while a dropped report is shown, and leads back to the evidence", async () => {
    const harness = await started();
    await drop(harness, "mine.json", JSON.stringify(bundle()));
    const banner = screen.getByText("Showing your report:").closest("div");
    expect(banner?.textContent).toContain("mine.json");
    expect(banner?.textContent).toContain("is not sent anywhere");
    expect(screen.getByRole("heading", { name: "Merge pressure (sample data)" })).toBeTruthy();
    expect(within(screen.getByRole("combobox", { name: "Scenario" })).getAllByRole("option")).toHaveLength(1);
    expect(screen.queryByRole("link", { name: /^source:/ })).toBeNull();
    const strip = screen.getByRole("region", { name: "Summary of your report" });
    expect(within(strip).getByText("Your report")).toBeTruthy();
    expect([...strip.querySelectorAll(".strip__source")].map((source) => source.textContent)).toContain(
      "your report, mutants.json",
    );
    expect(screen.queryByRole("region", { name: "Evidence summary" })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Matrix" }));
    await userEvent.click(await screen.findByRole("button", { name: /^engine-b on race-the-merge/ }));
    expect(await screen.findByText("Invariant I5 (no resurrection) violated at step 8 of 10")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^tidewater on race-the-merge/ }));
    expect(screen.getByText("Your report has no scenario playback")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Back to published evidence" }));
    expect(screen.queryByText("Showing your report:")).toBeNull();
    expect(harness.store.getSnapshot().user).toBeNull();
  });

  it("opens a file chosen with the file picker", async () => {
    const harness = await started();
    const file = new File([fixtureText("soak.json")], "soak.json", { type: "application/json" });
    await userEvent.upload(screen.getByLabelText("Open a report file"), file);
    expect(await screen.findByText("Showing your report:")).toBeTruthy();
    expect(harness.store.getSnapshot().view).toBe("teeth");
    expect(await screen.findByRole("region", { name: "Soak run" })).toBeTruthy();
    expect(screen.queryByText(/has no injected-bug table/)).toBeNull();
    expect(
      screen.getByText("Your report has no summary document, so there are no totals to show for it."),
    ).toBeTruthy();
  });

  it("shows what a single-document report lacks in the other views", async () => {
    const harness = await started();
    await drop(harness, "bench.json", fixtureText("benchmarks.json"));
    expect(await screen.findByRole("heading", { name: "Benchmarks" })).toBeTruthy();
    expect(screen.queryByText(/has no cost report/)).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Injected bugs" }));
    expect(await screen.findByText("Your report has no injected-bug table")).toBeTruthy();
    await userEvent.click(screen.getByRole("tab", { name: "Matrix" }));
    expect(await screen.findByText("Your report has no conformance matrix")).toBeTruthy();
    await userEvent.click(screen.getByRole("tab", { name: "Time-lapse" }));
    expect(screen.getByText("Your report has no scenario")).toBeTruthy();
  });

  it("lists loose playbacks when the report has no matrix", async () => {
    const harness = await started();
    const playback = fixture("playbacks/engine-b--race-the-merge.json", "playback");
    await drop(harness, "play.json", JSON.stringify(playback));
    expect(await screen.findByText("Your report has no matrix, only playbacks. Choose one:")).toBeTruthy();
    expect(await screen.findByText("Invariant I5 (no resurrection) violated at step 8 of 10")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Close playback" }));
    await userEvent.click(screen.getByRole("button", { name: "race-the-merge on engine-b (model tier)" }));
    expect(screen.getByRole("region", { name: "race-the-merge on engine-b" })).toBeTruthy();
  });

  it("explains a rejected file in place of the view, with a way back", async () => {
    const harness = await started();
    await drop(harness, "notes.json", '{"schema_version": "0.3"}');
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("This report file cannot be shown");
    expect(alert.textContent).toContain(
      'notes.json: Unsupported report schema version "0.3"; this page reads version 1.0.',
    );
    expect(alert.textContent).toContain(
      "Nothing was loaded from this file. The summary above and the other tabs still show the published evidence.",
    );
    expect(screen.getByRole("region", { name: "Evidence summary" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Fragment and heal (sample data)" })).toBeNull();
    // The published evidence is still shown, so the button only closes the message.
    expect(within(alert).queryByRole("button", { name: "Back to published evidence" })).toBeNull();
    await userEvent.click(within(alert).getByRole("button", { name: "Close this message" }));
    expect(screen.getByRole("heading", { name: "Fragment and heal (sample data)" })).toBeTruthy();
  });

  it("renders report strings as text, never as markup", async () => {
    const harness = await started();
    const scenario = fixture("scenarios/append-only.json", "scenario");
    const hostile = {
      ...scenario,
      title: '<img src=x onerror="alert(1)">',
      description: "<script>alert(1)</script>",
    };
    await drop(harness, "x.json", JSON.stringify(hostile));
    expect(screen.getByRole("heading", { name: '<img src=x onerror="alert(1)">' })).toBeTruthy();
    expect(document.querySelector("img, script")).toBeNull();
  });
});

describe("first screen and scale", () => {
  it("draws a scale above the bands: one target-size file and the full width", async () => {
    await started();
    expect(document.querySelector(".hero__scale-label")?.textContent).toBe("128 MiB target");
    expect(document.querySelectorAll(".hero__scale-bracket line")).toHaveLength(3);
    expect(document.querySelector(".hero__scale-full")?.textContent).toMatch(
      /^full width: [\d.]+ (MiB|GiB)$/,
    );
  });

  it("says so when the full band width is less than one target-size file", async () => {
    await started({
      "scenarios/fragment-and-heal.json": changed("scenarios/append-only.json", {
        target_file_size_bytes: 64 * 1024 ** 3,
      }),
    });
    expect(document.querySelector(".hero__scale-label")?.textContent).toBe("scale");
    expect(document.querySelector(".hero__scale-bracket")).toBeNull();
    expect(document.querySelector(".hero__scale-full")?.textContent).toMatch(
      /^full width: .+, less than one 64 GiB target file$/,
    );
  });

  it("lets a target just above the data set the scale, so the bracket spans the band", async () => {
    const scenario = fixture("scenarios/append-only.json", "scenario");
    const largest = Math.max(
      ...scenario.frames.flatMap((f) =>
        f.partitions.map((p) => p.files.reduce((sum, file) => sum + file[1], 0)),
      ),
    );
    await started({
      "scenarios/fragment-and-heal.json": changed("scenarios/append-only.json", {
        target_file_size_bytes: Math.round(largest * 1.1),
      }),
    });
    const lines = [...document.querySelectorAll(".hero__scale-bracket line")];
    expect(lines.map((line) => line.getAttribute("x2"))).toEqual(["100.00%", "0", "100.00%"]);
    expect(document.querySelector(".hero__scale-full")).toBeNull();
  });

  it("reads a scenario file that carries the engine name as a prefix", async () => {
    await started({
      "scenarios/fragment-and-heal.json": "missing",
      "scenarios/tidewater-fragment-and-heal.json": changed("scenarios/append-only.json", {
        title: "Prefixed file",
      }),
    });
    expect(screen.getByRole("heading", { name: "Prefixed file" })).toBeTruthy();
    expect(screen.queryByText("No scenario has been generated yet")).toBeNull();
  });

  it("shows simulated time as elapsed since the first frame", async () => {
    const scenario = JSON.parse(changed("scenarios/append-only.json", {})) as {
      frames: { step: { sim_time_ms?: number } }[];
    };
    const epoch = 1_800_000_000_000;
    const frames = scenario.frames.map((frame, i) => ({
      ...frame,
      step: { ...frame.step, sim_time_ms: epoch + i * 3_600_000 },
    }));
    await started({ "scenarios/fragment-and-heal.json": changed("scenarios/append-only.json", { frames }) });
    expect(document.querySelector(".hero__time")?.textContent).toMatch(/^Simulated time: (0 s|\d+ h)$/);
  });

  it("keeps a short introduction and a short banner for the phone layout", async () => {
    await started({}, "matrix");
    expect(
      await screen.findByText(
        "One cell per engine and scenario. Where it ran, the harness checked the invariants after every step; a cell that did not run says why.",
      ),
    ).toBeTruthy();
    // The long form says the same and no more: it does not call the scenarios curated, which a
    // report the user opened need not be.
    expect(document.querySelector(".matrix .tw-lede--full")?.textContent).toBe(
      "One cell per engine and scenario. Where the scenario ran, the harness checked the invariants after every step; a cell that did not run says why.",
    );
    expect(document.querySelectorAll(".strip__unit--echo")).toHaveLength(4);
  });

  it("sets large prediction errors apart", async () => {
    await started({}, "cost");
    await screen.findByRole("heading", { name: /^What if/ });
    expect([...document.querySelectorAll(".cost__error--large")].map((e) => e.textContent)).toEqual([
      "-18.2%",
      "-16.5%",
    ]);
  });
});

describe("cell details", () => {
  it("shows what the scenario tests, what did not occur, and each fault on its own", async () => {
    await started({}, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^engine-c on merge-pressure/ }));
    const idle = screen.getByRole("region", { name: "merge-pressure on engine-c" });
    expect(idle.textContent).toContain(
      "What the scenario tests hereSample subject: compaction under piled-up delete files and removal of dangling deletes.",
    );
    // What did not occur is one sentence, said once.
    expect(idle.textContent).toContain(
      "ReasonNo dangling-delete removal committed a snapshot, and no compaction committed a snapshot, so what this scenario tests did not happen.The rest of the recorded reason",
    );
    expect(idle.textContent).not.toContain("What did not occur");
    expect(idle.textContent).not.toContain("dangling:committed");
    expect(within(idle).queryByRole("table", { name: /^Each fault on its own/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /^engine-a on ambiguous-commit/ }));
    const panel = screen.getByRole("region", { name: "ambiguous-commit on engine-a" });
    const faults = within(panel).getByRole("table", { name: /^Each fault on its own/ });
    expect(within(faults).getByRole("row", { name: /^commit applied, answered HTTP 500/ }).textContent).toBe(
      "commit applied, answered HTTP 500 applied-500the state of the commit is unknown1 of 3 runsI1 (logical content invariant)",
    );
    expect(within(faults).getByRole("row", { name: /^commit applied, answered HTTP 503/ }).textContent).toBe(
      "commit applied, answered HTTP 503 applied-503the commit failed0 of 3 runsnone",
    );
    expect(within(faults).getByRole("row", { name: /^commit applied, connection dropped/ }).textContent).toBe(
      "commit applied, connection dropped applied-droppedthe state of the commit is unknownthe fault did not firenone",
    );
    // The caption says that a commit read as failed can have been applied; seeds are not shown beside runs.
    expect(within(panel).getByText(/can in fact have been applied/)).toBeTruthy();
    expect(panel.textContent).not.toContain("Seeds explored");
  });
});

describe("step numbers", () => {
  it("counts steps by their place in the list, whether the document numbers them from 0 or from 1", async () => {
    const sample = fixture("playbacks/engine-b--race-the-merge.json", "playback");
    expect(sample.steps[0]?.index).toBe(1);
    const fromZero = {
      ...sample,
      steps: sample.steps.map((step) => ({ ...step, index: step.index - 1 })),
      violation: sample.violation && {
        ...sample.violation,
        step: sample.violation.step - 1,
        rows: sample.violation.rows.map((row) => ({
          ...row,
          deleted_at_step: typeof row.deleted_at_step === "number" ? row.deleted_at_step - 1 : undefined,
          seen_at_step: typeof row.seen_at_step === "number" ? row.seen_at_step - 1 : undefined,
        })),
      },
    };
    const read = async () => {
      await userEvent.click(await screen.findByRole("button", { name: /^engine-b on race-the-merge/ }));
      const panel = await screen.findByRole("region", { name: "race-the-merge on engine-b" });
      await within(panel).findByText(/violated at step/);
      const lanes = panel.querySelector(".lanes__scroll");
      return {
        title: within(panel).getByText(/violated at step/).textContent,
        slider: within(panel).getByRole("slider", { name: /^Step/ }).getAttribute("aria-valuetext"),
        ticks: [...panel.querySelectorAll(".lanes__tick")].map((tick) => tick.textContent),
        lanes: [...(lanes?.querySelectorAll("button") ?? [])].map((b) =>
          b.getAttribute("aria-label")?.replace(/,.*/, ""),
        ),
        log: [...panel.querySelectorAll(".playback__index")].map((index) => index.textContent),
        rows: within(within(panel).getByRole("table", { name: "Affected rows" }))
          .getAllByRole("row")
          .map((row) => row.textContent),
      };
    };
    await started({}, "matrix");
    const fromOne = await read();
    cleanup();
    await started(
      {
        "playbacks/engine-b--race-the-merge.json": changed("playbacks/engine-b--race-the-merge.json", {
          steps: fromZero.steps,
          violation: fromZero.violation,
        }),
      },
      "matrix",
    );
    const zeroBased = await read();
    expect(zeroBased).toEqual(fromOne);
    expect(fromOne.title).toBe("Invariant I5 (no resurrection) violated at step 8 of 10");
    expect(fromOne.slider).toBe("Step 8 of 10");
    expect(fromOne.ticks).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
    expect(fromOne.lanes[0]).toBe("Step 1");
    expect(fromOne.log.at(-1)).toBe("Step 10");
  });
});

describe("playback of real tool output", () => {
  const withStatus = (status: "not_exercised" | "observed") => {
    const matrix = fixture("matrix.json", "matrix");
    return changed("matrix.json", {
      cells: matrix.cells.map((cell) =>
        cell.engine === "tidewater" && cell.scenario === "race-the-merge" ? { ...cell, status } : cell,
      ),
    });
  };

  it("gives a run without a violation the mark of a pass only when its cell passed", async () => {
    await started({}, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    expect(
      (await screen.findByText("No invariant was violated in this run")).closest(".tw-badge"),
    ).not.toBeNull();
    cleanup();
    await started({ "matrix.json": withStatus("not_exercised") }, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    const plain = await screen.findByText(
      "No invariant was violated, and the behaviour this scenario tests did not occur.",
    );
    expect(plain.querySelector(".tw-badge")).toBeNull();
    expect(screen.queryByText("No invariant was violated in this run")).toBeNull();
    cleanup();
    await started({ "matrix.json": withStatus("observed") }, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    expect(
      (await screen.findByText("No invariant was violated in this recorded run.")).querySelector(".tw-badge"),
    ).toBeNull();
  });

  it("puts tool output behind a disclosure and keeps the sentence plain", async () => {
    const playback = fixture("playbacks/tidewater--race-the-merge.json", "playback");
    const trace =
      "exit 1; stdout: '' stderr: 'File a.py, line 1\\n  raise x\\npkg.errors.SlotTakenException: invented'";
    const steps = playback.steps.map((step, place) =>
      place === 0 ? { ...step, outcome: "failed", reason: trace } : step,
    );
    await started(
      {
        "playbacks/tidewater--race-the-merge.json": changed("playbacks/tidewater--race-the-merge.json", {
          steps,
        }),
      },
      "matrix",
    );
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on tidewater" });
    await within(panel).findByRole("slider", { name: /^Step/ });
    const firstStep = within(panel).getAllByRole("button", { name: /^Step 1 / })[0];
    if (!firstStep) throw new Error("no first step");
    await userEvent.click(firstStep);
    const narration = panel.querySelector(".playback__narration");
    expect(narration?.textContent).toMatch(/failed in \S+ \(slot taken\)/);
    expect(narration?.textContent).not.toContain("stderr");
    const raw = panel.querySelector(".playback__raw");
    expect(raw?.querySelector("summary")?.textContent).toBe("Raw output of this step");
    expect(raw?.querySelector("pre")?.textContent.split("\n")).toHaveLength(3);
    // A step whose reason is a sentence has no raw output.
    await userEvent.click(within(panel).getByRole("button", { name: "Next step" }));
    expect(panel.querySelector(".playback__raw")).toBeNull();
  });
});

describe("review round 6", () => {
  it("shows the playback of an observed cell with its lanes and its violating step", async () => {
    await started({}, "matrix");
    const legend = screen.getByRole("list", { name: /^Cell results/ });
    expect(legend.textContent).toContain("or says that the report is pending. Not a pass");
    await userEvent.click(await screen.findByRole("button", { name: /^engine-c on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on engine-c" });
    expect(await within(panel).findByText(/violated at step 7 of 8/)).toBeTruthy();
    expect(within(panel).getByRole("group", { name: /^Steps by lane/ })).toBeTruthy();
    expect(within(panel).queryByText("No playback was recorded for this cell")).toBeNull();
    // The marker legend says that the violation marker stands in place of the outcome marker.
    expect(
      within(panel).getByText("invariant violated (shown in place of the outcome of that step)"),
    ).toBeTruthy();
  });

  it("shows identical consecutive steps as one row with a count", async () => {
    const playback = fixture("playbacks/tidewater--race-the-merge.json", "playback");
    const first = playback.steps[0];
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
    await started(
      { "playbacks/tidewater--race-the-merge.json": JSON.stringify({ ...playback, steps }) },
      "matrix",
    );
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on tidewater" });
    const row = await within(panel).findByRole("button", { name: /^Steps 2-4 maintainer/ });
    expect(row.textContent).toBe(
      "Steps 2-4 maintainertidewater compaction paused at its first write (write phase) in ts_day=2026-12-01 (3 identical steps)",
    );
    expect(panel.querySelectorAll(".playback__log li")).toHaveLength(2);
    // The row selects the first step of the run and stays marked while any step of the run is selected.
    await userEvent.click(row);
    expect(row.getAttribute("aria-current")).toBe("step");
    await userEvent.click(within(panel).getByRole("button", { name: "Next step" }));
    expect(row.getAttribute("aria-current")).toBe("step");
    expect(within(panel).getByRole("slider").getAttribute("aria-valuetext")).toBe("Step 3 of 4");
  });

  it("states a target without a floor in the unit of its own row, with the measured value", async () => {
    const benchmarks = fixture("benchmarks.json", "benchmarks");
    const first = benchmarks.results[0];
    if (!first) throw new Error("the benchmarks fixture changed shape");
    const memory = {
      id: "memory.rewrite_over_baseline",
      label: "Rewrite peak memory over the baseline",
      suite: "memory",
      unit: "x target file size",
      stat: { median: 4.863, min: 4.5, max: 5.04 },
      floor: null,
      ratio_to_floor: null,
      target_ratio: 3,
      met: false,
    };
    const absolute = {
      ...memory,
      id: "memory.limit",
      label: "Peak memory",
      unit: "MiB",
      target_ratio: 400,
      met: true,
    };
    await started(
      { "benchmarks.json": changed("benchmarks.json", { results: [first, memory, absolute] }) },
      "cost",
    );
    const table = await screen.findByRole("table", { name: "Each benchmark against its floor" });
    expect(within(table).getByRole("row", { name: /^Rewrite peak memory/ }).textContent).toContain(
      "missed (at most 3 x target file size; measured 4.86 x)",
    );
    expect(within(table).getByRole("row", { name: /^Peak memory/ }).textContent).toContain(
      "met (at most 400 MiB; measured 4.86 MiB)",
    );
    expect(within(table).getByRole("row", { name: /^Compact 1 GB/ }).textContent).toContain(
      "met (at most 1.5 x the floor)",
    );
  });

  it("says why an expected invariant is counted under other violations", async () => {
    const mutants = fixture("mutants.json", "mutants");
    const rows = mutants.mutants.map((m) => (m.id === "B14" ? { ...m, other_fired: m.expected } : m));
    await started({ "mutants.json": changed("mutants.json", { mutants: rows }) }, "teeth");
    const table = await screen.findByRole("table", { name: /^Injected bugs, measured/ });
    const b14 = [...within(table).getAllByRole("row")].find(
      (r) => r.querySelector("th")?.textContent === "B14",
    );
    const expected = mutants.mutants.find((m) => m.id === "B14")?.expected.join(", ") ?? "";
    expect(b14?.querySelector('[data-label="Other violations"]')?.textContent).toBe(
      `1 of 20 searches${expected}, expected, but fired outside a maintenance step`,
    );
  });

  it("gives the counts of the phone key their unit", async () => {
    await started({}, "matrix");
    await screen.findByRole("table");
    const key = document.querySelector(".matrix__key");
    expect([...(key?.querySelectorAll("li") ?? [])].map((li) => li.textContent).join("; ")).toMatch(
      /^Finding\d+ cells?; .*explained under the cards$/,
    );
  });
});

describe("review round 7", () => {
  const notExercised = (missing: string[]) => {
    const matrix = fixture("matrix.json", "matrix");
    return changed("matrix.json", {
      cells: matrix.cells.map((cell) =>
        cell.engine === "tidewater" && cell.scenario === "race-the-merge"
          ? { ...cell, status: "not_exercised", missing }
          : cell,
      ),
    });
  };
  const opened = async (missing: string[]) => {
    await started({ "matrix.json": notExercised(missing) }, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on tidewater" });
    await within(panel).findByRole("slider");
    return panel;
  };
  const tagged = (panel: HTMLElement) =>
    [...panel.querySelectorAll(".playback__log li")]
      .filter((li) => li.textContent.includes("explains the status"))
      .map((li) => li.querySelector(".playback__index")?.textContent);

  it("opens a cell that was not exercised on the first step that explains it, and tags those steps", async () => {
    const panel = await opened(["compact:raced"]);
    // The compaction runs that ended: steps 8 and 9. Step 5 only planned.
    expect(within(panel).getByRole("slider").getAttribute("aria-valuetext")).toBe("Step 8 of 11");
    expect(tagged(panel)).toEqual(["Step 8", "Step 9"]);
    // A step the reader picks wins over the opening step.
    await userEvent.click(within(panel).getByRole("button", { name: /^Step 1 writer/ }));
    expect(within(panel).getByRole("slider").getAttribute("aria-valuetext")).toBe("Step 1 of 11");
    cleanup();
    // A fact that names no operation of the playback points at the last maintenance step.
    const other = await opened(["maintainers:overlapped>=2"]);
    expect(within(other).getByRole("slider").getAttribute("aria-valuetext")).toBe("Step 11 of 11");
    expect(tagged(other)).toEqual(["Step 11"]);
  });

  it("does not tag a pass, and marks a violation with its own pill only", async () => {
    await started({}, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    const pass = await screen.findByRole("region", { name: "race-the-merge on tidewater" });
    expect(await within(pass).findByRole("slider")).toBeTruthy();
    expect(within(pass).getByRole("slider").getAttribute("aria-valuetext")).toBe("Step 1 of 11");
    expect(tagged(pass)).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: /^engine-b on race-the-merge/ }));
    const finding = await screen.findByRole("region", { name: "race-the-merge on engine-b" });
    await within(finding).findByRole("slider");
    expect(tagged(finding)).toEqual([]);
    expect(finding.querySelector(".playback__result--finding .tw-badge")).not.toBeNull();
  });

  it("sums the clock steps in one row for narrow screens", async () => {
    const playback = fixture("playbacks/tidewater--race-the-merge.json", "playback");
    const tick = playback.steps.find((step) => step.op === "advance-clock");
    if (!tick) throw new Error("the playback fixture changed shape");
    const steps = [...playback.steps, { ...tick, index: 90 }, { ...tick, index: 91, amount_ms: 120000 }];
    await started(
      { "playbacks/tidewater--race-the-merge.json": JSON.stringify({ ...playback, steps }) },
      "matrix",
    );
    await userEvent.click(await screen.findByRole("button", { name: /^tidewater on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on tidewater" });
    await within(panel).findByRole("slider");
    expect(panel.querySelector(".playback__log-clock")?.textContent).toBe(
      "The harness advanced the clock 3 times, by 4 min in total. On a narrow screen those steps are left out of this list; the lanes show each of them.",
    );
    expect(panel.querySelectorAll(".playback__log-tick")).toHaveLength(3);
  });

  it("counts requests once maintenance has run, and none before", async () => {
    await started();
    const panel = screen.getByRole("complementary", { name: "Table totals at this frame" });
    const scenario = fixture("scenarios/fragment-and-heal.json", "scenario");
    const last = scenario.frames.at(-1)?.totals;
    fireEvent.change(screen.getByRole("slider", { name: /^Frame/ }), {
      target: { value: String(scenario.frames.length) },
    });
    expect(within(panel).getByText("Class A").nextElementSibling?.textContent).toBe(
      `${(last?.class_a ?? 0).toLocaleString("en-US")} requests`,
    );
    expect(within(panel).getByText("Class B").nextElementSibling?.textContent).toBe(
      `${(last?.class_b ?? 0).toLocaleString("en-US")} requests`,
    );
  });

  it("shows a range with equal ends as one value, and the measured payback exactly", async () => {
    const benchmarks = fixture("benchmarks.json", "benchmarks");
    const first = benchmarks.results[0];
    const ran = benchmarks.engines.find((e) => e.query_ms_before && e.query_ms_after);
    if (!first || !ran?.query_ms_before) throw new Error("the benchmarks fixture changed shape");
    const flat = { ...first, stat: { median: 58, min: 58, max: 58 }, unit: "requests" };
    const same = { ...ran, engine: "same", query_ms_after: ran.query_ms_before };
    const cost = fixture("cost.json", "cost");
    const operations = cost.operations.map((o) => (o.op === "compact" ? { ...o, payback_reads: 2.85 } : o));
    await started(
      {
        "benchmarks.json": changed("benchmarks.json", {
          results: [flat],
          engines: [...benchmarks.engines, same],
        }),
        "cost.json": changed("cost.json", { operations }),
      },
      "cost",
    );
    const table = await screen.findByRole("table", { name: "Each benchmark against its floor" });
    expect(within(table).getByText("58 requests")).toBeTruthy();
    const engines = screen.getByRole("table", { name: /^The same compaction on each engine\./ });
    expect(within(engines).getByRole("row", { name: /^same/ }).textContent).toContain(" ms, unchanged");
    expect(screen.getAllByText("2.85 full reads").length).toBeGreaterThanOrEqual(2);
  });
});

describe("review round 8", () => {
  it("says that a scenario has no maintenance, and closes a detail that has no playback", async () => {
    const harness = await started();
    act(() => {
      harness.controller.selectScenario("append-only");
    });
    await screen.findByRole("heading", { name: /^Appends only/ });
    const panel = screen.getByRole("complementary", { name: "Table totals at this frame" });
    expect(within(panel).getByText("Class A").nextElementSibling?.textContent).toBe("none");
    expect(within(panel).getByText(/^No maintenance runs in this scenario\. Class A: /)).toBeTruthy();
    cleanup();
    await started({}, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^engine-c on crash-mid-rewrite/ }));
    expect(screen.getByRole("button", { name: "Close detail" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^engine-b on race-the-merge/ }));
    expect(await screen.findByRole("button", { name: "Close playback" })).toBeTruthy();
  });
});

describe("review round 9", () => {
  const withControl = (work: { op: string; runs: number; with_work: number }[], violations = 0) =>
    changed("mutants.json", { control: { searches: 20, violations, work } });
  const control = async (reply: string) => {
    await started({ "mutants.json": reply }, "teeth");
    return screen.findByRole("region", { name: "Control searches" });
  };

  it("says that every operation had work only when every row shows it", async () => {
    const section = await control(
      withControl([
        { op: "compact", runs: 177, with_work: 121 },
        { op: "dangling", runs: 24, with_work: 5 },
        { op: "expire", runs: 83, with_work: 36 },
        { op: "orphans", runs: 81, with_work: 30 },
      ]),
    );
    expect(section.querySelector("p")?.textContent).toBe(
      "The same searches with no bug injected: 20 searches, 0 violations. Every maintenance operation had work to do in some of its runs, so the clean result is not an idle one.",
    );
    expect(section.querySelector(".tw-badge")).toBeNull();
  });

  it("names an operation without work and one that did not run, and marks their rows", async () => {
    // The sample: orphan cleanup had no work, and dangling-delete removal is not listed at all.
    const section = await control(fixtureText("mutants.json"));
    expect(section.querySelector("p")?.textContent).toBe(
      "The same searches with no bug injected: 20 searches, 0 violations. Compaction and snapshot expiry had work to do in some of their runs. Orphan cleanup had no work in any of its 81 runs, so the result of these searches says nothing about it. Dangling-delete removal did not finish a run in these searches, so their result says nothing about it.",
    );
    expect(section.textContent).not.toContain("is not an idle one");
    const table = within(section).getByRole("table", { name: "Maintenance in the control searches" });
    const idle = within(table).getByRole("row", { name: /^Orphan cleanup/ });
    expect(idle.textContent).toBe("Orphan cleanup81 runs0 of 81 runs, no work");
    expect(idle.querySelector(".tw-badge--warning svg")).not.toBeNull();
    const absent = within(table).getByRole("row", { name: /^Dangling-delete removal/ });
    expect(absent.textContent).toBe("Dangling-delete removalnonenot run");
    expect(absent.querySelector(".tw-badge--warning")).not.toBeNull();
    // Neither mark is the triangle of a finding, and the two differ: a ring for no work, a ring
    // with a dash for not run.
    const icon = (holder: Element | null) => holder?.querySelector("path")?.getAttribute("d");
    const finding = icon(document.querySelector(".teeth .tw-badge--critical"));
    expect(finding).toBeTruthy();
    expect(icon(idle)).toBeTruthy();
    expect(icon(absent)).toBeTruthy();
    expect(new Set([finding, icon(idle), icon(absent)]).size).toBe(3);
    expect(
      within(table)
        .getByRole("row", { name: /^Compaction/ })
        .querySelector(".tw-badge"),
    ).toBeNull();
  });

  it("does not call control searches with a violation clean", async () => {
    const section = await control(
      withControl(
        [
          { op: "compact", runs: 3, with_work: 3 },
          { op: "dangling", runs: 0, with_work: 0 },
          { op: "expire", runs: 1, with_work: 1 },
          { op: "orphans", runs: 2, with_work: 1 },
          { op: "rewrite-manifests", runs: 4, with_work: 0 },
        ],
        2,
      ),
    );
    const text = section.querySelector("p")?.textContent ?? "";
    expect(text).toContain("20 searches, 2 violations. A violation with no bug injected is a defect");
    expect(text).not.toContain("clean result");
    expect(text).toContain(
      "Compaction, snapshot expiry and orphan cleanup had work to do in some of their runs.",
    );
    expect(text).toContain("Dangling-delete removal did not finish a run in these searches");
    expect(text).toContain("rewrite-manifests had no work in any of its 4 runs");
  });

  it("counts the headline from the rows and says when rows ran other numbers of searches", async () => {
    const mutants = fixture("mutants.json", "mutants");
    const rows = mutants.mutants.map((m) => (m.id === "B01" ? { ...m, searches: 5, detected: 5 } : m));
    await started({ "mutants.json": changed("mutants.json", { mutants: rows }) }, "teeth");
    await screen.findByRole("table", { name: /^Injected bugs, measured/ });
    const detected = rows.filter((m) => m.status === "ran" && m.detected > 0).length;
    expect(document.querySelector(".teeth__summary")?.textContent).toBe(
      `${String(detected)} of 17 injected bugs that ran were detected in at least one search. Each was set to run 20 independent searches, and the rows give the number each ran, with a budget of 4,000 steps.`,
    );
  });

  it("says why an observed cell is not a finding, and names the expected ids in a mixed list", async () => {
    await started({}, "matrix");
    await userEvent.click(await screen.findByRole("button", { name: /^engine-c on race-the-merge/ }));
    const panel = await screen.findByRole("region", { name: "race-the-merge on engine-c" });
    expect((await within(panel).findByText("Observed, not a finding:")).parentElement?.textContent).toBe(
      "Observed, not a finding: an invariant was violated in this recorded run, and the violation did not repeat. A finding is a violation that repeats. The report gives the reason as: Sample: I2 was violated in 1 of 3 runs and did not repeat.",
    );
    await userEvent.click(screen.getByRole("button", { name: /^engine-b on race-the-merge/ }));
    const finding = await screen.findByRole("region", { name: "race-the-merge on engine-b" });
    await within(finding).findByRole("slider");
    expect(within(finding).queryByText("Observed, not a finding:")).toBeNull();
    cleanup();
    const mutants = fixture("mutants.json", "mutants");
    const rows = mutants.mutants.map((m) =>
      m.id === "B14" ? { ...m, expected: ["I7" as const], other_fired: ["I7" as const, "I1" as const] } : m,
    );
    await started({ "mutants.json": changed("mutants.json", { mutants: rows }) }, "teeth");
    const table = await screen.findByRole("table", { name: /^Injected bugs, measured/ });
    const b14 = [...within(table).getAllByRole("row")].find(
      (r) => r.querySelector("th")?.textContent === "B14",
    );
    expect(b14?.querySelector('[data-label="Other violations"]')?.textContent).toBe(
      "1 of 20 searchesI1, I7: I7 is expected, but fired outside a maintenance step",
    );
  });

  it("tells a rejected file apart from the report that is still shown", async () => {
    const harness = await started();
    await drop(harness, "broken.json", "{ nope");
    expect(
      screen.getByText(/The summary above and the other tabs still show the published evidence\.$/),
    ).toBeTruthy();
    await drop(harness, "report.json", JSON.stringify(bundle()));
    await drop(harness, "broken.json", "{ nope");
    expect(
      screen.getByText(
        /^Nothing was loaded from this file\. The report you opened before it is still shown\.$/,
      ),
    ).toBeTruthy();
  });
});
