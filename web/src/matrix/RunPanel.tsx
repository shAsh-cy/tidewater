// One run of the matrix: its result, the run step by step, and what an invariant found.
import type { ReactNode } from "react";
import { useController } from "../app/controller";
import { StatePanel } from "../design/StatePanel";
import { DataTable, type Column } from "../design/DataTable";
import { formatCount, orNotAvailable, plural } from "../format/format";
import { invariantLabel } from "../format/invariants";
import {
  groupSteps,
  rawOutput,
  rowDetail,
  snapshotNote,
  stepNumber,
  type StepGroup,
} from "../format/narrate";
import { faultName, notExercisedSentence, plainText, reasonClauses, shortPath } from "../format/prose";
import type { AffectedRow, Cell, Playback, Step, Violation } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { openCell, openPlayback, playbackStepIndex } from "../state/selectors";
import { useStore } from "../state/store";
import { Stepped } from "../story/Stepped";
import { explainingSteps } from "./explain";
import { StepPicture } from "./StepPicture";
import { findingStatusText, statusLabel } from "./status";

const rowColumns = (steps: readonly Step[]): readonly Column<AffectedRow>[] => [
  { key: "key", header: "Row key", rowHeader: true, cell: (r) => <code>{r.key}</code> },
  { key: "detail", header: "What the reader saw", cell: rowDetail },
  {
    key: "deleted",
    header: "Deleted at step",
    numeric: true,
    cell: (r) => orNotAvailable(stepNumber(steps, r.deleted_at_step), formatCount),
  },
  {
    key: "seen",
    header: "Seen at step",
    numeric: true,
    cell: (r) => orNotAvailable(stepNumber(steps, r.seen_at_step), formatCount),
  },
];

