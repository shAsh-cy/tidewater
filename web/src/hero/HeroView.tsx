// View 1, the table time-lapse: partition bands on a canvas, a scrubber, narration and totals.
import { useId, useMemo } from "react";
import { useController } from "../app/controller";
import { readyData } from "../data/dataset";
import { Badge, Button, Slider, StatePanel } from "../design/components";
import { formatBytes, formatCount, formatDuration, formatPercent, plural } from "../format/format";
import { narrate } from "../format/narrate";
import type { Frame, Scenario } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { activeData, heroFocus, heroFrame, heroResource } from "../state/selectors";
import { useStore } from "../state/store";
import { HeroCanvas } from "./HeroCanvas";
import { SIZE_CLASSES } from "./scale";

function ScenarioPicker() {
  const controller = useController();
  const id = useId();
  const selected = useStore((s) => s.hero.scenario);
  const matrix = useStore((s) => activeData(s).matrix);
  const loaded = useStore((s) => activeData(s).scenarios);
  const user = useStore((s) => s.user !== null);
  const names = useMemo(() => {
    const listed = user ? [] : (readyData(matrix)?.scenarios.map((s) => s.name) ?? []);
    return [...new Set([...listed, ...Object.keys(loaded), selected])];
  }, [matrix, loaded, selected, user]);
  return (
    <div className="hero__picker">
      <label htmlFor={id}>Scenario</label>
      <select
        id={id}
        value={selected}
        onChange={(event) => {
          controller.selectScenario(event.currentTarget.value);
        }}
      >
        {names.map((name) => (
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

function PartitionLabels({ frame }: { frame: Frame }) {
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
          <span className="hero__label-count">{plural(p.files.length, "file")}</span>
        </button>
      ))}
    </div>
  );
}

function Legend({ scenario }: { scenario: Scenario }) {
  return (
    <div className="hero__legend">
      <p className="hero__legend-title">
        File color: size against the {formatBytes(scenario.target_file_size_bytes)} target.{" "}
        <span className="hero__legend-note">
          Area is proportional to bytes, on one scale for every band and frame.
        </span>
      </p>
      <ul>
        {SIZE_CLASSES.map((c) => (
          <li key={c.id}>
            <span className={`hero__swatch hero__swatch--${c.id}`} aria-hidden="true" />
            {c.label}
          </li>
        ))}
        <li>
          <span className="hero__swatch hero__swatch--hatch" aria-hidden="true" />
          hatched share: rows removed by delete files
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
        : "Point at a file in the picture for its size and delete burden."}
    </p>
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

function SidePanel({ scenario, frame }: { scenario: Scenario; frame: Frame }) {
  const index = useStore((s) => s.hero.frame);
  const focus = useStore(heroFocus);
  const partition = frame.partitions.find((p) => p.partition === focus);
  const partitionBytes = partition?.files.reduce((sum, f) => sum + f[1], 0) ?? 0;
  const t = frame.totals;
  return (
    <aside className="hero__panel" aria-label="Table totals at this frame">
      <h3>Table so far</h3>
      <dl className="hero__stats">
        <Stat label="Data files" value={formatCount(t.data_files)} unit="files" />
        <Stat label="Delete files" value={formatCount(t.delete_files)} unit="files" />
        <Stat label="Manifests" value={formatCount(t.manifests)} unit="files" />
        <Stat label="Data size" value={formatBytes(t.bytes)} />
        <Stat label="Class A requests" value={formatCount(t.class_a)} unit="requests" />
        <Stat label="Class B requests" value={formatCount(t.class_b)} unit="requests" />
      </dl>
      <h3>Highlighted partition</h3>
      <p className="hero__focus">
        <code>{focus ?? "none"}</code>: {plural(partition?.files.length ?? 0, "data file")},{" "}
        {formatBytes(partitionBytes)}
      </p>
      <Sparkline scenario={scenario} frame={index} />
    </aside>
  );
}

function Controls({ scenario, frame }: { scenario: Scenario; frame: Frame }) {
  const controller = useController();
  const index = useStore((s) => s.hero.frame);
  const playing = useStore((s) => s.hero.playing);
  const count = scenario.frames.length;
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
        label="Frame (arrow keys step through snapshots)"
        hideLabel
        min={1}
        max={count}
        value={index + 1}
        valueText={`Frame ${index + 1} of ${count}`}
        onChange={(value) => {
          controller.setFrame(value - 1);
        }}
      />
      <p className="hero__time">Simulated time: {formatDuration(frame.step.sim_time_ms ?? 0)}</p>
    </div>
  );
}

function HeroReady({ scenario }: { scenario: Scenario }) {
  const frame = useStore(heroFrame);
  const playing = useStore((s) => s.hero.playing);
  const hasMaintenance = useMemo(() => scenario.frames.some((f) => f.step.lane === "maintainer"), [scenario]);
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
        <StatePanel kind="empty" title="No maintenance ran in this scenario">
          <p>Only writer activity is recorded, so the bands fragment and nothing heals them.</p>
        </StatePanel>
      )}
      <div className="hero__stage">
        <div className="hero__picture">
          <PartitionLabels frame={frame} />
          <HeroCanvas scenario={scenario} />
        </div>
        <SidePanel scenario={scenario} frame={frame} />
      </div>
      <p className="hero__narration" aria-live={playing ? "off" : "polite"}>
        {narrate(frame.step)}
      </p>
      <Controls scenario={scenario} frame={frame} />
      <Legend scenario={scenario} />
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
