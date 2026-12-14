// View 2, the conformance matrix: scenarios by engines, each cell opening its playback.
import { useController } from "../app/controller";
import { playbackKey, readyData, type CellRef } from "../data/dataset";
import { Badge, DataTable, Lede, StatePanel, type Column } from "../design/components";
import { Icon } from "../design/icons";
import { WaveDivider } from "../design/water";
import { plural } from "../format/format";
import { sentences } from "../format/prose";
import type { Cell, Matrix, Playback, Tier } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { activeData, isUserReport } from "../state/selectors";
import { useStore } from "../state/store";
import { PlaybackPanel } from "./PlaybackPanel";
import {
  STATUS_ICONS,
  STATUS_INFO,
  STATUS_ORDER,
  StatusBadge,
  statusCounts,
  statusLabel,
  TIER_NOTES,
} from "./status";

type ScenarioRow = Matrix["scenarios"][number];

function CellButton({ cell, open, showTier }: { cell: Cell; open: boolean; showTier: boolean }) {
  const controller = useController();
  return (
    <button
      type="button"
      className={`matrix__cell matrix__cell--${cell.status}`}
      data-ripple=""
      aria-expanded={open}
      aria-label={`${cell.engine} on ${cell.scenario}, ${cell.tier} tier: ${statusLabel(cell)}. Show details.`}
      title={cell.reason}
      onClick={() => {
        controller.openCell(open ? null : cell);
      }}
    >
      <span className="matrix__what">
        <StatusBadge cell={cell} />
        {showTier ? <span className="matrix__tier">{cell.tier} tier</span> : null}
      </span>
      <span className="matrix__open">
        <Icon name="next" />
      </span>
    </button>
  );
}

function LegendBadge({ status }: { status: Cell["status"] }) {
  const icon = STATUS_ICONS[status];
  const info = STATUS_INFO[status];
  return icon ? (
    <Badge tone={info.tone} icon={icon}>
      {info.label}
    </Badge>
  ) : (
    <Badge tone={info.tone}>{info.label}</Badge>
  );
}

const HOW_TO_OPEN = "Every cell opens its recorded reason and, where one was kept, its playback.";

/** States the tier once for the whole table. Cells repeat it only in a row that mixes tiers. */
function TierNote({ matrix }: { matrix: Matrix }) {
  const tiers = [...new Set(matrix.cells.map((c) => c.tier))];
  const only: Tier | undefined = tiers.length === 1 ? tiers[0] : undefined;
  return (
    <p className="matrix__tiers">
      {only
        ? `${HOW_TO_OPEN} Every cell belongs to the ${only} tier: ${TIER_NOTES[only]}.`
        : `${HOW_TO_OPEN} Cells belong to two tiers, named in each row that mixes them. Model tier: ${TIER_NOTES.model}. Engine tier: ${TIER_NOTES.engine}.`}
    </p>
  );
}

type Engine = Matrix["engines"][number];

function ScenarioCell({ row }: { row: ScenarioRow }) {
  return (
    <>
      <span className="matrix__scenario">{row.name}</span>
      {row.description ? <span className="matrix__description">{row.description}</span> : null}
    </>
  );
}

/** The cells of one engine and scenario: one button each, or a note that there is none. */
function EngineCells({ matrix, engine, scenario }: { matrix: Matrix; engine: string; scenario: string }) {
  const open = useStore((s) => s.matrix.cell);
  const openKey = open ? playbackKey(open) : null;
  const inRow = matrix.cells.filter((c) => c.scenario === scenario);
  const cells = inRow.filter((c) => c.engine === engine);
  if (cells.length === 0) return <span className="tw-muted">no cell</span>;
  const mixesTiers = new Set(inRow.map((c) => c.tier)).size > 1;
  return cells.map((cell) => (
    <CellButton
      key={playbackKey(cell)}
      cell={cell}
      open={playbackKey(cell) === openKey}
      showTier={mixesTiers}
    />
  ));
}

function matrixColumns(matrix: Matrix): Column<ScenarioRow>[] {
  return [
    { key: "scenario", header: "Scenario", rowHeader: true, cell: (row) => <ScenarioCell row={row} /> },
    ...matrix.engines.map((engine) => ({
      key: engine.name,
      // A no-break space keeps the mark of a note on the line of the version.
      header: `${engine.name} ${engine.version}${engine.note ? "\u00a0*" : ""}`,
      cardLabel: engine.name,
      cell: (row: ScenarioRow) => <EngineCells matrix={matrix} engine={engine.name} scenario={row.name} />,
    })),
  ];
}

