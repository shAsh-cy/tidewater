import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Story } from "./Story";
import { chooseEngine, nextStep, storyStep, storySteps, type StoryState } from "./steps";

afterEach(cleanup);

describe("the steps of the story", () => {
  it.each([true, false])("says in words at every step whether the row is there (checks: %s)", (checks) => {
    for (const step of storySteps(checks)) expect(step.verdict).toMatch(/^Row 1842 (is|stays) /);
  });

  it("brings the row back only for the engine that does not check", () => {
    const [unsafe, safe] = [storySteps(false), storySteps(true)];
    expect(unsafe.filter((step) => step.wrong)).toEqual([unsafe.at(-1)]);
    expect(safe.some((step) => step.wrong)).toBe(false);
    // The picture agrees with the words: a live merged file holds the row in one story only.
    expect(unsafe.at(-1)).toMatchObject({ merged: "live", carries: true });
    expect(safe.at(-1)).toMatchObject({ merged: "live", carries: false });
  });

  it("goes the same way for both engines until the commit", () => {
    const at = chooseEngine(true).step;
    expect(storySteps(true).slice(0, at)).toEqual(storySteps(false).slice(0, at));
    expect(storySteps(true)[at]).not.toEqual(storySteps(false)[at]);
  });

  it("starts again after the last step", () => {
    const last = { checks: false, step: storySteps(false).length - 1 };
    expect(nextStep(last)).toEqual({ checks: false, step: 0 });
    expect(nextStep({ checks: false, step: 0 }).step).toBe(1);
    expect(storyStep({ checks: false, step: 99 })).toBe(storySteps(false)[0]);
  });
});

describe("Story", () => {
  function show(state: StoryState) {
    const onChange = vi.fn<(next: StoryState) => void>();
    const { container } = render(<Story state={state} onChange={onChange} />);
    return { onChange, container };
  }

  it("marks the step on the screen and announces its verdict", () => {
    const { container } = show({ checks: false, step: 3 });
    const step = storyStep({ checks: false, step: 3 });
    expect(screen.getByRole("button", { current: "step" }).textContent).toBe(step.say);
    expect(screen.getByRole("status").textContent).toBe(step.verdict);
    expect(container.querySelector(".stage")?.getAttribute("data-removal")).toBe("lost");
    expect(container.querySelector(".stage")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("moves by the list, by the button and by the choice of the engine", () => {
    const { onChange } = show({ checks: false, step: 1 });
    screen.getByRole("button", { name: /Compaction starts/ }).click();
    screen.getByRole("button", { name: "Next step" }).click();
    screen.getByRole("button", { name: "Checks before it commits" }).click();
    expect(onChange.mock.calls.map(([state]) => state)).toEqual([
      { checks: false, step: 0 },
      { checks: false, step: 2 },
      { checks: true, step: 3 },
    ]);
  });

  it("offers to start again on the last step", () => {
    show({ checks: true, step: 4 });
    expect(screen.getByRole("button", { name: "Start again" })).toBeTruthy();
  });
});
