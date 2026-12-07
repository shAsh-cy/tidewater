import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import {
  Badge,
  Button,
  DataTable,
  Slider,
  StatePanel,
  Tabs,
  Toggle,
  Tooltip,
  panelId,
  tabId,
} from "./components";

it("renders a button with an icon and passes clicks through", async () => {
  const onClick = vi.fn();
  render(
    <Button icon="play" variant="primary" onClick={onClick}>
      Play
    </Button>,
  );
  const button = screen.getByRole("button", { name: "Play" });
  expect(button.className).toContain("tw-button--primary");
  await userEvent.click(button);
  expect(onClick).toHaveBeenCalledTimes(1);
});

it("renders an icon-only button named by its label", () => {
  render(<Button icon="next" aria-label="Next frame" disabled />);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Next frame" }).disabled).toBe(true);
});

it("toggles a switch", async () => {
  const onChange = vi.fn();
  const { rerender } = render(<Toggle label="Dark theme" checked={false} onChange={onChange} icon="sun" />);
  const toggle = screen.getByRole("switch", { name: "Dark theme" });
  expect(toggle.getAttribute("aria-checked")).toBe("false");
  await userEvent.click(toggle);
  expect(onChange).toHaveBeenCalledWith(true);
  rerender(<Toggle label="Dark theme" checked onChange={onChange} />);
  expect(toggle.getAttribute("aria-checked")).toBe("true");
});

it("labels a slider and reports changes with the value text", () => {
  const onChange = vi.fn();
  render(
    <Slider label="Target file size" min={0} max={7} value={4} valueText="128 MiB" onChange={onChange} />,
  );
  const slider = screen.getByRole("slider", { name: "Target file size" });
  expect(slider.getAttribute("aria-valuetext")).toBe("128 MiB");
  expect(screen.getByText("128 MiB")).toBeTruthy();
  fireEvent.change(slider, { target: { value: "6" } });
  expect(onChange).toHaveBeenCalledWith(6);
});

it("hides a slider label visually but keeps it for assistive technology", () => {
  render(
    <Slider label="Frame" hideLabel min={1} max={3} value={1} valueText="Frame 1 of 3" onChange={vi.fn()} />,
  );
  expect(screen.getByText("Frame").className).toContain("tw-visually-hidden");
  expect(screen.getByRole("slider", { name: "Frame" })).toBeTruthy();
});

it("moves between tabs with arrow keys, Home and End", async () => {
  const onSelect = vi.fn();
  const tabs = [
    { id: "a", label: "Alpha" },
    { id: "b", label: "Beta" },
    { id: "c", label: "Gamma" },
  ] as const;
  render(<Tabs label="Letters" idPrefix="t" tabs={tabs} selected="a" onSelect={onSelect} />);
  const list = screen.getByRole("tablist", { name: "Letters" });
  const alpha = within(list).getByRole("tab", { name: "Alpha" });
  expect(alpha.getAttribute("aria-selected")).toBe("true");
  expect(alpha.getAttribute("aria-controls")).toBe(panelId("t", "a"));
  expect(alpha.id).toBe(tabId("t", "a"));
  expect(within(list).getByRole("tab", { name: "Beta" }).getAttribute("tabindex")).toBe("-1");
  alpha.focus();
  await userEvent.keyboard("{ArrowRight}");
  expect(onSelect).toHaveBeenLastCalledWith("b");
  expect(document.activeElement).toBe(within(list).getByRole("tab", { name: "Beta" }));
  await userEvent.keyboard("{ArrowLeft}");
  expect(onSelect).toHaveBeenLastCalledWith("c");
  await userEvent.keyboard("{Home}");
  expect(onSelect).toHaveBeenLastCalledWith("a");
  await userEvent.keyboard("{End}");
  expect(onSelect).toHaveBeenLastCalledWith("c");
  onSelect.mockClear();
  await userEvent.keyboard("x");
  expect(onSelect).not.toHaveBeenCalled();
  await userEvent.click(within(list).getByRole("tab", { name: "Beta" }));
  expect(onSelect).toHaveBeenCalledWith("b");
});

