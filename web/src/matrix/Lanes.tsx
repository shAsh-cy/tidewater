// Three lanes (writer, maintainer, storage) on a shared step axis. Every step is one column, a
// button holding one cell per lane and its step number, so the axis can never drift from the marks.
// Columns share the full width; when there are more steps than fit, the lanes scroll sideways.
import { isArmedFault, narrate, stepSucceeded } from "../format/narrate";
import type { Step } from "../generated/report";

const LANES: readonly Step["lane"][] = ["writer", "maintainer", "storage"];
const FAILED = new Set(["failed", "crashed", "safety-abort"]);
/** More steps than this may not fit a phone screen, so the scroll hint is shown. */
const STEPS_THAT_FIT = 11;

export type MarkerKind = "violation" | "done" | "failed" | "declined" | "fault";

export function markerKind(step: Step): MarkerKind {
  if (step.violation) return "violation";
  if (isArmedFault(step)) return "fault";
  if (stepSucceeded(step)) return "done";
  return FAILED.has(step.outcome) ? "failed" : "declined";
}

function Marker({ kind }: { kind: MarkerKind }) {
  return (
    <svg className="lanes__marker" viewBox="0 0 20 20" width="20" height="20" aria-hidden="true">
      {kind === "failed" ? (
        <rect className="lanes__mark lanes__mark--failed" x="4" y="4" width="12" height="12" />
      ) : kind === "fault" ? (
        <path className="lanes__mark lanes__mark--fault" d="M10 2 L18 10 L10 18 L2 10 Z" />
      ) : (
        <circle
          className={`lanes__mark lanes__mark--${kind}`}
          cx="10"
          cy="10"
          r={kind === "violation" ? 9 : 6}
        />
      )}
      {kind === "violation" ? (
        <text className="lanes__bang" x="10" y="14.5" textAnchor="middle">
          !
        </text>
      ) : null}
    </svg>
  );
}

const LEGEND: readonly (readonly [MarkerKind, string])[] = [
  ["done", "committed or ok"],
  ["declined", "classified refusal (conflict, validation, nothing to do)"],
  ["failed", "failed, crashed or aborted (drawn as a square)"],
  ["fault", "fault armed by the harness (drawn as a diamond)"],
  ["violation", "invariant violated (shown in place of the outcome of that step)"],
];

interface LanesProps {
  readonly steps: readonly Step[];
  readonly selected: number | null;
  readonly onSelect: (stepIndex: number) => void;
}

interface StepColumnProps {
  readonly step: Step;
  /** Place of the step in the list, counted from 0. */
  readonly place: number;
  readonly pressed: boolean;
  readonly onSelect: (stepIndex: number) => void;
}

/** One step: a button holding one cell per lane, the marker in the lane of the step, and its number. */
function StepColumn({ step, place, pressed, onSelect }: StepColumnProps) {
  const sentence = narrate(step);
  return (
    <li className="lanes__col">
      <button
        type="button"
        className="lanes__step"
        aria-pressed={pressed}
        aria-label={`Step ${place + 1}, ${step.lane}: ${sentence}`}
        title={sentence}
        onClick={() => {
          onSelect(step.index);
        }}
      >
        {LANES.map((lane) => (
          <span key={lane} className="lanes__cell">
            {lane === step.lane ? <Marker kind={markerKind(step)} /> : null}
          </span>
        ))}
        <span className="lanes__tick">{place + 1}</span>
      </button>
    </li>
  );
}

function LaneLabels() {
  return (
    <div className="lanes__labels" aria-hidden="true">
      {LANES.map((lane) => (
        <span key={lane}>{lane}</span>
      ))}
      <span className="lanes__axis-title">step</span>
    </div>
  );
}

function ScrollHint({ count }: { count: number }) {
  if (count <= STEPS_THAT_FIT) return null;
  return (
    <p className="lanes__hint" data-scroll-note="">
      {count} steps. If they do not all fit, the lanes scroll sideways and follow the selected step.
    </p>
  );
}

function LanesLegend() {
  return (
    <ul className="lanes__legend">
      {LEGEND.map(([kind, label]) => (
        <li key={kind}>
          <Marker kind={kind} />
          {label}
        </li>
      ))}
    </ul>
  );
}

export function Lanes({ steps, selected, onSelect }: LanesProps) {
  const position = Math.max(
    0,
    steps.findIndex((s) => s.index === selected),
  );
  // Keeps the selected step in view when there are more steps than fit the width.
  const follow = (element: HTMLDivElement | null) => {
    if (!element) return;
    element.scrollLeft = ((position + 0.5) / steps.length) * element.scrollWidth - element.clientWidth / 2;
  };
  return (
    <div className="lanes">
      <LaneLabels />
      <div
        className="lanes__scroll"
        data-scroll-region=""
        role="group"
        aria-label="Steps by lane. The step list below has the same content as text."
        ref={follow}
      >
        <ol className="lanes__track">
          {steps.map((step, place) => (
            <StepColumn
              key={step.index}
              step={step}
              place={place}
              pressed={step.index === selected}
              onSelect={onSelect}
            />
          ))}
        </ol>
      </div>
      <ScrollHint count={steps.length} />
      <LanesLegend />
    </div>
  );
}
