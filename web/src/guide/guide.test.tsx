import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { readGuide, resolveLink } from "../../scripts/guide";
import { bindStore, createStore } from "../state/external";
import { Guide } from "./Guide";

const { useStore } = bindStore(createStore({ theme: "light" as const }));

function show(file: string) {
  return render(<Guide blocks={readGuide(file)} useStore={useStore} onToggleTheme={vi.fn()} />);
}

describe("the guide", () => {
  it("shows a document chapter by chapter, with its contents", () => {
    const { container } = show("src/fixtures/guide.md");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("A sample guide");
    const contents = within(screen.getByRole("navigation", { name: "Contents" }));
    expect(contents.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "#lists-and-tables",
      "#commands",
    ]);
    for (const id of ["lists-and-tables", "commands"]) expect(container.querySelector(`#${id}`)).toBeTruthy();
    expect(container.querySelector("strong")?.textContent).toBe("bold");
    expect(container.querySelector("em")?.textContent).toBe("leaning");
    expect(container.querySelectorAll(".guide ol")).toHaveLength(1);
    expect(container.querySelectorAll(".guide ol > li > ul > li")).toHaveLength(2);
    expect(screen.getByText(/First, with/).textContent).toBe("First, with a_name in it and a second line.");
    expect(screen.getByRole("cell", { name: "a | b" })).toBeTruthy();
    expect(container.querySelector("blockquote")?.textContent).toBe("A remark over two lines.");
  });

  it("keeps comments out, also those beside a line of text or a table", () => {
    const { container } = show("src/fixtures/guide.md");
    expect(container.textContent).not.toMatch(/generated|remark for the|writers|--/);
    expect(screen.getByText("A line right above the table.").tagName).toBe("P");
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
  });

  it("shows a picture with its words, and with its size before it is loaded", () => {
    show("src/fixtures/guide.md");
    const picture = screen.getByRole("img", { name: "Two boxes with an arrow between them." });
    expect(picture.getAttribute("src")).toBe("../guide/sample.svg");
    expect([picture.getAttribute("width"), picture.getAttribute("height")]).toEqual(["720", "195"]);
  });

  it("sets what a command prints apart from the command", () => {
    const { container } = show("src/fixtures/guide.md");
    const boxes = [...container.querySelectorAll("pre")];
    expect(boxes.map((box) => box.classList.contains("guide__output"))).toEqual([false, true]);
  });

  it("shows markup in the document as text", () => {
    const { container } = show("src/fixtures/guide.md");
    expect(container.querySelector("pre")?.textContent).toBe("make demo # <b>not markup</b>");
    expect(container.querySelector("b")).toBeNull();
  });

  it("leads links between documents to the repository and keeps the others", () => {
    expect(resolveLink("DESIGN.md#goals")).toMatch(/^https:.*\/docs\/DESIGN\.md#goals$/);
    expect(resolveLink("../README.md")).toMatch(/\/blob\/main\/README\.md$/);
    expect(resolveLink("#commands")).toBe("#commands");
    expect(resolveLink("https://example.org/")).toBe("https://example.org/");
  });

  it("says so while the document is not there", () => {
    show("src/fixtures/nothing.md");
    expect(screen.getByText(/The guide is still being written/)).toBeTruthy();
    expect(screen.queryByRole("navigation", { name: "Contents" })).toBeNull();
  });
});