it("renders badges with a tone class", () => {
  render(
    <>
      <Badge tone="critical">Finding I5</Badge>
      <Badge tone="neutral" icon="info">
        model tier
      </Badge>
    </>,
  );
  expect(screen.getByText("Finding I5").parentElement?.className).toContain("tw-badge--critical");
  expect(screen.getByText("model tier").parentElement?.className).toContain("tw-badge--neutral");
});

it("ties a tooltip to its anchor", () => {
  render(<Tooltip text="Read from a generated file">Evidence</Tooltip>);
  const tip = screen.getByRole("tooltip");
  expect(tip.textContent).toContain("Read from a generated file");
  expect(screen.getByText("Evidence").getAttribute("aria-describedby")).toBe(tip.id);
  expect(screen.getByText("Evidence").getAttribute("tabindex")).toBe("0");
});

interface FileRow {
  readonly name: string;
  readonly size: number;
  readonly rows: number;
}

const FILE_ROWS: readonly FileRow[] = [
  { name: "a.parquet", size: 10, rows: 3 },
  { name: "b.parquet", size: 20, rows: 4 },
];

it("renders a table whose cells repeat their column label for the stacked layout", () => {
  render(
    <DataTable
      caption="Files"
      columns={[
        { key: "name", header: "Name", rowHeader: true, cell: (r: FileRow) => r.name },
        { key: "size", header: "Size on disk", cardLabel: "Size", numeric: true, cell: (r) => `${r.size} B` },
      ]}
      rows={FILE_ROWS}
      rowKey={(r) => r.name}
    />,
  );
  const table = screen.getByRole("table", { name: "Files" });
  expect(within(table).getAllByRole("row")).toHaveLength(3);
  // The row header is the card title on narrow screens, so it repeats no label.
  expect(within(table).getByRole("rowheader", { name: "a.parquet" }).hasAttribute("data-label")).toBe(false);
  expect(within(table).getByRole("columnheader", { name: "Size on disk" })).toBeTruthy();
  const cell = within(table).getByRole("cell", { name: "20 B" });
  expect(cell.getAttribute("data-label")).toBe("Size");
  expect(cell.className).toContain("tw-table__num");
  expect(within(table).queryByRole("checkbox")).toBeNull();
  // The caption names the table from outside the box that scrolls sideways, so it wraps to the card.
  const caption = screen.getByText("Files");
  expect(caption.tagName).toBe("P");
  expect(caption.closest(".tw-table__scroll")).toBeNull();
  expect(table.closest(".tw-table__scroll")).not.toBeNull();
  expect(caption.closest(".tw-table-wrap")).toBe(table.closest(".tw-table-wrap"));
});

it("folds detail columns behind one checkbox per row", async () => {
  render(
    <DataTable
      caption="Files"
      columns={[
        { key: "name", header: "Name", rowHeader: true, cell: (r: FileRow) => r.name },
        { key: "size", header: "Size", cell: (r) => `${r.size} B` },
        { key: "rows", header: "Rows", detail: true, cell: (r) => `${r.rows} rows` },
      ]}
      rows={FILE_ROWS}
      rowKey={(r) => r.name}
    />,
  );
  const boxes = screen.getAllByRole<HTMLInputElement>("checkbox", { name: "Show all values" });
  expect(boxes).toHaveLength(2);
  expect(screen.getByRole("cell", { name: "3 rows" }).className).toContain("tw-table__detail");
  expect(screen.getByRole("cell", { name: "10 B" }).className).not.toContain("tw-table__detail");
  const first = boxes[0];
  if (!first) throw new Error("no checkbox");
  await userEvent.click(first);
  expect(boxes.map((b) => b.checked)).toEqual([true, false]);
  expect(first.closest("tr")?.contains(screen.getByRole("cell", { name: "3 rows" }))).toBe(true);
});

it("announces state panels by kind", () => {
  render(
    <>
      <StatePanel kind="loading" title="Loading the scenario" />
      <StatePanel kind="error" title="Could not be shown">
        <p>bad file</p>
      </StatePanel>
    </>,
  );
  expect(screen.getByRole("status").getAttribute("aria-busy")).toBe("true");
  expect(screen.getByRole("alert").textContent).toContain("bad file");
});
