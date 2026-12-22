// The time-lapse of a table: a basin for each partition, with the controls and the words to it. The
// landing page and the explorer show it, each with its own state.
import { formatBytes } from "../format/format";
import type { Scenario } from "../generated/report";
import { useRenderer } from "../water/useRenderer";
import { attachBasin, type BasinSource, type PointedFile } from "./BasinView";
import { partitionNames } from "./plan";
import { partitionLabel, partitionNote, tellFile, tellFrame } from "./tell";

export interface LapseProps {
  readonly scenario: Scenario;
  readonly source: BasinSource;
  readonly frame: number;
  readonly playing: boolean;
  readonly onPlay: () => void;
  readonly onFrame: (frame: number) => void;
  /** Lets the reader pick a partition. */
  readonly pick?: { readonly name: string | null; readonly onPick: (name: string) => void };
  readonly pointed?: PointedFile | null;
}

function Names({ scenario, frame, pick }: LapseProps) {
  return (
    <ul className="lapse__names">
      {partitionNames(scenario).map((name) => {
        const words = (
          <>
            <strong>{partitionLabel(name)}</strong>
            <span>{partitionNote(scenario.frames[frame], name)}</span>
          </>
        );
        return (
          <li key={name}>
            {pick ? (
              <button
                type="button"
                aria-pressed={pick.name === name}
                onClick={() => {
                  pick.onPick(name);
                }}
              >
                {words}
              </button>
            ) : (
              words
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Pixels each basin needs so that its rows of files can be told apart. */
const LEAST_BASIN = 60;

function Picture({ scenario, source, pointed }: LapseProps) {
  const basins = partitionNames(scenario).length;
  return (
    <div className="lapse__picture">
      <canvas
        className="lapse__basin"
        ref={useRenderer(attachBasin, source)}
        role="img"
        aria-label="The files of each partition at this moment. The text below says what happened."
        {...(basins > 4 ? { style: { minHeight: basins * LEAST_BASIN } } : {})}
      />
      {pointed ? (
        <p className="lapse__tip" style={{ "--x": `${pointed.x}px`, "--y": `${pointed.y}px` } as object}>
          {tellFile(pointed.file, scenario.target_file_size_bytes)}
        </p>
      ) : null}
    </div>
  );
}

function Controls({ scenario, frame, playing, onPlay, onFrame }: LapseProps) {
  const count = scenario.frames.length;
  return (
    <div className="lapse__controls">
      <button type="button" className="site-button site-button--small" onClick={onPlay}>
        {playing ? "Pause" : "Play"}
      </button>
      <input
        type="range"
        aria-label="Moment"
        min={0}
        max={count - 1}
        value={frame}
        aria-valuetext={`${frame + 1} of ${count}. ${tellFrame(scenario, frame)}`}
        onChange={(event) => {
          onFrame(Number(event.currentTarget.value));
        }}
      />
      <span className="lapse__count">
        {frame + 1} of {count}
      </span>
    </div>
  );
}

function Key({ scenario }: { scenario: Scenario }) {
  const deletes = scenario.frames.some((f) => f.partitions.some((p) => p.files.some((file) => file[4] > 0)));
  return (
    <p className="lapse__key">
      <span className="lapse__swatch lapse__swatch--small">
        Too small: under half the {formatBytes(scenario.target_file_size_bytes)} target
      </span>
      <span className="lapse__swatch lapse__swatch--good">Well-sized</span>
      {deletes ? (
        <span className="lapse__swatch lapse__swatch--notch">
          Notch: a delete file hides rows of this file
        </span>
      ) : null}
      <span>The water rises with the bytes.</span>
    </p>
  );
}

export function Lapse(props: LapseProps) {
  const { scenario, frame } = props;
  return (
    <div className="lapse">
      <Names {...props} />
      <Picture {...props} />
      <Controls {...props} />
      <p className="lapse__tell">{tellFrame(scenario, frame)}</p>
      <Key scenario={scenario} />
    </div>
  );
}
