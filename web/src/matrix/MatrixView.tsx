// The matrix of the explorer: every scenario on every engine, and one run of it opened step by step.
import { useController } from "../app/controller";
import { playbackKey, readyData, type CellRef } from "../data/dataset";
import { StatePanel } from "../design/StatePanel";
import { plural } from "../format/format";
import { sentences } from "../format/prose";
import type { Cell, Matrix, Playback, Tier } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { Section } from "../shell/Section";
import { ViewHead } from "../shell/ViewHead";
import { activeData, isUserReport } from "../state/selectors";
import { useStore } from "../state/store";
import { matrixReading } from "./counts";
import { RunPanel } from "./RunPanel";
import { RunTable, StatusSquare } from "./RunTable";
import { STATUS_INFO, STATUS_ORDER, statusCounts, TIER_NOTES } from "./status";

/** The square that opened a run is where the focus belongs when the run closes. */
function focusOpenSquare(): void {
  document.querySelector<HTMLElement>(".runs [aria-expanded='true']")?.focus();
}

function Runs({ matrix }: { matrix: Matrix }) {
  const controller = useController();
  const open = useStore((s) => s.matrix.cell);
  if (matrix.cells.length === 0 || matrix.engines.length === 0 || matrix.scenarios.length === 0) {
    return (
      <StatePanel kind="empty" title="The matrix has no cells">
        <p>The file is valid but lists no engine and scenario pair.</p>
      </StatePanel>
    );
  }
  const isOpen = (cell: Cell) => open !== null && playbackKey(cell) === playbackKey(open);
  return (
    <RunTable
      matrix={matrix}
      opener={{
        isOpen,
        toggle: (cell) => {
          controller.openCell(isOpen(cell) ? null : cell);
        },
      }}
    />
  );
}

/** What each result means, for the results that occur. */
function Results({ cells }: Pick<Matrix, "cells">) {
  const counts = statusCounts(cells);
  return (
    <ul className="results">
      {STATUS_ORDER.filter((status) => counts.has(status)).map((status) => (
        <li key={status}>
          <StatusSquare status={status} />
          <p>
            <strong>{STATUS_INFO[status].label}</strong>, {plural(counts.get(status) ?? 0, "run")}:{" "}
            {STATUS_INFO[status].meaning}.
          </p>
        </li>
      ))}
    </ul>
  );
}

function Engines({ engines }: Pick<Matrix, "engines">) {
  return (
    <dl className="engines">
      {engines.map(({ name, version, note }) => (
        <div key={name}>
          <dt>
            {name} {version}
          </dt>
          {note ? (
            <dd>
              {sentences(note.replace("this row", "this column")).map((sentence) => (
                <p key={sentence}>{sentence}</p>
              ))}
            </dd>
          ) : null}
        </div>
      ))}
    </dl>
  );
}

function Reading({ matrix }: { matrix: Matrix }) {
  const tiers = [...new Set<Tier>(matrix.cells.map((cell) => cell.tier))];
  if (matrix.cells.length === 0) return null;
  return (
    <Section
      id="reading"
      depth={3}
      title="How to read the results"
      lead="An engine is a program that maintains tables. After every step of a scenario the harness compares the table with its own record of every row."
    >
      <div className="reading">
        <Results cells={matrix.cells} />
        <Engines engines={matrix.engines} />
      </div>
      {tiers.map((tier) => (
        <p key={tier} className="source">
          The runs of the {tier} tier use {TIER_NOTES[tier]}.
        </p>
      ))}
    </Section>
  );
}

function PlaybackList({ playbacks }: { playbacks: readonly Playback[] }) {
  const controller = useController();
  return (
    <>
      <p>Your report has no matrix, only runs. Choose one:</p>
      <ul className="choices">
        {playbacks.map((p) => (
          <li key={playbackKey(p)}>
            <button
              type="button"
              className="site-button site-button--quiet"
              onClick={() => {
                controller.openCell(p);
              }}
            >
              {p.scenario} on {p.engine} ({p.tier} tier)
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function OpenRun({ matrix }: { matrix: Matrix | null }) {
  const controller = useController();
  const cell: CellRef | null = useStore((s) => s.matrix.cell);
  if (!cell) return null;
  const scenario = matrix?.scenarios.find(({ name }) => name === cell.scenario);
  // Keyed by run, so opening another one mounts a new panel and brings it into view again.
  return (
    <RunPanel
      key={playbackKey(cell)}
      title={`${scenario?.title ?? cell.scenario} on ${cell.engine}`}
      onClose={() => {
        focusOpenSquare();
        controller.openCell(null);
      }}
    />
  );
}

export default function MatrixView() {
  const resource = useStore((s) => activeData(s).matrix);
  const playbacks = useStore((s) => activeData(s).playbacks);
  const user = useStore(isUserReport);
  const matrix = readyData(resource);
  const loose = Object.values(playbacks).flatMap((r) => readyData(r) ?? []);
  return (
    <>
      <section className="section section--1 view" aria-labelledby="view-title">
        <div className="site-wrap">
          <ViewHead
            title="Every engine in every scenario"
            lead={matrix ? `${matrixReading(matrix)} Choose a square to open its run.` : null}
          />
          {user && !matrix && loose.length > 0 ? (
            <PlaybackList playbacks={loose} />
          ) : (
            <ResourceGate resource={resource} what="conformance matrix">
              {(data) => <Runs matrix={data} />}
            </ResourceGate>
          )}
        </div>
      </section>
      <OpenRun matrix={matrix} />
      {matrix ? <Reading matrix={matrix} /> : null}
    </>
  );
}
