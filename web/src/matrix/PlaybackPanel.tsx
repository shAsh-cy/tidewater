// The scenario playback for one matrix cell: lanes, a step scrubber, narration and affected rows.
import type { ReactNode } from "react";
import { useController } from "../app/controller";
import type { CellRef } from "../data/dataset";
import { Badge, Button, DataTable, Slider, StatePanel, type Column } from "../design/components";
import { formatCount, formatDuration, orNotAvailable, plural } from "../format/format";
import { invariantLabel } from "../format/invariants";
import {
  clockTicks,
  groupSteps,
  narrate,
  rawOutput,
  rowDetail,
  snapshotNote,
  stepNumber,
} from "../format/narrate";
import { faultName, notExercisedSentence, plainText, reasonClauses, shortPath } from "../format/prose";
import type { AffectedRow, Cell, Playback, Step, Violation } from "../generated/report";
import { ResourceGate } from "../shell/ResourceGate";
import { openCell, openPlayback, playbackStepIndex } from "../state/selectors";
import { useStore } from "../state/store";
import { explainingSteps } from "./explain";
import { Lanes } from "./Lanes";
import { findingStatusText, StatusBadge } from "./status";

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
    <div>
      <h4>Affected files</h4>
      <ul className="playback__paths">
        {paths.map((path) => (
          <li key={path}>
            <code>{shortPath(path)}</code>
          </li>
        ))}
      </ul>
      <details className="playback__more">
        <summary>Full paths</summary>
        <ul className="playback__paths playback__paths--full">
          {paths.map((path) => (
            <li key={path}>
              <code>{path}</code>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

function ViolationDetails({ violation, steps }: { violation: Violation; steps: readonly Step[] }) {
  const at = stepNumber(steps, violation.step);
  const where =
    at === undefined ? "at a step this playback does not hold" : `at step ${at} of ${steps.length}`;
  return (
    <div className="playback__violation">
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
    <p className="tw-muted">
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

/** Previous, a slider over the steps, next. A step is chosen by its place and reported by its index. */
function Stepper({ steps, position, onSelect }: StepperProps) {
  const go = (place: number) => {
    const step = steps[place];
    if (step) onSelect(step.index);
  };
  return (
    <div className="playback__stepper">
      <Button
        icon="previous"
        aria-label="Previous step"
        disabled={position === 0}
        onClick={() => {
          go(position - 1);
        }}
      />
      <Slider
        label="Step"
        min={1}
        max={steps.length}
        value={position + 1}
        valueText={`Step ${position + 1} of ${steps.length}`}
        onChange={(value) => {
          go(value - 1);
        }}
      />
      <Button
        icon="next"
        aria-label="Next step"
        disabled={position >= steps.length - 1}
        onClick={() => {
          go(position + 1);
        }}
      />
    </div>
  );
}

/** The sentence of the step on screen, the snapshot it produced, and its tool output folded away. */
function StepNarration({ step }: { step: Step }) {
  const snapshot = snapshotNote(step);
  const raw = rawOutput(step);
  return (
    <>
      <p className="playback__narration" aria-live="polite">
        {narrate(step)}
        {snapshot ? <span className="playback__note"> ({snapshot})</span> : null}
      </p>
      {raw === null ? null : (
        <details className="playback__raw" key={step.index}>
          <summary>Raw output of this step</summary>
          <pre>{raw}</pre>
        </details>
      )}
    </>
  );
}

/** A violation that did not repeat is said to be one, so that it is not read as a finding. */
function ObservedNote({ cell }: { cell: Cell }) {
  return (
    <p className="playback__observed">
      <strong>Observed, not a finding:</strong> an invariant was violated in this recorded run, and the
      violation did not repeat. A finding is a violation that repeats.
      {cell.reason ? ` The report gives the reason as: ${plainText(cell.reason)}` : ""}
    </p>
  );
}

type StepGroup = ReturnType<typeof groupSteps>[number];

interface LogRowProps {
  readonly group: StepGroup;
  /** The step on screen is one of the steps of this row. */
  readonly current: boolean;
  /** One of the steps of this row explains the status of the cell. */
  readonly explains: boolean;
  /** The row is a clock tick that a narrow screen leaves out. */
  readonly tick: boolean;
  readonly onSelect: (index: number) => void;
}

function LogRow({ group, current, explains, tick, onSelect }: LogRowProps) {
  const { first, last, step, text } = group;
  return (
    <li className={tick ? "playback__log-tick" : undefined}>
      <button
        type="button"
        className="playback__log-step"
        aria-current={current ? "step" : undefined}
        onClick={() => {
          onSelect(step.index);
        }}
      >
        <span className="playback__lane">
          <span className="playback__index">
            {first === last ? `Step ${first + 1}` : `Steps ${first + 1}-${last + 1}`}
          </span>{" "}
          {step.lane}
        </span>
        <span>
          {text}
          {last > first ? (
            <span className="playback__repeat"> ({last - first + 1} identical steps)</span>
          ) : null}
        </span>
        {step.violation ? <Badge tone="critical">violation</Badge> : null}
        {!step.violation && explains ? (
          <Badge tone="neutral" icon="info">
            explains the status
          </Badge>
        ) : null}
      </button>
    </li>
  );
}

interface StepLogProps {
  readonly playback: Playback;
  readonly cell: Cell | null;
  readonly position: number;
  readonly onSelect: (index: number) => void;
}

/** Every step as a list, with identical neighbors on one row and the clock ticks summed up once. */
function StepLog({ playback, cell, position, onSelect }: StepLogProps) {
  const steps = playback.steps;
  const explains = new Set(explainingSteps(playback, cell));
  const clock = clockTicks(steps);
  const manyTicks = clock.count > 1;
  return (
    <ol className="playback__log">
      {manyTicks ? (
        <li className="playback__log-clock">
          The harness advanced the clock {formatCount(clock.count)} times, by {formatDuration(clock.totalMs)}{" "}
          in total. On a narrow screen those steps are left out of this list; the lanes show each of them.
        </li>
      ) : null}
      {groupSteps(steps).map((group) => (
        <LogRow
          key={group.step.index}
          group={group}
          current={position >= group.first && position <= group.last}
          explains={steps.slice(group.first, group.last + 1).some((s) => explains.has(s.index))}
          tick={manyTicks && group.step.op === "advance-clock"}
          onSelect={onSelect}
        />
      ))}
    </ol>
  );
}

function PlaybackBody({ playback, cell }: { playback: Playback; cell: Cell | null }) {
  const controller = useController();
  const selected = useStore(playbackStepIndex);
  const steps = playback.steps;
  const position = Math.max(
    0,
    steps.findIndex((s) => s.index === selected),
  );
  const current = steps[position];
  if (!current) {
    return (
      <StatePanel kind="empty" title="This playback has no steps">
        <p>The run recorded nothing for this engine and scenario.</p>
      </StatePanel>
    );
  }
  const select = (index: number) => {
    controller.setPlaybackStep(index);
  };
  const violation = playback.violation;
  return (
    <>
      <PlaybackMeta playback={playback} />
      {violation ? null : <CleanRun status={cell?.status} />}
      <Lanes steps={steps} selected={current.index} onSelect={select} />
      <Stepper steps={steps} position={position} onSelect={select} />
      <StepNarration step={current} />
      {violation && cell?.status === "observed" ? <ObservedNote cell={cell} /> : null}
      {violation ? <ViolationDetails violation={violation} steps={steps} /> : null}
      <h4>All steps</h4>
      <StepLog playback={playback} cell={cell} position={position} onSelect={select} />
    </>
  );
}

/** The first clause of the recorded reason as the headline; the other clauses fold behind it. */
function Reason({ cell }: { cell: Cell }) {
  const reason = cell.reason;
  if (!reason) return "none recorded";
  const clauses = reasonClauses(reason);
  // What did not occur is said once, as a sentence made from the words of the reason.
  const missing = cell.status === "not_exercised" && cell.missing && cell.missing.length > 0;
  const headline = missing ? notExercisedSentence(reason, cell.missing ?? []) : clauses.headline;
  const rest = clauses.rest;
  return (
    <>
      {headline}
      {rest.length > 0 ? (
        <details className="playback__more">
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
 * What a playback without a violation means depends on the result of its cell. Only a pass gets
 * the mark of a pass: a cell whose subject did not occur must not look like one.
 */
function CleanRun({ status }: { status: Cell["status"] | undefined }) {
  if (status === "not_exercised") {
    return (
      <p className="playback__clean playback__clean--plain">
        No invariant was violated, and the behaviour this scenario tests did not occur.
      </p>
    );
  }
  if (status === undefined || status === "pass") {
    return (
      <p className="playback__clean">
        <Badge tone="good">No invariant was violated in this run</Badge>
      </p>
    );
  }
  return (
    <p className="playback__clean playback__clean--plain">No invariant was violated in this recorded run.</p>
  );
}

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
    <dl className="playback__cell">
      <div>
        <dt>Result</dt>
        <dd className={`playback__result playback__result--${cell.status}`}>
          <StatusBadge cell={cell} />
        </dd>
      </div>
      <div className="playback__reason">
        <dt>Reason</dt>
        <dd>
          <Reason cell={cell} />
        </dd>
      </div>
      {cell.invariant ? <Field label="Invariant">{invariantLabel(cell.invariant)}</Field> : null}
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
        {faultName(f.fault)} <code className="playback__key">{f.fault}</code>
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
      caption="Each fault on its own, in separate runs. The second column is what the REST specification lets a client conclude from the answer to its commit. A commit that the client may read as failed can in fact have been applied, so such a row can still show a violation."
      columns={FAULT_COLUMNS}
      rows={faults}
      rowKey={(f) => f.fault}
    />
  );
}

function NoPlayback({ cell }: { cell: Cell | null }) {
  return cell?.disclosure === "pending" ? (
    <StatePanel kind="empty" title="The details of this result are withheld">
      <p>They are published after the maintainers of the engine have the report.</p>
    </StatePanel>
  ) : (
    <StatePanel kind="empty" title="No playback was recorded for this cell">
      <p>The reason above is all the report holds for it.</p>
    </StatePanel>
  );
}

// A stable function, so React calls it once when the panel mounts and not on every render.
function bringIntoView(section: HTMLElement | null): void {
  if (!section) return;
  section.focus({ preventScroll: true });
  section.scrollIntoView({ block: "start" });
}

export function PlaybackPanel({ cellRef }: { cellRef: CellRef }) {
  const controller = useController();
  const cell = useStore(openCell);
  const resource = useStore(openPlayback);
  const hasPlayback = resource !== undefined || Boolean(cell?.playback);
  return (
    <section className="playback" aria-labelledby="playback-title" tabIndex={-1} ref={bringIntoView}>
      <header className="playback__head">
        <h3 id="playback-title">
          {cellRef.scenario} on {cellRef.engine}
        </h3>
        <Button
          variant="quiet"
          onClick={() => {
            controller.openCell(null);
          }}
        >
          {hasPlayback ? "Close playback" : "Close detail"}
        </Button>
      </header>
      {cell ? <CellSummary cell={cell} /> : null}
      {cell?.faults && cell.faults.length > 0 ? <FaultTable faults={cell.faults} /> : null}
      {hasPlayback ? (
        <ResourceGate resource={resource} what="scenario playback">
          {(playback) => <PlaybackBody playback={playback} cell={cell ?? null} />}
        </ResourceGate>
      ) : (
        <NoPlayback cell={cell} />
      )}
    </section>
  );
}
