// The water motifs of the theme: the mark, the wave line, the tide gauge, the still-water
// illustration, the loading shimmer and the backdrop. Original artwork, drawn as inline SVG.
// None of them carries data except the gauge, whose level is exact and whose value is also text.
// Styling and motion are in components.css; nothing here sets an inline style.
import type { ReactNode } from "react";

/**
 * One wave line as path data: a sine of the given wavelength and amplitude around the middle
 * line, shifted left by the phase (a share of one wavelength, 0 to 1), long enough to cover the
 * width with one wavelength to spare, so a drift of one wavelength repeats without a jump.
 */
export function wavePath(width: number, wavelength: number, amplitude: number, phase = 0, mid = 0): string {
  const half = wavelength / 2;
  const start = -wavelength * (((phase % 1) + 1) % 1);
  const arcs = Math.ceil((width + 2 * wavelength) / half);
  return `M${start} ${mid}q${half / 2} ${-2 * amplitude} ${half} 0${`t${half} 0`.repeat(arcs - 1)}`;
}

/** The three stacked wave lines of the mark, on a 32 px grid. Also drawn into the favicon. */
export const MARK_LINES: readonly string[] = [9, 16, 23].map(
  (y, i) => `M4 ${y}q3 ${i === 1 ? 4.4 : -4.4} 6 0t6 0t6 0t6 0`,
);

export function Mark() {
  return (
    <svg className="tw-mark" viewBox="0 0 32 32" width="28" height="28" aria-hidden="true" focusable="false">
      {MARK_LINES.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}

/** The mark and the name, for the page header. The name is the text of the heading it sits in. */
export function Wordmark() {
  return (
    <span className="tw-wordmark">
      <Mark />
      <span>Tidewater</span>
    </span>
  );
}

const FAVICON_INK = "#5fd3c0";
const FAVICON_GROUND = "#0d1b2a";

/** The mark as an image address for the page icon: the same lines, on a deep-water tile. */
export function faviconHref(): string {
  const lines = MARK_LINES.map((d) => `<path d="${d}"/>`).join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="${FAVICON_GROUND}"/><g fill="none" stroke="${FAVICON_INK}" stroke-width="2.6" stroke-linecap="round">${lines}</g></svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

interface WaveDividerProps {
  /** Drifts slowly when motion is allowed. Still otherwise. */
  readonly drift?: boolean;
  readonly className?: string;
}

/**
 * The one wave line of the theme, decorative, between sections and on the strip. It is a box cut
 * to a wave by a repeating mask (components.css), so the line is exactly as wide as the box.
 */
export function WaveDivider({ drift = false, className }: WaveDividerProps) {
  return (
    <span
      className={`tw-wave${drift ? " tw-wave--drift" : ""}${className ? ` ${className}` : ""}`}
      aria-hidden="true"
      {...(drift ? { "data-loop": "" } : {})}
    >
      <span className="tw-wave__line" />
    </span>
  );
}

const GLASS_WIDTH = 16;
const GLASS_HEIGHT = 40;

interface TideGaugeProps {
  /** The share shown as the water level, 0 to 1, or null when there is nothing to measure. */
  readonly fraction: number | null;
  readonly label: string;
  /** The value as text with its unit, for example "87.5%". */
  readonly value: string;
  /** What the value is a share of, in words. */
  readonly note: ReactNode;
  readonly className?: string;
}

/**
 * A fraction as a water level in a vertical glass. The level is drawn to scale from the bottom,
 * with a line at the surface. Nothing in it moves. Label, value and note are text beside the glass.
 */
export function TideGauge({ fraction, label, value, note, className }: TideGaugeProps) {
  const level = Math.min(1, Math.max(0, fraction ?? 0));
  const height = GLASS_HEIGHT * level;
  const surface = GLASS_HEIGHT - height;
  return (
    <div className={`tw-gauge${className ? ` ${className}` : ""}`}>
      <span className="tw-gauge__glass" aria-hidden="true">
        <svg viewBox={`0 0 ${GLASS_WIDTH} ${GLASS_HEIGHT}`} preserveAspectRatio="none" focusable="false">
          <rect className="tw-gauge__water" x="0" y={surface} width={GLASS_WIDTH} height={height} />
          {fraction === null ? null : (
            <line className="tw-gauge__surface" x1="0" x2={GLASS_WIDTH} y1={surface} y2={surface} />
          )}
        </svg>
      </span>
      <span className="tw-gauge__text">
        <span className="tw-gauge__label">{label}</span>
        <span className="tw-gauge__value">{value}</span>
        <span className="tw-gauge__note">{note}</span>
      </span>
    </div>
  );
}

/** Still water under a low sun: the picture of an empty state. Decorative. */
export function StillWater() {
  return (
    <svg className="tw-still" viewBox="0 0 96 56" width="96" height="56" aria-hidden="true" focusable="false">
      <path className="tw-still__sun" d="M34 30a14 14 0 0128 0z" />
      <path className="tw-still__horizon" d="M4 30h88" />
      <path className="tw-still__water" d="M22 37h52M32 43h32M40 49h16" />
    </svg>
  );
}

const SHIMMER_LINES: readonly number[] = [0, 1, 2];

/** Three calm wave lines that fade in turn, in place of content that is loading. Decorative. */
export function WaveShimmer() {
  return (
    <span className="tw-shimmer" aria-hidden="true" data-loop="">
      {SHIMMER_LINES.map((line) => (
        <WaveDivider key={line} className={`tw-shimmer__line--${line}`} />
      ))}
    </span>
  );
}

/** The one background shape: two layered waves along the bottom of the viewport. Static. */
export function Backdrop() {
  return (
    <svg
      className="tw-backdrop"
      viewBox="0 0 1440 120"
      preserveAspectRatio="none"
      aria-hidden="true"
      focusable="false"
    >
      <path d={`${wavePath(1440, 720, 14, 0.2, 40)}V120H-1440z`} />
      <path d={`${wavePath(1440, 480, 10, 0.6, 72)}V120H-1440z`} />
    </svg>
  );
}
