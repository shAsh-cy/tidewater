// The story of row 1842, step by step: how a delete that arrives during a compaction is lost, and
// how a check before the commit prevents it. It is an example of the mechanism, not a run.

/** Where a file is in a step. */
export interface Scene {
  /** Files A, B and C: part of the table, or dropped from it. */
  readonly sources: "live" | "dropped";
  /** The delete file that points into B. "lost" when the file it points into has gone. */
  readonly removal: "none" | "live" | "lost";
  /** File D: not there yet, written but not part of the table, part of it, or thrown away. */
  readonly merged: "none" | "written" | "live" | "discarded";
  /** Whether D holds row 1842. */
  readonly carries: boolean;
}

export interface StoryStep extends Scene {
  readonly say: string;
  /** Says in words whether the row is there. */
  readonly verdict: string;
  /** The table is wrong. */
  readonly wrong?: boolean;
}

export interface StoryState {
  /** Which of the two engines is shown: the one that checks before it commits, or the other. */
  readonly checks: boolean;
  readonly step: number;
}

/** A story has a first step. */
type Steps = readonly [StoryStep, ...StoryStep[]];

const SHARED: Steps = [
  {
    say: "Compaction starts. It reads the small files A, B and C as they are now.",
    verdict: "Row 1842 is in the table.",
    sources: "live",
    removal: "none",
    merged: "none",
    carries: true,
  },
  {
    say: "Meanwhile a writer deletes row 1842. File B stays as it is. A small delete file says: skip this row in B.",
    verdict: "Row 1842 is deleted.",
    sources: "live",
    removal: "live",
    merged: "none",
    carries: true,
  },
  {
    say: "Compaction finishes writing D, the merged file. It read B before the delete, so D still holds row 1842.",
    verdict: "Row 1842 is still deleted. D is not part of the table yet.",
    sources: "live",
    removal: "live",
    merged: "written",
    carries: true,
  },
];

const UNCHECKED: readonly StoryStep[] = [
  {
    say: "It commits: D replaces A, B and C. The delete file still points into B, and B is gone.",
    verdict: "Row 1842 is back, and nobody gets an error.",
    wrong: true,
    sources: "dropped",
    removal: "lost",
    merged: "live",
    carries: true,
  },
];

const CHECKED: readonly StoryStep[] = [
  {
    say: "Before it commits, it looks at what changed since it started. It finds the delete in B and throws D away.",
    verdict: "Row 1842 stays deleted.",
    sources: "live",
    removal: "live",
    merged: "discarded",
    carries: true,
  },
  {
    say: "It starts again and reads the delete file too. The new D is written without row 1842 and replaces all four files.",
    verdict: "Row 1842 stays deleted, and the table has one file.",
    sources: "dropped",
    removal: "none",
    merged: "live",
    carries: false,
  },
];

const STORIES: Readonly<Record<"checked" | "unchecked", Steps>> = {
  checked: [...SHARED, ...CHECKED],
  unchecked: [...SHARED, ...UNCHECKED],
};

export function storySteps(checks: boolean): Steps {
  return checks ? STORIES.checked : STORIES.unchecked;
}

/** The step on the screen. */
export function storyStep({ checks, step }: StoryState): StoryStep {
  const steps = storySteps(checks);
  return steps[step] ?? steps[0];
}

/** The step after this one, and the first after the last. */
export function nextStep({ checks, step }: StoryState): StoryState {
  return { checks, step: (step + 1) % storySteps(checks).length };
}

/** Changes the engine and shows the step at which the two part ways. */
export function chooseEngine(checks: boolean): StoryState {
  return { checks, step: SHARED.length };
}