/** The files a violation names: short names first, the full paths folded behind them. */
function AffectedPaths({ paths }: { paths: readonly string[] }) {
  return (
    <>
      <h3>Affected files</h3>
      <ul className="paths">
        {paths.map((path) => (
          <li key={path}>
            <code>{shortPath(path)}</code>
          </li>
        ))}
      </ul>
      <details>
        <summary>Full paths</summary>
        <ul className="paths">
          {paths.map((path) => (
            <li key={path}>
              <code>{path}</code>
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

function ViolationDetails({ violation, steps }: { violation: Violation; steps: readonly Step[] }) {
  const at = stepNumber(steps, violation.step);
  const where =
    at === undefined ? "at a step this playback does not hold" : `at step ${at} of ${steps.length}`;
  return (
    <div className="run__violation">
      <StatePanel kind="error" title={`Invariant ${invariantLabel(violation.invariant)} violated ${where}`}>
        <p>{plainText(violation.summary)}</p>
        {violation.reader ? <p className="tw-muted">Observed by reader: {violation.reader}</p> : null}
      </StatePanel>
      {violation.rows.length > 0 ? (
        <DataTable
          caption="Affected rows"
          columns={rowColumns(steps)}
          rows={violation.rows}
          rowKey={(r) => `${r.key}/${r.detail}`}
        />
      ) : null}
      {violation.paths && violation.paths.length > 0 ? <AffectedPaths paths={violation.paths} /> : null}
    </div>
  );
}

/** What the playback is of: engine, tier, seed and the number of steps. */
function PlaybackMeta({ playback }: { playback: Playback }) {
  return (
    <p className="source">
      {playback.engine}
      {playback.engine_version ? ` ${playback.engine_version}` : ""}, {playback.tier} tier
      {playback.seed === undefined ? "" : `, seed ${playback.seed}`}, {formatCount(playback.steps.length)}{" "}
      steps
    </p>
  );
}

interface StepperProps {
  readonly steps: readonly Step[];
  /** Place of the step on screen in the list, counted from 0. */
  readonly position: number;
  readonly onSelect: (index: number) => void;
}

/** A slider over the steps and a button for the next one. A step is chosen by its place and reported by its index. */
function Stepper({ steps, position, onSelect }: StepperProps) {
  const go = (place: number) => {
    const step = steps[place];
    if (step) onSelect(step.index);
  };
  const last = position >= steps.length - 1;
  return (
    <div className="run__stepper">
      <button
        type="button"
        className="site-button"
        onClick={() => {
          go(last ? 0 : position + 1);
        }}
      >
        {last ? "Start again" : "Next step"}
      </button>
      <input
        type="range"
        aria-label="Step"
        min={1}
        max={steps.length}
        value={position + 1}
        aria-valuetext={`Step ${position + 1} of ${steps.length}`}
        onChange={(event) => {
          go(Number(event.currentTarget.value) - 1);
        }}
      />
      <span className="run__count">
        {position + 1} of {steps.length}
      </span>
    </div>
  );
}

/** The output of the tool behind a step, folded away. */
function RawOutput({ step }: { step: Step }) {
  const raw = rawOutput(step);
  if (raw === null) return null;
  return (
    <details className="run__raw" key={step.index}>
      <summary>Raw output of this step</summary>
      <pre>{raw}</pre>
    </details>
  );
}

/** A step of the list, or several that read the same. */
function sayGroup({ first, last, step, text }: StepGroup, explains: boolean): ReactNode {
  return (
    <>
      <b className="run__place">{first === last ? first + 1 : `${first + 1} to ${last + 1}`}</b> {text}
      {last > first ? ` (${last - first + 1} times)` : null}
      {explains && !step.violation ? <em> This explains the result.</em> : null}
    </>
  );
}

function Steps({ playback, cell, current }: { playback: Playback; cell: Cell | null; current: Step }) {
  const controller = useController();
  const { steps, violation } = playback;
  const position = steps.indexOf(current);
  const groups = groupSteps(steps);
  const explains = new Set(explainingSteps(playback, cell));
  const select = (index: number) => {
    controller.setPlaybackStep(index);
  };
  const note = snapshotNote(current);
  return (
    <Stepped
      steps={groups.map((group) => {
        const own = steps.slice(group.first, group.last + 1);
        return {
          key: group.step.index,
          say: sayGroup(
            group,
            own.some((s) => explains.has(s.index)),
          ),
        };
      })}
      current={groups.findIndex(({ first, last }) => position >= first && position <= last)}
      onStep={(place) => {
        select(groups[place]?.step.index ?? 0);
      }}
      picture={<StepPicture step={current} />}
      verdict={verdictAt(violation, current)}
      wrong={current.index === violation?.step}
    >
      <Stepper steps={steps} position={position} onSelect={select} />
      {note ? <p className="run__note">This step made {note} of the table.</p> : null}
      <RawOutput step={current} />
    </Stepped>
  );
}

function PlaybackBody({ playback, cell }: { playback: Playback; cell: Cell | null }) {
  const selected = useStore(playbackStepIndex);
  const { steps, violation } = playback;
  const current = steps.find((s) => s.index === selected) ?? steps[0];
  if (!current) {
    return (
      <StatePanel kind="empty" title="This playback has no steps">
        <p>The run recorded nothing for this engine and scenario.</p>
      </StatePanel>
    );
  }
  return (
    <>
      <Steps playback={playback} cell={cell} current={current} />
      {violation ? <ViolationDetails violation={violation} steps={steps} /> : null}
      <PlaybackMeta playback={playback} />
    </>
  );
}

/** What the checks found at a step. */
function verdictAt(violation: Violation | null | undefined, step: Step): string {
  if (!violation || step.index < violation.step) return "No invariant is violated.";
  return step.index === violation.step
    ? `The table is wrong: ${invariantLabel(violation.invariant)}.`
    : "The table was wrong before this step.";
}

/** The first clause of the recorded reason as the headline; the other clauses fold behind it. */
function Reason({ cell }: { cell: Cell }) {
  const reason = cell.reason;
  const clauses = reasonClauses(reason);
  // What did not occur is said once, as a sentence made from the words of the reason.
  const missing = cell.status === "not_exercised" && cell.missing && cell.missing.length > 0;
  const headline = missing ? notExercisedSentence(reason, cell.missing ?? []) : clauses.headline;
  const rest = clauses.rest;
  return (
    <>
      {headline}
      {rest.length > 0 ? (
        <details>
          <summary>The rest of the recorded reason</summary>
          <ul>
            {rest.map((clause) => (
              <li key={clause}>{clause}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}

/**
 * What a run without a violation means depends on the result of its cell: one whose subject did not
 * occur must not read like a pass.
 */
const CLEAN: Readonly<Partial<Record<Cell["status"], string>>> = {
  pass: "Every invariant held after every step.",
  not_exercised: "No invariant was violated, and the behaviour this scenario tests did not occur.",
};

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function CellSummary({ cell }: { cell: Cell }) {
  // A cell with a per-fault table counts runs there; the report does not say how seeds map to them.
  const seeds = cell.faults && cell.faults.length > 0 ? undefined : cell.seeds;
  return (
    <dl className="run__cell">
      <Field label="Result">
        <strong>{statusLabel(cell)}</strong>
        {CLEAN[cell.status] ? `. ${CLEAN[cell.status]}` : null}
      </Field>
      {cell.status === "observed" ? (
        <Field label="Why it is not a finding">
          An invariant was violated in a recorded run, and the violation did not repeat. A finding is a
          violation that repeats.
        </Field>
      ) : null}
      {cell.reason ? (
        <Field label="Recorded reason">
          <Reason cell={cell} />
        </Field>
      ) : null}
      {cell.finding_status ? (
        <Field label="Finding status">{findingStatusText(cell.finding_status)}</Field>
      ) : null}
      {seeds === undefined ? null : <Field label="Seeds explored">{plural(seeds, "seed")}</Field>}
      {cell.subject ? <Field label="What the scenario tests here">{cell.subject}</Field> : null}
    </dl>
  );
}

type Fault = NonNullable<Cell["faults"]>[number];

/** What the REST specification lets a client conclude from the answer a fault gives to a commit. */
const FAULT_MEANINGS: Readonly<Record<Fault["meaning"], string>> = {
  unknown: "the state of the commit is unknown",
  failure: "the commit failed",
};

function faultRuns(fault: Fault): string {
  if (!fault.fired) return "the fault did not fire";
  return fault.runs === undefined
    ? plural(fault.violated, "run")
    : `${formatCount(fault.violated)} of ${plural(fault.runs, "run")}`;
}

const FAULT_COLUMNS: readonly Column<Fault>[] = [
  {
    key: "fault",
    header: "Fault",
    rowHeader: true,
    cell: (f) => (
      <>
        {faultName(f.fault)} <code>{f.fault}</code>
      </>
    ),
  },
  {
    key: "meaning",
    header: "What a client may conclude",
    cell: (f) => FAULT_MEANINGS[f.meaning],
  },
  { key: "violated", header: "Runs with a violation", cell: faultRuns },
  {
    key: "invariant",
    header: "Invariant violated",
    cell: (f) => (f.invariant ? invariantLabel(f.invariant) : "none"),
  },
];

/** For a scenario that runs its faults one at a time: what each fault did on its own. */
function FaultTable({ faults }: { faults: readonly Fault[] }) {
  return (
    <DataTable
      caption="Each fault on its own, in separate runs"
      lead="The second column is what the REST specification lets a client conclude from the answer to its commit. A commit that the client may read as failed can in fact have been applied, so such a row can still show a violation."
      columns={FAULT_COLUMNS}
      rows={faults}
      rowKey={(f) => f.fault}
    />
  );
}

/** What the result is, and why. */
function RunBody({ cell }: { cell: Cell | null }) {
  const resource = useStore(openPlayback);
  if (resource === undefined && !cell?.playback) {
    return (
      <p>
        {cell
          ? "No playback was recorded for this run. The reason above is all the report holds for it."
          : "The matrix has no run of this name."}
      </p>
    );
  }
  return (
    <ResourceGate resource={resource} what="scenario playback">
      {(playback) => <PlaybackBody playback={playback} cell={cell} />}
    </ResourceGate>
  );
}

/** A run whose report is pending. The report withholds what happened, and the page says no more than that. */
function Withheld({ cell }: { cell: Cell }) {
  return (
    <p>
      <strong>{statusLabel(cell)}.</strong> The details follow when the report is made.
    </p>
  );
}

function Run({ cell }: { cell: Cell | null }) {
  return (
    <>
      {cell ? <CellSummary cell={cell} /> : null}
      <RunBody cell={cell} />
      {cell?.faults && cell.faults.length > 0 ? <FaultTable faults={cell.faults} /> : null}
    </>
  );
}

// A stable function, so React calls it once when the panel mounts and not on every render.
function bringIntoView(title: HTMLElement | null): void {
  if (!title) return;
  title.focus({ preventScroll: true });
  title.closest("section")?.scrollIntoView({ block: "start" });
}

interface RunPanelProps {
  readonly title: string;
  readonly onClose: () => void;
}

export function RunPanel({ title, onClose }: RunPanelProps) {
  const cell = useStore(openCell);
  return (
    <section className="section section--2 run" aria-labelledby="run-title">
      <div className="site-wrap">
        <header className="run__head">
          <h2 id="run-title" tabIndex={-1} ref={bringIntoView}>
            {title}
          </h2>
          <button type="button" className="site-button site-button--small" onClick={onClose}>
            Close
          </button>
        </header>
        {cell?.disclosure === "pending" ? <Withheld cell={cell} /> : <Run cell={cell} />}
      </div>
    </section>
  );
}
