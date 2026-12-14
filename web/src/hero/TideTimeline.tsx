// The scrubber of the time-lapse as a tide timeline: one tick per frame, a longer mark below the
// track where a compaction committed, and the files the writers added as a swell line above it.
// The control itself is the native range input of the Slider, so arrow keys step through frames.
import { useController } from "../app/controller";
import { Slider } from "../design/components";
import type { Scenario } from "../generated/report";
import { useStore } from "../state/store";
import { lowTideText, swellText, tide } from "./tide";

/** The drawing is 100 units wide, one per percent of the track, and 36 units (CSS pixels) tall. */
const SWELL_BASE = 11;
const SWELL_HEIGHT = 9;

function position(frame: number, count: number): number {
  return count <= 1 ? 50 : (frame / (count - 1)) * 100;
}

/** The drawing on the track: the base line, the swell of the writers, and one tick per frame. */
function TideTrack({ scenario }: { scenario: Scenario }) {
  const count = scenario.frames.length;
  const marks = tide(scenario);
  const swell = marks.swell
    .map((files, i) => {
      const y = SWELL_BASE - (marks.peak > 0 ? (files / marks.peak) * SWELL_HEIGHT : 0);
      return `${position(i, count).toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  return (
    <svg
      className="tide"
      viewBox="0 0 100 36"
      preserveAspectRatio="none"
      role="img"
      aria-label={`${swellText(marks)} ${lowTideText(marks)}`}
    >
      <line className="tide__base" x1="0" x2="100" y1={SWELL_BASE} y2={SWELL_BASE} />
      <polyline className="tide__swell" points={swell} />
      {scenario.frames.map((frame, i) => {
        const x = position(i, count);
        // Every frame has a tick above the track; a compaction adds a longer mark below it.
        const low = marks.lowTides.includes(i) ? `M${x} 29V36` : "";
        return (
          <path
            key={frame.step.index}
            className={low ? "tide__tick tide__tick--low" : "tide__tick"}
            d={`M${x} 15V19${low}`}
          />
        );
      })}
    </svg>
  );
}

export function TideTimeline({ scenario }: { scenario: Scenario }) {
  const controller = useController();
  const index = useStore((s) => s.hero.frame);
  const count = scenario.frames.length;
  return (
    <Slider
      label="Frame (arrow keys step through frames)"
      hideLabel
      min={1}
      max={count}
      value={index + 1}
      valueText={`Frame ${index + 1} of ${count}`}
      onChange={(value) => {
        controller.setFrame(value - 1);
      }}
      track={<TideTrack scenario={scenario} />}
    />
  );
}
