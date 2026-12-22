import { invariantLabel } from "../format/invariants";
import { document, explorer } from "../shell/links";
import { Story } from "../story/Story";
import type { LandingController } from "./controller";
import type { LandingMatrix } from "./evidence";
import { enginesWithCase } from "./facts";
import { Section } from "../shell/Section";
import { useStore } from "./store";

/** The scenario that sets up the case of the story in the test runs. */
const SCENARIO = "race-the-merge";

export function StorySection({
  matrix,
  controller,
}: {
  matrix: LandingMatrix | null;
  controller: LandingController;
}) {
  const state = useStore((s) => s.story);
  const scenario = matrix?.scenarios.find((s) => s.name === SCENARIO);
  const engines = matrix && enginesWithCase(matrix, SCENARIO);
  return (
    <Section
      id="story"
      depth={2}
      title="How a deleted row comes back"
      lead="Merging files takes time, and writers do not wait for it. Follow one row through the moment that separates a safe engine from an unsafe one."
    >
      <Story
        state={state}
        onChange={(next) => {
          controller.showStory(next);
        }}
      />
      <p className="source">
        This is an example with an invented row, not the result of a run.{" "}
        {scenario ? (
          <>
            The scenario <a href={explorer("matrix")}>{scenario.title}</a> created this case for {engines},
            and the check <a href={document("docs/HARNESS.md")}>{invariantLabel("I5")}</a> looks for the row.
          </>
        ) : null}
      </p>
    </Section>
  );
}
