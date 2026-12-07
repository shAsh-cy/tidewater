// The component set: button, toggle, slider, tabs, table, tooltip, badge, and the state panel.
// Styling is in components.css; nothing here sets inline styles.
import { Fragment, useId, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";
import { Icon, type IconName } from "./icons";

function classes(...names: (string | false | undefined)[]): string {
  return names.filter(Boolean).join(" ");
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  readonly variant?: "default" | "primary" | "quiet";
  readonly icon?: IconName;
}

export function Button({ variant = "default", icon, children, className, ...rest }: ButtonProps) {
  return (
    <button type="button" {...rest} className={classes("tw-button", `tw-button--${variant}`, className)}>
      {icon ? <Icon name={icon} /> : null}
      {children ? <span>{children}</span> : null}
    </button>
  );
}

interface ToggleProps {
  readonly label: string;
  readonly checked: boolean;
  readonly onChange: (checked: boolean) => void;
  readonly icon?: IconName;
}

/** A two-state switch. The label names the state that is on when checked. */
export function Toggle({ label, checked, onChange, icon }: ToggleProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      className="tw-toggle"
      onClick={() => {
        onChange(!checked);
      }}
    >
      {icon ? <Icon name={icon} /> : null}
      <span>{label}</span>
      <span className="tw-toggle__track" aria-hidden="true">
        <span className="tw-toggle__thumb" />
      </span>
    </button>
  );
}

interface SliderProps {
  readonly label: string;
  readonly min: number;
  readonly max: number;
  readonly step?: number;
  readonly value: number;
  /** The value as the user should read it, with its unit. */
  readonly valueText: string;
  readonly onChange: (value: number) => void;
  readonly hideLabel?: boolean;
}

/** A labelled range input. Arrow keys step it, as with any native range. */
export function Slider({
  label,
  min,
  max,
  step = 1,
  value,
  valueText,
  onChange,
  hideLabel = false,
}: SliderProps) {
  const id = useId();
  return (
    <div className="tw-slider">
      <label htmlFor={id} className={classes("tw-slider__label", hideLabel && "tw-visually-hidden")}>
        {label}
      </label>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={valueText}
        onChange={(event) => {
          onChange(Number(event.currentTarget.value));
        }}
      />
      <output htmlFor={id} className="tw-slider__value">
        {valueText}
      </output>
    </div>
  );
}

export interface TabItem<T extends string> {
  readonly id: T;
  readonly label: string;
}

interface TabsProps<T extends string> {
  readonly label: string;
  readonly tabs: readonly TabItem<T>[];
  readonly selected: T;
  readonly onSelect: (id: T) => void;
  /** Prefix for tab ids; a panel uses tabId() and panelId() to point back at its tab. */
  readonly idPrefix: string;
  readonly size?: "md" | "sm";
}

export function tabId(prefix: string, id: string): string {
  return `${prefix}-tab-${id}`;
}

export function panelId(prefix: string, id: string): string {
  return `${prefix}-panel-${id}`;
}

const TAB_KEYS: Readonly<Record<string, (index: number, count: number) => number>> = {
  ArrowRight: (i, n) => (i + 1) % n,
  ArrowLeft: (i, n) => (i - 1 + n) % n,
  Home: () => 0,
  End: (_, n) => n - 1,
};