interface LegendItemsProps {
  readonly cells: Matrix["cells"];
  /** Each item also says what its status means. The short key above the cards leaves that out. */
  readonly withMeaning: boolean;
}

/** One item per status that occurs, in the fixed order, with the number of cells of that status. */
function LegendItems({ cells, withMeaning }: LegendItemsProps) {
  const counts = statusCounts(cells);
  return STATUS_ORDER.filter((status) => counts.has(status)).map((status) => (
    <li key={status} className={`matrix__legend-item matrix__legend-item--${status}`}>
      <LegendBadge status={status} />
      <span>
        {plural(counts.get(status) ?? 0, "cell")}
        {withMeaning ? `: ${STATUS_INFO[status].meaning}` : ""}
      </span>
    </li>
  ));
}

function EngineNotes({ engines }: { engines: readonly Engine[] }) {
  const noted = engines.filter((engine) => engine.note);
  if (noted.length === 0) return null;
  return (
    <section className="matrix__notes" aria-labelledby="matrix-notes-title">
      <WaveDivider />
      <h3 id="matrix-notes-title">* Notes on engines</h3>
      <dl>
        {noted.map((engine) => (
          <div key={engine.name}>
            <dt>
              {engine.name} {engine.version}
            </dt>
            <dd>
              {sentences(engine.note ?? "").map((sentence) => (
                <p key={sentence}>{sentence}</p>
              ))}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function MatrixTable({ matrix }: { matrix: Matrix }) {
  if (matrix.cells.length === 0 || matrix.engines.length === 0 || matrix.scenarios.length === 0) {
    return (
      <StatePanel kind="empty" title="The matrix has no cells">
        <p>The file is valid but lists no engine and scenario pair.</p>
        <p>
          Run <code>make report</code> after the scenarios have run, then rebuild the site.
        </p>
      </StatePanel>
    );
  }
  return (
    <>
      <ul className="matrix__key" aria-hidden="true">
        <LegendItems cells={matrix.cells} withMeaning={false} />
        <li>explained under the cards</li>
      </ul>
      <ul className="matrix__legend" aria-label="Cell results, with the number of cells of each">
        <LegendItems cells={matrix.cells} withMeaning />
      </ul>
      <TierNote matrix={matrix} />
      <p className="matrix__engines">
        Engines: {matrix.engines.map((e) => `${e.name} ${e.version}${e.note ? " *" : ""}`).join(", ")}.
      </p>
      <div className="matrix__table">
        <DataTable
          caption="Rows are scenarios, columns are engines. Choose a cell to open its detail."
          columns={matrixColumns(matrix)}
          rows={matrix.scenarios}
          rowKey={(row) => row.name}
        />
      </div>
      <EngineNotes engines={matrix.engines} />
    </>
  );
}

function PlaybackList({ playbacks }: { playbacks: readonly Playback[] }) {
  const controller = useController();
  return (
    <div className="matrix__playbacks">
      <p>Your report has no matrix, only playbacks. Choose one:</p>
      <ul>
        {playbacks.map((p) => (
          <li key={playbackKey(p)}>
            <button
              type="button"
              className="tw-button tw-button--default"
              onClick={() => {
                controller.openCell(p);
              }}
            >
              {p.scenario} on {p.engine} ({p.tier} tier)
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function OpenPlayback() {
  const cell: CellRef | null = useStore((s) => s.matrix.cell);
  // Keyed by cell, so opening another cell mounts a new panel and brings it into view again.
  return cell ? <PlaybackPanel key={playbackKey(cell)} cellRef={cell} /> : null;
}

export default function MatrixView() {
  const matrix = useStore((s) => activeData(s).matrix);
  const playbackResources = useStore((s) => activeData(s).playbacks);
  const user = useStore(isUserReport);
  const loose = Object.values(playbackResources).flatMap((r) => readyData(r) ?? []);
  const onlyPlaybacks = user && matrix.status !== "ready" && loose.length > 0;
  return (
    <section className="matrix" aria-labelledby="matrix-title">
      <h2 id="matrix-title">Conformance matrix</h2>
      <Lede short="One cell per engine and scenario. Where it ran, the harness checked the invariants after every step; a cell that did not run says why.">
        One cell per engine and scenario. Where the scenario ran, the harness checked the invariants after
        every step; a cell that did not run says why.
      </Lede>
      {onlyPlaybacks ? (
        <PlaybackList playbacks={loose} />
      ) : (
        <ResourceGate resource={matrix} what="conformance matrix">
          {(data) => <MatrixTable matrix={data} />}
        </ResourceGate>
      )}
      <OpenPlayback />
    </section>
  );
}
