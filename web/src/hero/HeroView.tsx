// View 1, the table time-lapse: partition bands on a canvas, a scrubber, narration and totals.
import { useId, useMemo } from "react";
import { useController } from "../app/controller";
import { readyData } from "../data/dataset";
import { Badge, Button, Slider, StatePanel } from "../design/components";
import { Icon } from "../design/icons";
import { formatBytes, formatCount, formatDuration, formatPercent, plural } from "../format/format";
import { frameSnapshots, narrateFrame } from "../format/narrate";
import type { Frame, PartitionState, Scenario } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { activeData, heroFocus, heroFrame, heroResource } from "../state/selectors";
import { useStore } from "../state/store";
import { HeroCanvas } from "./HeroCanvas";
import { changedPartitions, scaleBytes } from "./layout";
import { SIZE_CLASSES } from "./scale";

function ScenarioPicker() {
  const controller = useController();
  const id = useId();
  const selected = useStore((s) => s.hero.scenario);
  const matrix = useStore((s) => activeData(s).matrix);
  const loaded = useStore((s) => activeData(s).scenarios);
  const user = useStore((s) => s.user !== null);
  const resource = useStore(heroResource);
  // The picker names the scenario on screen, which is the file's own name when the two differ.
  const shown = readyData(resource)?.name ?? selected;
  const names = useMemo(() => {
    const listed = user ? [] : (readyData(matrix)?.scenarios.map((s) => s.name) ?? []);
    return [...new Set([...listed, ...Object.keys(loaded), shown])];
  }, [matrix, loaded, shown, user]);
  const absent = resource === undefined ? user : resource.status === "missing";
  const options = names.length <= 1 && absent ? [] : names;
  return (
    <div className="hero__picker">
      <label htmlFor={id}>Scenario</label>
      <select
        id={id}
        value={options.length === 0 ? "" : shown}
        disabled={options.length === 0}
        onChange={(event) => {
          controller.selectScenario(event.currentTarget.value);
        }}
      >
        {options.length === 0 ? <option value="">none available</option> : null}
        {options.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
    </div>
  );
}

// Splits "key=value" so narrow screens can show the value alone.
function PartitionName({ name }: { name: string }) {
  const cut = name.lastIndexOf("=") + 1;
  return (
    <span className="hero__label-name">
      <span className="hero__label-key">{name.slice(0, cut)}</span>
      {name.slice(cut)}
    </span>
  );
}

function PartitionLabels({ frame, changed }: { frame: Frame; changed: readonly string[] }) {
  const controller = useController();
  const focus = useStore(heroFocus);
  return (
    <div className="hero__labels" role="group" aria-label="Partitions. Choose one to highlight.">
      {frame.partitions.map((p) => (
        <button
          key={p.partition}
          type="button"
          className="hero__label"
          aria-pressed={p.partition === focus}
          title={p.partition}
          onClick={() => {
            controller.setFocus(p.partition);
          }}
        >
          <PartitionName name={p.partition} />
          {changed.includes(p.partition) ? (
            <span className="tw-visually-hidden">, changed in this frame</span>
          ) : null}
          <span className="hero__label-count">
            {formatCount(p.files.length)}
            <span className="hero__label-unit"> {p.files.length === 1 ? "file" : "files"}</span>
          </span>
        </button>
      ))}
    </div>
  );
}

/**
 * The scale of the picture, in a row above the bands: a bracket as wide as one file of the target
 * size drawn at full band height, and the bytes the full band width stands for.
 */
function Scale({ scenario }: { scenario: Scenario }) {
  const maxBytes = useMemo(() => scaleBytes(scenario), [scenario]);
  const target = scenario.target_file_size_bytes;
  const share = maxBytes > 0 ? target / maxBytes : 0;
  const fits = share > 0 && share <= 1;
  const end = `${(share * 100).toFixed(2)}%`;
  const full = fits
    ? `full width: ${formatBytes(maxBytes)}`
    : `full width: ${formatBytes(maxBytes)}, less than one ${formatBytes(target)} target file`;
  return (
    <>
      <span className="hero__scale-label">{fits ? `${formatBytes(target)} target` : "scale"}</span>
      <div className="hero__scale">
        {fits ? (
          <svg className="hero__scale-bracket" aria-hidden="true">
            <line x1="0" x2={end} y1="50%" y2="50%" />
            <line x1="0" x2="0" y1="0" y2="100%" />
            <line x1={end} x2={end} y1="0" y2="100%" />
          </svg>
        ) : null}
        {maxBytes > 0 && (!fits || share <= SCALE_TEXT_ROOM) ? (
          <span className="hero__scale-full">{full}</span>
        ) : null}
      </div>
    </>
  );
}

/** Above this share of the band width the bracket would run under the full-width text. */
const SCALE_TEXT_ROOM = 0.6;

function Swatches({ muted }: { muted: boolean }) {
  return (
    <>
      {SIZE_CLASSES.map((c) => (
        <li key={c.id}>
          <span
            className={`hero__swatch hero__swatch--${c.id}${muted ? " hero__swatch--muted" : ""}`}
            aria-hidden="true"
          />
          {c.label}
        </li>
      ))}
    </>
  );
}

function Legend({ scenario }: { scenario: Scenario }) {
  return (
    <div className="hero__legend">
      <p className="hero__legend-title">
        File color: size against the {formatBytes(scenario.target_file_size_bytes)} target.{" "}
        <span className="hero__legend-note">
          Area is proportional to bytes, on one scale for every band and frame. The bracket above the bands is
          as wide as one target-size file drawn at full band height.
        </span>
      </p>
      <ul>
        <li className="hero__legend-group">Highlighted partition:</li>
        <Swatches muted={false} />
      </ul>
      <ul>
        <li className="hero__legend-group">Other partitions, shown muted:</li>
        <Swatches muted />
      </ul>
      <ul>
        <li>
          <span className="hero__swatch hero__swatch--hatch" aria-hidden="true" />
          hatched share: rows removed by delete files
        </li>
        <li>
          <span className="hero__swatch hero__swatch--changed" aria-hidden="true" />
          bar at the left edge: this frame changed the partition
        </li>
      </ul>
      <HoverDetails />
    </div>
  );
}

function HoverDetails() {
  const hover = useStore((s) => s.hero.hover);
  return (
    <p className="hero__hover">
      {hover
        ? `File ${hover.file[0]} in ${hover.partition}: ${formatBytes(hover.file[1])}, ${plural(hover.file[2], "row")}, ${formatPercent(hover.file[3] / Math.max(1, hover.file[2]))} of rows removed by ${plural(hover.file[4], "delete file")}.`
        : null}
      {hover ? null : (
        <>
          <span className="hero__hover-pointer">
            For one file&apos;s size and delete burden, point at it in the picture or open the file list in
            the totals panel.
          </span>
          <span className="hero__hover-touch">
            For one file&apos;s size and delete burden, open the file list in the totals panel.
          </span>
        </>
      )}
    </p>
  );
}

/** The same per-file details the pointer shows, as a list any keyboard or screen reader can reach. */
function FileList({ partition }: { partition: PartitionState | undefined }) {
  if (!partition) return null;
  return (
    <details className="hero__files">
      <summary>
        Files in {partition.partition} ({formatCount(partition.files.length)})
      </summary>
      <div className="hero__files-scroll">
        <table className="hero__files-table">
          <caption className="tw-visually-hidden">
            Data files in the highlighted partition at this frame
          </caption>
          <thead>
            <tr>
              <th scope="col">File</th>
              <th scope="col">Size</th>
              <th scope="col">Rows</th>
              <th scope="col">Rows removed by deletes</th>
              <th scope="col">Delete files</th>
            </tr>
          </thead>
          <tbody>
            {partition.files.map((file) => (
              <tr key={file[0]}>
                <th scope="row">{file[0]}</th>
                <td>{formatBytes(file[1])}</td>
                <td>{formatCount(file[2])}</td>
                <td>{formatPercent(file[3] / Math.max(1, file[2]))}</td>
                <td>{formatCount(file[4])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function Sparkline({ scenario, frame }: { scenario: Scenario; frame: number }) {
  const { points, max } = useMemo(() => {
    const counts = scenario.frames.map((f) => f.totals.data_files);
    const top = Math.max(1, ...counts);
    const last = Math.max(1, counts.length - 1);
    const text = counts
      .map((c, i) => `${((i / last) * 100).toFixed(2)},${(30 - (c / top) * 28).toFixed(2)}`)
      .join(" ");
    return { points: text, max: top };
  }, [scenario]);
  const x = (frame / Math.max(1, scenario.frames.length - 1)) * 100;
  return (
    <figure className="hero__spark">
      <figcaption>
        Data files per frame <span className="tw-muted">(peak {formatCount(max)} files)</span>
      </figcaption>
      <svg
        viewBox="0 0 100 32"
        preserveAspectRatio="none"
        role="img"
        aria-label="Data file count across the scenario"
      >
        <polyline className="hero__spark-line" points={points} />
        <line className="hero__spark-cursor" x1={x} x2={x} y1="0" y2="32" />
      </svg>
      <div className="hero__spark-axis" aria-hidden="true">
        <span>frame 1</span>
        <span>baseline: 0 files</span>
        <span>frame {scenario.frames.length}</span>
      </div>
    </figure>
  );
}

function Stat({ label, value, unit }: { label: string; value: string; unit?: string }) {
  return (
    <div className="hero__stat">
      <dt>{label}</dt>
      <dd>
        {value}
        {unit ? <span className="hero__unit"> {unit}</span> : null}
      </dd>
    </div>
  );
}

/**
 * A request total of the maintenance runs. Before the first maintenance run there is nothing to
 * count, which reads "none yet": a bare 0 beside thirty written files would look like a mistake.
 */
interface RequestStatProps {
  readonly label: string;
  readonly count: number;
  /** A maintenance run has happened by this frame. */
  readonly maintained: boolean;
  /** The scenario has a maintenance run in some frame. */
  readonly ever: boolean;
}

function RequestStat({ label, count, maintained, ever }: RequestStatProps) {
  if (!maintained && count === 0) return <Stat label={label} value={ever ? "none yet" : "none"} />;
  return <Stat label={label} value={formatCount(count)} unit={count === 1 ? "request" : "requests"} />;
}

function SidePanel({ scenario, frame }: { scenario: Scenario; frame: Frame }) {
  const index = useStore((s) => s.hero.frame);
  const focus = useStore(heroFocus);
  const partition = frame.partitions.find((p) => p.partition === focus);
  const partitionBytes = partition?.files.reduce((sum, f) => sum + f[1], 0) ?? 0;
  const t = frame.totals;
  const maintained = scenario.frames.slice(0, index + 1).some((f) => f.step.lane === "maintainer");
  const ever = maintained || scenario.frames.some((f) => f.step.lane === "maintainer");
  return (
    <aside className="hero__panel" aria-label="Table totals at this frame">
      <h3>Table so far</h3>
      <dl className="hero__stats">
        <Stat
          label="Data files"
          value={formatCount(t.data_files)}
          unit={t.data_files === 1 ? "file" : "files"}
        />
        <Stat
          label="Delete files"
          value={formatCount(t.delete_files)}
          unit={t.delete_files === 1 ? "file" : "files"}
        />
        <Stat
          label="Manifests"
          value={formatCount(t.manifests)}
          unit={t.manifests === 1 ? "file" : "files"}
        />
        <Stat label="Data size" value={formatBytes(t.bytes)} />
      </dl>
      <h3>Maintenance requests so far</h3>
      <dl className="hero__stats">
        <RequestStat label="Class A" count={t.class_a} maintained={maintained} ever={ever} />
        <RequestStat label="Class B" count={t.class_b} maintained={maintained} ever={ever} />
      </dl>
      <p className="hero__panel-note">
        {ever ? "" : "No maintenance runs in this scenario. "}
        Class A: PUT, COPY, multipart and LIST requests. Class B: GET and HEAD requests. Only the requests of
        maintenance runs are metered; the requests of the writers are not in these documents.
      </p>
      <h3>Highlighted partition</h3>
      <p className="hero__focus">
        <code>{focus ?? "none"}</code>: {plural(partition?.files.length ?? 0, "data file")},{" "}
        {formatBytes(partitionBytes)}
      </p>
      <FileList partition={partition} />
      <Sparkline scenario={scenario} frame={index} />
    </aside>
  );
}

function Controls({ scenario, frame }: { scenario: Scenario; frame: Frame }) {
  const controller = useController();
  const index = useStore((s) => s.hero.frame);
  const playing = useStore((s) => s.hero.playing);
  const count = scenario.frames.length;
  // The harness records the simulated clock as an absolute time, so the page shows time elapsed.
  const elapsed = Math.max(0, (frame.step.sim_time_ms ?? 0) - (scenario.frames[0]?.step.sim_time_ms ?? 0));
  return (
    <div className="hero__controls">
      <div className="hero__buttons">
        <Button
          icon="previous"
          aria-label="Previous frame"
          disabled={index === 0}
          onClick={() => {
            controller.stepFrame(-1);
          }}
        />
        <Button
          variant="primary"
          icon={playing ? "pause" : "play"}
          onClick={() => {
            controller.togglePlaying();
          }}
        >
          {playing ? "Pause" : "Play"}
        </Button>
        <Button
          icon="next"
          aria-label="Next frame"
          disabled={index >= count - 1}
          onClick={() => {
            controller.stepFrame(1);
          }}
        />
      </div>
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
      />
      <p className="hero__time" title="Simulated time elapsed since the first frame">
        Simulated time: {formatDuration(elapsed)}
      </p>
    </div>
  );
}

function Narration({ frames, index }: { frames: readonly Frame[]; index: number }) {
  const playing = useStore((s) => s.hero.playing);
  return (
    <p className="hero__narration" aria-live={playing ? "off" : "polite"}>
      {narrateFrame(frames, index)}
      <span className="hero__narration-note"> ({frameSnapshots(frames, index)})</span>
    </p>
  );
}

function HeroReady({ scenario }: { scenario: Scenario }) {
  const frame = useStore(heroFrame);
  const index = useStore((s) => s.hero.frame);
  const hasMaintenance = useMemo(() => scenario.frames.some((f) => f.step.lane === "maintainer"), [scenario]);
  const bands = useMemo(() => Math.max(1, ...scenario.frames.map((f) => f.partitions.length)), [scenario]);
  const changed = useMemo(() => changedPartitions(scenario, index), [scenario, index]);
  if (!frame) {
    return (
      <StatePanel kind="empty" title="This scenario has no frames">
        <p>The file is valid but records no step that changed the table, so there is nothing to draw.</p>
      </StatePanel>
    );
  }
  return (
    <>
      <div className="hero__meta">
        <p className="hero__description">{scenario.description ?? scenario.title}</p>
        <Badge tone="neutral" icon="info">
          engine {scenario.engine}, {scenario.tier} tier
        </Badge>
      </div>
      {hasMaintenance ? null : (
        <p className="hero__notice" role="status">
          <Icon name="skipped" />
          <span>
            <strong>No maintenance ran in this scenario.</strong> Only writer activity is recorded, so nothing
            here compacts or cleans the table.
          </span>
        </p>
      )}
      <div className="hero__stage">
        <div className="hero__main">
          <div className="hero__picture" data-bands={Math.min(bands, 12)}>
            <Scale scenario={scenario} />
            <PartitionLabels frame={frame} changed={changed} />
            <HeroCanvas scenario={scenario} />
          </div>
          <Narration frames={scenario.frames} index={index} />
          <Controls scenario={scenario} frame={frame} />
          <Legend scenario={scenario} />
        </div>
        <SidePanel scenario={scenario} frame={frame} />
      </div>
    </>
  );
}

export function HeroView() {
  const resource = useStore(heroResource);
  const title = readyData(resource)?.title ?? "Table time-lapse";
  return (
    <section className="hero" aria-labelledby="hero-title">
      <header className="hero__head">
        <h2 id="hero-title">{title}</h2>
        <ScenarioPicker />
      </header>
      <ResourceGate resource={resource} what="scenario">
        {(scenario) => <HeroReady scenario={scenario} />}
      </ResourceGate>
    </section>
  );
}