/** A tab list with arrow-key movement. Selection follows focus. */
export function Tabs<T extends string>({
  label,
  tabs,
  selected,
  onSelect,
  idPrefix,
  size = "md",
}: TabsProps<T>) {
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const move = TAB_KEYS[event.key];
    if (!move) return;
    event.preventDefault();
    const current = tabs.findIndex((t) => t.id === selected);
    const next = tabs[move(Math.max(0, current), tabs.length)];
    if (!next) return;
    onSelect(next.id);
    document.getElementById(tabId(idPrefix, next.id))?.focus();
  };
  return (
    <div
      role="tablist"
      aria-label={label}
      className={classes("tw-tabs", `tw-tabs--${size}`)}
      onKeyDown={onKeyDown}
    >
      {tabs.map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          id={tabId(idPrefix, tab.id)}
          aria-selected={tab.id === selected}
          aria-controls={panelId(idPrefix, tab.id)}
          tabIndex={tab.id === selected ? 0 : -1}
          className="tw-tabs__tab"
          onClick={() => {
            onSelect(tab.id);
          }}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

export type Tone = "good" | "warning" | "critical" | "neutral";

const TONE_ICONS: Readonly<Record<Tone, IconName>> = {
  good: "check",
  warning: "blocked",
  critical: "alert",
  neutral: "skipped",
};

/** A status label. The icon and the text carry the meaning; color only reinforces it. */
export function Badge({ tone, children, icon }: { tone: Tone; children: ReactNode; icon?: IconName }) {
  return (
    <span className={classes("tw-badge", `tw-badge--${tone}`)}>
      <Icon name={icon ?? TONE_ICONS[tone]} />
      <span>{children}</span>
    </span>
  );
}

/** Shows a short explanation on hover and on keyboard focus. */
export function Tooltip({ text, children }: { text: string; children: ReactNode }) {
  const id = useId();
  return (
    <span className="tw-tooltip">
      <span tabIndex={0} aria-describedby={id} className="tw-tooltip__anchor">
        {children}
      </span>
      <span role="tooltip" id={id} className="tw-tooltip__bubble">
        {text}
      </span>
    </span>
  );
}

export interface Column<R> {
  readonly key: string;
  readonly header: string;
  /** Shorter label for the stacked cards of narrow screens. Defaults to the header. */
  readonly cardLabel?: string;
  readonly numeric?: boolean;
  /** Marks the cell that names the row. It becomes the title of the card on narrow screens. */
  readonly rowHeader?: boolean;
  /**
   * Secondary column: on narrow screens it stays folded until the row's "All values" box is ticked.
   * A function decides per row, for a value that matters in some rows only.
   */
  readonly detail?: boolean | ((row: R) => boolean);
  readonly cell: (row: R) => ReactNode;
}

interface DataTableProps<R> {
  readonly caption: string;
  readonly columns: readonly Column<R>[];
  readonly rows: readonly R[];
  readonly rowKey: (row: R) => string;
  /** Text that belongs to one row and needs the full width: shown as a second line under the row. */
  readonly note?: (row: R) => ReactNode;
  /** A class for the row and for its note line, for a layout that treats kinds of rows apart. */
  readonly rowClass?: (row: R) => string;
}

function folded<R>(column: Column<R>, row: R): boolean {
  return typeof column.detail === "function" ? column.detail(row) : Boolean(column.detail);
}

/**
 * A table that stacks into one card per row on narrow screens. The row header is the card title,
 * every other cell repeats its column label, and detail columns fold behind a checkbox per card.
 */
export function DataTable<R>({ caption, columns, rows, rowKey, note, rowClass }: DataTableProps<R>) {
  const folds = columns.some((column) => column.detail);
  const captionId = useId();
  // The caption is a paragraph above the table, outside the box that scrolls sideways, so it wraps
  // to the width of the card whatever the width of the table. It still names the table.
  return (
    <div className="tw-table-wrap">
      <p className="tw-table__caption" id={captionId}>
        {caption}
      </p>
      <div className="tw-table__scroll">
        <table className="tw-table" aria-labelledby={captionId}>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column.key} scope="col" className={classes(column.numeric && "tw-table__num")}>
                  {column.header}
                </th>
              ))}
              {folds ? <td className="tw-table__more" /> : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const noted = note?.(row);
              const hasNote = noted !== undefined && noted !== null && noted !== false;
              const kind = rowClass?.(row);
              return (
                <Fragment key={rowKey(row)}>
                  <tr className={classes(hasNote && "tw-table__noted", kind)}>
                    {columns.map((column) =>
                      column.rowHeader ? (
                        <th key={column.key} scope="row">
                          <span className="tw-table__cell">{column.cell(row)}</span>
                        </th>
                      ) : (
                        <td
                          key={column.key}
                          data-label={column.cardLabel ?? column.header}
                          className={classes(
                            column.numeric && "tw-table__num",
                            folded(column, row) && "tw-table__detail",
                          )}
                        >
                          <span className="tw-table__cell">{column.cell(row)}</span>
                        </td>
                      ),
                    )}
                    {folds ? (
                      <td className="tw-table__more">
                        <label>
                          <input type="checkbox" />
                          <span>Show all values</span>
                        </label>
                      </td>
                    ) : null}
                  </tr>
                  {hasNote ? (
                    <tr className={classes("tw-table__note", kind)}>
                      <td colSpan={columns.length + (folds ? 1 : 0)}>{noted}</td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export type PanelKind = "loading" | "empty" | "error";

interface StatePanelProps {
  readonly kind: PanelKind;
  readonly title: string;
  readonly children?: ReactNode;
}

const PANEL_ICONS: Readonly<Record<PanelKind, IconName>> = {
  loading: "info",
  empty: "skipped",
  error: "alert",
};

/** The designed loading, empty and error states. Errors are announced. */
export function StatePanel({ kind, title, children }: StatePanelProps) {
  return (
    <div
      className={classes("tw-state", `tw-state--${kind}`)}
      role={kind === "error" ? "alert" : "status"}
      aria-busy={kind === "loading"}
    >
      <span className="tw-state__icon">
        <Icon name={PANEL_ICONS[kind]} />
      </span>
      <div>
        <p className="tw-state__title">{title}</p>
        {children ? <div className="tw-state__body">{children}</div> : null}
      </div>
    </div>
  );
}

/**
 * The introduction of a view. On a phone the short form is shown instead, so the data starts on
 * the first screen; exactly one of the two paragraphs is displayed at any width.
 */
export function Lede({ short, children }: { short: string; children: ReactNode }) {
  return (
    <>
      <p className="tw-lede tw-lede--full">{children}</p>
      <p className="tw-lede tw-lede--short">{short}</p>
    </>
  );
}
