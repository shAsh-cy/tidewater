// Small stroke icons drawn on a 16 px grid. Decorative: the text next to an icon carries the meaning.

export type IconName =
  | "check"
  | "alert"
  | "blocked"
  | "skipped"
  | "play"
  | "pause"
  | "previous"
  | "next"
  | "sun"
  | "moon"
  | "file"
  | "back"
  | "info"
  | "partial"
  | "observed"
  | "empty";

const PATHS: Readonly<Record<IconName, string>> = {
  check: "M3 8.5l3.2 3.2L13 4.8",
  alert: "M8 2.2L14.5 13.5h-13zM8 6.5v3.2M8 11.6v.2",
  blocked: "M8 2a6 6 0 100 12A6 6 0 008 2zM3.8 3.8l8.4 8.4",
  skipped: "M8 2a6 6 0 100 12A6 6 0 008 2zM5 8h6",
  play: "M5 3l8 5-8 5z",
  pause: "M5 3v10M11 3v10",
  previous: "M10 3L5 8l5 5",
  next: "M6 3l5 5-5 5",
  sun: "M8 5a3 3 0 100 6 3 3 0 000-6zM8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.4 1.4M11.6 11.6L13 13M3 13l1.4-1.4M11.6 4.4L13 3",
  moon: "M13 9.5A5.5 5.5 0 016.5 3 5.5 5.5 0 1013 9.5z",
  file: "M4 1.5h5l3 3v10H4zM9 1.5v3h3",
  back: "M7 3L2 8l5 5M2 8h12",
  info: "M8 2a6 6 0 100 12A6 6 0 008 2zM8 7.2v4M8 4.8v.2",
  partial: "M8 2a6 6 0 100 12A6 6 0 008 2zM8 2v12M10.5 2.6v10.8M12.8 4.4v7.2",
  // An eye: seen once, not shown again.
  observed:
    "M1.5 8S4 3.8 8 3.8 14.5 8 14.5 8 12 12.2 8 12.2 1.5 8 1.5 8zM8 6.2a1.8 1.8 0 100 3.6 1.8 1.8 0 000-3.6z",
  // A ring with nothing in it: runs that finished and had nothing to do.
  empty: "M8 2a6 6 0 100 12A6 6 0 008 2z",
};

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="tw-icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} />
    </svg>
  );
}
