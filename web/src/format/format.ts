// The one module for number formatting. Every number shown in the UI goes through here.

const integer = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const oneDecimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const twoDecimals = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const cents = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const significant = new Intl.NumberFormat("en-US", {
  minimumSignificantDigits: 2,
  maximumSignificantDigits: 2,
});

export const NOT_AVAILABLE = "n/a";

/** Bytes in a mebibyte, and milliseconds in a day. */
export const MIB = 1024 * 1024;
export const MS_PER_DAY = 86_400_000;

/** A share of a length as a CSS percentage, for geometry drawn without a viewBox. */
export function cssPercent(share: number): string {
  return `${(share * 100).toFixed(2)}%`;
}

export function formatCount(value: number): string {
  return integer.format(value);
}

/** Always two decimals, for numbers shown side by side that must not differ in precision. */
export function formatFixed(value: number): string {
  return cents.format(value);
}

export function formatDecimal(value: number): string {
  return Math.abs(value) >= 100 ? integer.format(value) : twoDecimals.format(value);
}

const BYTE_UNITS = ["B", "KiB", "MiB", "GiB", "TiB"] as const;

/** Binary units, since Iceberg target sizes are powers of two. */
export function formatBytes(bytes: number): string {
  let value = bytes;
  let unit = 0;
  while (Math.abs(value) >= 1024 && unit < BYTE_UNITS.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const text = unit === 0 || Math.abs(value) >= 100 ? integer.format(value) : oneDecimal.format(value);
  return `${text} ${BYTE_UNITS[unit] ?? "B"}`;
}

/**
 * Dollars at one precision rule everywhere: cents from one dollar up ("$4.50"), and exactly two
 * significant digits below it ("$0.36", "$0.00040"), so request costs do not round to zero.
 */
export function formatDollars(dollars: number): string {
  if (dollars === 0) return "$0";
  const sign = dollars < 0 ? "-" : "";
  const abs = Math.abs(dollars);
  // From 0.995 up the value rounds to a dollar or more, so it is shown in cents.
  if (abs >= 0.995) return `${sign}$${cents.format(abs)}`;
  if (abs < 0.000001) return `${sign}$${abs.toExponential(1)}`;
  return `${sign}$${significant.format(abs).replace(/,/g, "")}`;
}

const DURATION_UNITS: readonly (readonly [string, number])[] = [
  ["d", MS_PER_DAY],
  ["h", 3_600_000],
  ["min", 60_000],
  ["s", 1000],
];

/** Durations as at most two units, for example "2 d 1 h" or "30 s". */
export function formatDuration(ms: number): string {
  if (ms === 0) return "0 s";
  if (ms < 1000) return `${integer.format(ms)} ms`;
  const parts: string[] = [];
  let rest = ms;
  for (const [unit, size] of DURATION_UNITS) {
    const n = Math.floor(rest / size);
    if (n > 0 && parts.length < 2) parts.push(`${n} ${unit}`);
    rest -= n * size;
  }
  return parts.join(" ");
}

export function formatPercent(fraction: number): string {
  return `${oneDecimal.format(fraction * 100)}%`;
}

/**
 * Prediction error in percent, as the report defines it for its medians (meter/cost.py):
 * 100 * (predicted - measured) / measured. Positive when the model predicted more than was
 * measured. Null when nothing was measured and something was predicted.
 */
export function predictionError(predicted: number, measured: number): number | null {
  if (measured === 0) return predicted === 0 ? 0 : null;
  return (100 * (predicted - measured)) / measured;
}

export function formatPredictionError(predicted: number, measured: number): string {
  const pct = predictionError(predicted, measured);
  if (pct === null) return NOT_AVAILABLE;
  return `${pct > 0 ? "+" : ""}${oneDecimal.format(pct)}%`;
}

export function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${formatCount(count)} ${count === 1 ? singular : pluralForm}`;
}

/** "1st", "2nd", "3rd", "4th", "11th", "22nd": the place of a whole number in a sequence. */
export function ordinal(value: number): string {
  const tens = value % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : (["th", "st", "nd", "rd"][value % 10] ?? "th");
  return `${formatCount(value)}${suffix}`;
}

export function orNotAvailable(value: number | null | undefined, format: (v: number) => string): string {
  return value === null || value === undefined ? NOT_AVAILABLE : format(value);
}
