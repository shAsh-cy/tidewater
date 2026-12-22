// The stepped comparison of an engine that checks before it commits with one that does not.
import { Switch } from "../design/Switch";
import { Stepped } from "./Stepped";
import { StoryStage } from "./StoryStage";
import { chooseEngine, nextStep, storyStep, storySteps, type StoryState } from "./steps";

interface StoryProps {
  readonly state: StoryState;
  readonly onChange: (state: StoryState) => void;
}

const ENGINES = [
  { id: "unchecked", label: "Does not check" },
  { id: "checked", label: "Checks before it commits" },
] as const;

export function Story({ state, onChange }: StoryProps) {
  const step = storyStep(state);
  const steps = storySteps(state.checks);
  const last = state.step >= steps.length - 1;
  return (
    <Stepped
      choice={
        <Switch
          label="Which engine"
          options={ENGINES}
          selected={state.checks ? "checked" : "unchecked"}
          onSelect={(id) => {
            onChange(chooseEngine(id === "checked"));
          }}
        />
      }
      steps={steps.map(({ say }) => ({ key: say, say }))}
      current={steps.indexOf(step)}
      onStep={(place) => {
        onChange({ ...state, step: place });
      }}
      verdict={step.verdict}
      wrong={step.wrong ?? false}
      picture={<StoryStage scene={step} />}
    >
      <button
        type="button"
        className="site-button"
        onClick={() => {
          onChange(nextStep(state));
        }}
      >
        {last ? "Start again" : "Next step"}
      </button>
    </Stepped>
  );
}
