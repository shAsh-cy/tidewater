// Behaviour of the explorer that outlived the views it was first tested in.
import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { fixture, fixtureText, makeHarness, renderApp, reportFile } from "./testing/harness";
import type { ViewId } from "./state/store";

async function open(view: ViewId, overrides: Readonly<Record<string, string>> = {}) {
  const harness = makeHarness(overrides, { view, reducedMotion: true });
  renderApp(harness);
  await act(() => harness.controller.start());
  return harness;
}

it("lists the runs of a report that has no matrix, and opens the one that is chosen", async () => {
  const { controller } = await open("matrix");
  const playback = fixtureText("playbacks/engine-b--race-the-merge.json");
  await act(() => controller.openFile(reportFile("play.json", playback)));
  await userEvent.click(await screen.findByRole("button", { name: "Close" }));
  expect(screen.queryByRole("region", { name: "race-the-merge on engine-b" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "race-the-merge on engine-b (model tier)" }));
  expect(screen.getByRole("region", { name: "race-the-merge on engine-b" })).toBeTruthy();
});

it("shows the texts of a report as text, never as markup", async () => {
  const { controller } = await open("timelapse");
  const title = '<img src=x onerror="alert(1)">';
  const hostile = {
    ...fixture("scenarios/append-only.json", "scenario"),
    title,
    description: "<script>alert(1)</script>",
  };
  await act(() => controller.openFile(reportFile("x.json", JSON.stringify(hostile))));
  expect(await screen.findByRole("heading", { level: 1, name: title })).toBeTruthy();
  expect(screen.getByText("<script>alert(1)</script>").tagName).toBe("P");
  expect(document.querySelector("img, script")).toBeNull();
});

it("says why an observed run is not a finding, and does not say it of a finding", async () => {
  await open("matrix");
  await userEvent.click(await screen.findByRole("button", { name: /^engine-c on race-the-merge/ }));
  const run = () => within(document.querySelector<HTMLElement>(".run") ?? document.body);
  expect(run().getByText("Why it is not a finding").nextElementSibling?.textContent).toContain(
    "the violation did not repeat",
  );
  await userEvent.click(screen.getByRole("button", { name: /^engine-b on race-the-merge/ }));
  expect(run().queryByText("Why it is not a finding")).toBeNull();
});

it("sets large errors of the prediction apart, and only those", async () => {
  await open("cost");
  const table = await screen.findByRole("table", { name: /All operations/ });
  const errors = [...table.querySelectorAll("td")].flatMap(
    (cell) => /error [+-]?[\d.]+%/.exec(cell.textContent)?.[0] ?? [],
  );
  const large = errors.filter((error) => Math.abs(parseFloat(error.slice("error ".length))) >= 10);
  const bold = [...table.querySelectorAll("strong")].map((strong) => strong.textContent);
  expect(large.length).toBeGreaterThan(0);
  expect(bold).toEqual(large);
});

it("counts the simulated time from the first moment, whatever the clock showed then", async () => {
  const scenario = fixture("scenarios/append-only.json", "scenario");
  const frames = scenario.frames.map((frame, i) => ({
    ...frame,
    step: { ...frame.step, sim_time_ms: 1_800_000_000_000 + i * 3_600_000 },
  }));
  await open("timelapse", { "scenarios/fragment-and-heal.json": JSON.stringify({ ...scenario, frames }) });
  fireEvent.change(await screen.findByRole("slider", { name: "Moment" }), { target: { value: "2" } });
  expect(screen.getByText(/of simulated time after the first moment/).textContent).toContain(
    "From the record, 2 h of simulated time",
  );
});

it("says what a report of one kind lacks in the other views", async () => {
  const { controller } = await open("bugs");
  await act(() => controller.openFile(reportFile("soak.json", fixtureText("soak.json"))));
  await userEvent.click(screen.getByRole("link", { name: "Matrix" }));
  expect(await screen.findByText("Your report has no conformance matrix")).toBeTruthy();
  await userEvent.click(screen.getByRole("link", { name: "Cost" }));
  expect(await screen.findByText("Your report has no cost report")).toBeTruthy();
});

it("tells about the file under the pointer, and stops when the pointer leaves it", async () => {
  const { store } = await open("timelapse");
  const file = [1, 2048, 30, 4, 1] as const;
  act(() => {
    store.update((s) => ({
      ...s,
      lapse: { ...s.lapse, pointed: { file: [...file], partition: "p", x: 5, y: 6 } },
    }));
  });
  expect(
    await screen.findByText(/^2 KiB, 30 rows\. .*1 delete file applies to it, 4 rows hidden\.$/),
  ).toBeTruthy();
  act(() => {
    store.update((s) => ({ ...s, lapse: { ...s.lapse, pointed: null } }));
  });
  expect(screen.queryByText(/4 rows hidden/)).toBeNull();
});
