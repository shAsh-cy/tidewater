// The table of runs: a row for each scenario, a column for each engine, and in each place the result
// as a square. The landing page shows it, and the explorer makes its squares open the run.
import { Icon, type IconName } from "../design/icons";
import type { Cell, Matrix } from "../generated/report";
import { STATUS_ICONS, STATUS_INFO, statusLabel } from "./status";

export type ShownCell = Pick<Cell, "engine" | "scenario" | "status" | "disclosure"> &
  Partial<Pick<Cell, "tier" | "invariant">>;

export interface ShownMatrix extends Pick<Matrix, "engines" | "scenarios"> {
  readonly cells: readonly ShownCell[];
}

/** What opens a run, and the run that is open. */
export interface Opener<C> {
  readonly isOpen: (cell: C) => boolean;
  readonly toggle: (cell: C) => void;
}

/** The icon of a tone, for the statuses without an icon of their own. */
const TONE_ICONS: Readonly<Record<string, IconName>> = {
  good: "check",
  warning: "blocked",
  critical: "alert",
  neutral: "skipped",
};

function statusIcon(status: Cell["status"]): IconName {
  return STATUS_ICONS[status] ?? TONE_ICONS[STATUS_INFO[status].tone] ?? "skipped";
}

export const squareClass = (status: Cell["status"]) => `square square--${STATUS_INFO[status].tone}`;

function Result({ cell, tier }: { cell: ShownCell; tier: boolean }) {
  // The invariant is in the detail. The square says only what kind of result it is.
  const label = statusLabel({ status: cell.status, ...(cell.disclosure && { disclosure: cell.disclosure }) });
  return (
    <>
      <Icon name={statusIcon(cell.status)} />
      <span className={cell.status === "pass" && !tier ? "tw-visually-hidden" : "square__word"}>
        {label}
        {tier && cell.tier ? `, ${cell.tier} tier` : ""}
      </span>
    </>
  );
}

interface SquareProps<C> {
  readonly cell: C;
  /** The row has runs of both tiers, so each square names its own. */
  readonly tier: boolean;
  readonly opener: Opener<C> | undefined;
}

function Square<C extends ShownCell>({ cell, tier, opener }: SquareProps<C>) {
  const result = <Result cell={cell} tier={tier} />;
  // The report of a pending result holds nothing to open.
  if (!opener || cell.disclosure === "pending")
    return <span className={squareClass(cell.status)}>{result}</span>;
  return (
    <button
      type="button"
      className={squareClass(cell.status)}
      aria-expanded={opener.isOpen(cell)}
      aria-label={`${cell.engine} on ${cell.scenario}, ${cell.tier ?? ""} tier: ${statusLabel(cell)}. Show the run.`}
      onClick={() => {
        opener.toggle(cell);
      }}
    >
      {result}
    </button>
  );
}

interface RunTableProps<C> {
  readonly matrix: Pick<Matrix, "engines" | "scenarios"> & { readonly cells: readonly C[] };
  readonly opener?: Opener<C>;
}

export function RunTable<C extends ShownCell>({ matrix, opener }: RunTableProps<C>) {
  const { engines, scenarios, cells } = matrix;
  return (
    <table className="runs">
      <thead>
        <tr>
          <th scope="col">Scenario</th>
          {engines.map(({ name }) => (
            <th key={name} scope="col">
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {scenarios.map((scenario) => {
          const row = cells.filter((cell) => cell.scenario === scenario.name);
          const mixed = new Set(row.map((cell) => cell.tier)).size > 1;
          return (
            <tr key={scenario.name}>
              <th scope="row">{scenario.title}</th>
              {engines.map(({ name }) => {
                const own = row.filter((cell) => cell.engine === name);
                return (
                  <td key={name}>
                    {own.map((cell) => (
                      <Square key={cell.tier ?? ""} cell={cell} tier={mixed} opener={opener} />
                    ))}
                    {own.length === 0 ? <span className={squareClass("not_run")}>No run</span> : null}
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** A square for a key, with the icon of the status. */
export function StatusSquare({ status }: { status: Cell["status"] }) {
  return (
    <span className={squareClass(status)} aria-hidden="true">
      <Icon name={statusIcon(status)} />
    </span>
  );
}
