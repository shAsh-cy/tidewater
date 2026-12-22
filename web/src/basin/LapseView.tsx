// The time-lapse of the explorer: any recorded scenario, with the files of a partition as a list.
import { useController } from "../app/controller";
import { readyData, type Dataset } from "../data/dataset";
import { StatePanel } from "../design/StatePanel";
import { formatBytes, formatCount, formatDuration, plural } from "../format/format";
import { frameSnapshots, narrateFrame } from "../format/narrate";
import type { FileBox, Frame, Scenario } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { Section } from "../shell/Section";
import { ViewHead } from "../shell/ViewHead";
import {
  activeData,
  isUnknownScenario,
  isUserReport,
  shownPartition,
  shownResource,
} from "../state/selectors";
import { useStore } from "../state/store";
import { Lapse } from "./Lapse";
import { filesOf } from "./plan";
import { filesOf as allFiles, partitionLabel } from "./tell";

/** The scenarios to choose from, by name and title: those of the matrix, those loaded, and the one shown. */
function choices({ matrix, scenarios }: Dataset, shown: string, own: boolean): readonly [string, string][] {
  const listed = own ? [] : (readyData(matrix)?.scenarios ?? []);
  const loaded = Object.entries(scenarios).map(([name, r]) => [name, readyData(r)?.title ?? name] as const);
  const first = own && loaded.length > 0 ? [] : [[shown, shown] as const];
  return [...new Map([...first, ...loaded, ...listed.map((s) => [s.name, s.title] as const)])];
}

function ScenarioChoice() {
  const controller = useController();
  const selected = useStore((s) => s.lapse.scenario);
  const data = useStore(activeData);
  const own = useStore(isUserReport);
  const scenarios = choices(data, selected, own);
  if (scenarios.length < 2) return null;
  return (
    <label className="choice">
      Scenario
      <select
        value={selected}
        onChange={(event) => {
          controller.selectScenario(event.currentTarget.value);
        }}
      >
        {scenarios.map(([name, title]) => (
          <option key={name} value={name}>
            {title}
          </option>
        ))}
      </select>
    </label>
  );
}

const COLUMNS = ["File", "Size", "Rows", "Rows hidden by deletes", "Delete files"];

/** The files of the picture as a list, which the keyboard and a screen reader can reach. */
function FileTable({ files }: { files: readonly FileBox[] }) {
  return (
    <div className="scroller" role="group" tabIndex={0} aria-label="Files of the partition">
      <table className="sheet">
        <thead>
          <tr>
            {COLUMNS.map((name) => (
              <th key={name} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {files.map(([id, bytes, rows, hidden, deletes]) => (
            <tr key={id}>
              <th scope="row">{id}</th>
              <td>{formatBytes(bytes)}</td>
              {[rows, hidden, deletes].map((count, i) => (
                <td key={i}>{formatCount(count)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** What maintenance has sent to the store so far. The requests of the writers are not metered. */
function requestsSoFar(scenario: Scenario, index: number): string {
  if (!scenario.frames.some((f) => f.step.lane === "maintainer"))
    return "No maintenance ran in this scenario.";
  if (!scenario.frames.slice(0, index + 1).some((f) => f.step.lane === "maintainer"))
    return "Maintenance has not run yet.";
  const { class_a: writes = 0, class_b: reads = 0 } = scenario.frames[index]?.totals ?? {};
  return `Maintenance has sent ${plural(writes, "write or list request", "writes and list requests")} and ${plural(reads, "read request")} so far.`;
}

function tableNow(frame: Frame): string {
  const files = allFiles(frame);
  const { delete_files: deletes, manifests } = frame.totals;
  const bytes = files.reduce((sum, file) => sum + file[1], 0);
  return `The whole table has ${plural(files.length, "data file")} with ${formatBytes(bytes)}, ${plural(deletes, "delete file")} and ${plural(manifests, "manifest")}, the lists that name them.`;
}

function Moment({ scenario }: { scenario: Scenario }) {
  const index = useStore((s) => s.lapse.frame);
  const partition = useStore(shownPartition) ?? "";
  const frame = scenario.frames[index];
  if (!frame) return null;
  const files = filesOf(frame, partition);
  const since = Math.max(0, (frame.step.sim_time_ms ?? 0) - (scenario.frames[0]?.step.sim_time_ms ?? 0));
  return (
    <Section
      id="moment"
      depth={2}
      title={`${partitionLabel(partition)}, file by file`}
      lead="The files of the partition you picked in the picture, at the same moment."
    >
      <div className="moment">
        {files.length > 0 ? <FileTable files={files} /> : <p className="absent">No files at this moment.</p>}
        <div className="moment__words">
          <p>{tableNow(frame)}</p>
          <p>{requestsSoFar(scenario, index)}</p>
          <p className="source">
            From the record, {formatDuration(since)} of simulated time after the first moment:{" "}
            <span className="moment__record">
              {narrateFrame(scenario.frames, index)} ({frameSnapshots(scenario.frames, index)})
            </span>
            . Engine {scenario.engine}, {scenario.tier} tier.
          </p>
        </div>
      </div>
    </Section>
  );
}

function Player({ scenario }: { scenario: Scenario }) {
  const controller = useController();
  const { frame, playing, pointed } = useStore((s) => s.lapse);
  const picked = useStore(shownPartition);
  if (scenario.frames.length === 0) {
    return (
      <StatePanel kind="empty" title="This scenario has no frames">
        <p>The file is valid but records no step that changed the table, so there is nothing to draw.</p>
      </StatePanel>
    );
  }
  return (
    <Lapse
      scenario={scenario}
      source={controller.basinSource(scenario)}
      frame={frame}
      playing={playing}
      pointed={pointed}
      pick={{
        name: picked,
        onPick: (name) => {
          controller.setFocus(name);
        },
      }}
      onPlay={() => {
        controller.togglePlaying();
      }}
      onFrame={(next) => {
        controller.setFrame(next);
      }}
    />
  );
}

function Unknown() {
  const name = useStore((s) => s.lapse.scenario);
  return (
    <StatePanel kind="empty" title="There is no scenario of this name">
      <p>
        The address asks for <code>{name}</code>, which is not among the recorded scenarios. Choose one from
        the list above.
      </p>
    </StatePanel>
  );
}

export default function LapseView() {
  const resource = useStore(shownResource);
  const unknown = useStore(isUnknownScenario);
  const scenario = readyData(resource);
  return (
    <>
      <section className="section section--1 view view--lapse" aria-labelledby="view-title">
        <div className="site-wrap">
          <ViewHead title={scenario?.title ?? "Time-lapse"} lead={scenario?.description}>
            <ScenarioChoice />
          </ViewHead>
          {unknown ? (
            <Unknown />
          ) : (
            <ResourceGate resource={resource} what="scenario">
              {(data) => <Player scenario={data} />}
            </ResourceGate>
          )}
        </div>
      </section>
      {scenario?.frames.length ? <Moment scenario={scenario} /> : null}
    </>
  );
}
