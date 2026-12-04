// Three lanes (writer, maintainer, storage) on a shared step axis, drawn as SVG at a fixed scale.
// On narrow screens the drawing scrolls sideways under fixed lane labels.
import { narrate, stepSucceeded } from "../format/narrate";
import type { Step } from "../generated/report";

const LANES: readonly Step["lane"][] = ["writer", "maintainer", "storage"];
const COLUMN = 40;
const ROW = 36;
const AXIS = 28;
const PAD = 8;
const FAILED = new Set(["failed", "crashed", "safety-abort"]);

export type MarkerKind = "violation" | "done" | "failed" | "declined";

export function markerKind(step: Step): MarkerKind {
  if (step.violation) return "violation";
  if (stepSucceeded(step)) return "done";
  return FAILED.has(step.outcome) ? "failed" : "declined";
}

function Marker({ kind, cx, cy }: { kind: MarkerKind; cx: number; cy: number }) {
  if (kind === "violation") {
    return (
      <>
        <circle className="lanes__mark lanes__mark--violation" cx={cx} cy={cy} r="11" />
        <text className="lanes__bang" x={cx} y={cy + 4.5} textAnchor="middle">
          !
        </text>
      </>
    );
  }
  if (kind === "failed") {
    return <rect className="lanes__mark lanes__mark--failed" x={cx - 7} y={cy - 7} width="14" height="14" />;
  }
  return <circle className={`lanes__mark lanes__mark--${kind}`} cx={cx} cy={cy} r="7" />;
}

interface LanesProps {
  readonly steps: readonly Step[];
  readonly selected: number | null;
  readonly onSelect: (stepIndex: number) => void;
}

export function Lanes({ steps, selected, onSelect }: LanesProps) {
  const width = steps.length * COLUMN + PAD * 2;
  const height = LANES.length * ROW + AXIS;
  const selectedX =
    PAD +
    Math.max(
      0,
      steps.findIndex((s) => s.index === selected),
    ) *
      COLUMN +
    COLUMN / 2;
  return (
    <div className="lanes">
      <div className="lanes__labels" aria-hidden="true">
        {LANES.map((lane) => (
          <span key={lane}>{lane}</span>
        ))}
        <span className="lanes__axis-title">step</span>
      </div>
      <div
        className="lanes__scroll"
        tabIndex={0}
        role="group"
        aria-label="Step lanes. Scroll sideways for more steps."
        ref={(element) => {
          // Keeps the selected step in view when the lanes are wider than the screen.
          if (element) element.scrollLeft = selectedX - element.clientWidth / 2;
        }}
      >
        <svg
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label="Writer, maintainer and storage steps on a shared step axis. The step list below has the same content as text."
        >
          {LANES.map((lane, row) => (
            <rect
              key={lane}
              className="lanes__row"
              x="0"
              y={row * ROW + 2}
              width={width}
              height={ROW - 4}
              rx="4"
            />
          ))}
          {steps.map((step, column) => {
            const cx = PAD + column * COLUMN + COLUMN / 2;
            const cy = LANES.indexOf(step.lane) * ROW + ROW / 2;
            const kind = markerKind(step);
            const isSelected = step.index === selected;
            return (
              <g
                key={step.index}
                className="lanes__step"
                onClick={() => {
                  onSelect(step.index);
                }}
              >
                <title>{narrate(step)}</title>
                {isSelected ? (
                  <rect
                    className="lanes__selected"
                    x={cx - COLUMN / 2 + 2}
                    y="0"
                    width={COLUMN - 4}
                    height={height}
                    rx="4"
                  />
                ) : null}
                <rect className="lanes__hit" x={cx - COLUMN / 2} y="0" width={COLUMN} height={height} />
                <Marker kind={kind} cx={cx} cy={cy} />
                <text className="lanes__tick" x={cx} y={height - 9} textAnchor="middle">
                  {step.index}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <ul className="lanes__legend">
        <li>
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <circle className="lanes__mark lanes__mark--done" cx="8" cy="8" r="6" />
          </svg>
          committed or ok
        </li>
        <li>
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <circle className="lanes__mark lanes__mark--declined" cx="8" cy="8" r="6" />
          </svg>
          classified refusal (conflict, validation, nothing to do)
        </li>
        <li>
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <rect className="lanes__mark lanes__mark--failed" x="2" y="2" width="12" height="12" />
          </svg>
          failed, crashed or aborted
        </li>
        <li>
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <circle className="lanes__mark lanes__mark--violation" cx="8" cy="8" r="7" />
            <text className="lanes__bang" x="8" y="12" textAnchor="middle">
              !
            </text>
          </svg>
          invariant violated
        </li>
      </ul>
    </div>
  );
}
