// The stepped comparison of an engine that checks before it commits with one that does not.
import { Icon } from "../design/icons";
import { StoryStage } from "./StoryStage";
import { chooseEngine, nextStep, storyStep, storySteps, type StoryState } from "./steps";

interface StoryProps {
  readonly state: StoryState;
  readonly onChange: (state: StoryState) => void;
}

const ENGINES = [
  { checks: false, label: "Does not check" },
  { checks: true, label: "Checks before it commits" },
] as const;

function EngineChoice({ state, onChange }: StoryProps) {
  return (
    <div className="story__engines" role="group" aria-label="Which engine">
      {ENGINES.map(({ checks, label }) => (
        <button
          key={label}
          type="button"
          aria-pressed={state.checks === checks}
          onClick={() => {
            onChange(chooseEngine(checks));
          }}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function Steps({ state, onChange }: StoryProps) {
  const current = storyStep(state);
  return (
    <ol className="story__steps">
      {storySteps(state.checks).map((step, i) => (
        <li key={step.say}>
          <button
            type="button"
            aria-current={step === current ? "step" : undefined}
            onClick={() => {
              onChange({ ...state, step: i });
            }}
          >
            {step.say}
          </button>
        </li>
      ))}
    </ol>
  );
}

export function Story({ state, onChange }: StoryProps) {
  const step = storyStep(state);
  const last = state.step >= storySteps(state.checks).length - 1;
  return (
    <div className="story">
      <div>
        <EngineChoice state={state} onChange={onChange} />
        <Steps state={state} onChange={onChange} />
      </div>
      <div className="story__tank">
        <StoryStage scene={step} />
        <p className={step.wrong ? "story__verdict story__verdict--wrong" : "story__verdict"} role="status">
          {step.wrong ? <Icon name="alert" /> : null}
          {step.verdict}
        </p>
        <button
          type="button"
          className="site-button"
          onClick={() => {
            onChange(nextStep(state));
          }}
        >
          {last ? "Start again" : "Next step"}
        </button>
      </div>
    </div>
  );
}
