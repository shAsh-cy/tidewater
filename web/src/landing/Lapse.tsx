// The time-lapse of the published scenario: small writes for two days, then one compaction.
import { attachBasin, type BasinSource } from "../basin/BasinView";
import { partitionNames } from "../basin/plan";
import { formatBytes, plural } from "../format/format";
import type { Scenario } from "../generated/report";
import { evidenceFile, explorer } from "../shell/links";
import { useRenderer } from "../water/useRenderer";
import type { LandingController } from "./controller";
import { partitionLabel, partitionNote, tellFrame } from "./facts";
import { Absent, Section } from "./Section";
import { useStore } from "./store";

export interface LapseData {
  readonly scenario: Scenario;
  readonly source: BasinSource;
}

function Names({ scenario }: { scenario: Scenario }) {
  const index = useStore((s) => s.lapse.frame);
  return (
    <ul className="lapse__names">
      {partitionNames(scenario).map((name) => (
        <li key={name}>
          <strong>{partitionLabel(name)}</strong>
          <span>{partitionNote(scenario.frames[index], name)}</span>
        </li>
      ))}
    </ul>
  );
}

function Controls({ scenario, controller }: { scenario: Scenario; controller: LandingController }) {
  const index = useStore((s) => s.lapse.frame);
  const playing = useStore((s) => s.lapse.playing);
  const count = scenario.frames.length;
  return (
    <div className="lapse__controls">
      <button
        type="button"
        className="site-button site-button--small"
        onClick={() => {
          controller.togglePlaying();
        }}
      >
        {playing ? "Pause" : "Play"}
      </button>
      <input
        type="range"
        aria-label="Moment"
        min={0}
        max={count - 1}
        value={index}
        aria-valuetext={`${index + 1} of ${count}. ${tellFrame(scenario, index)}`}
        onChange={(event) => {
          controller.showFrame(Number(event.currentTarget.value));
        }}
      />
      <span className="lapse__count">
        {index + 1} of {count}
      </span>
    </div>
  );
}

function Tell({ scenario }: { scenario: Scenario }) {
  const index = useStore((s) => s.lapse.frame);
  return <p className="lapse__tell">{tellFrame(scenario, index)}</p>;
}

function Key({ target }: { target: number }) {
  return (
    <p className="lapse__key">
      <span className="lapse__swatch lapse__swatch--small">
        Too small: under half the {formatBytes(target)} target
      </span>
      <span className="lapse__swatch lapse__swatch--good">Well-sized</span>
      <span>The water rises with the bytes of the day.</span>
    </p>
  );
}

function Player({ scenario, source, controller }: LapseData & { controller: LandingController }) {
  return (
    <div className="lapse">
      <Names scenario={scenario} />
      <canvas
        className="lapse__basin"
        ref={useRenderer(attachBasin, source)}
        role="img"
        aria-label="The files of each day at this moment. The text below says what happened."
      />
      <Controls scenario={scenario} controller={controller} />
      <Tell scenario={scenario} />
      <Key target={scenario.target_file_size_bytes} />
      <p className="source">
        Recorded from the test scenario {scenario.title}, with small test files.{" "}
        <a href={explorer("timelapse")}>Open it in the explorer</a> or read{" "}
        <a href={evidenceFile(`scenarios/${scenario.engine}-${scenario.name}.json`)}>the data</a>.
      </p>
    </div>
  );
}

export function Lapse({ data, controller }: { data: LapseData | null; controller: LandingController }) {
  const days = data ? partitionNames(data.scenario).length : 0;
  const span = days === 2 ? "Two days of small" : days > 0 ? `${plural(days, "day")} of small` : "Small";
  return (
    <Section
      id="lapse"
      depth={1}
      title={`${span} writes, then one compaction`}
      lead="Each basin holds one day of data. Each block is a file, drawn to its size in bytes. Merging small files into large ones is called compaction."
    >
      {data ? (
        <Player {...data} controller={controller} />
      ) : (
        <Absent what="The time-lapse" command="make demo" />
      )}
    </Section>
  );
}
