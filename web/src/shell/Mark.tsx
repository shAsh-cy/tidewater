// The mark of the site: three wave lines, in the header and as the page icon. Original artwork.
/** The three wave lines of the mark, one under the other on a 32 px grid. Also drawn into the favicon. */
const MARK_LINES: readonly string[] = [9, 16, 23].map((y) => `M4 ${y}q3 -4.4 6 0t6 0t6 0t6 0`);

function Mark() {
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

const FAVICON_INK = "#eaf7ff";
const FAVICON_GROUND = "#0b4f8f";

/** The mark as an image address for the page icon: the same lines, on a deep-water tile. */
export function faviconHref(): string {
  const lines = MARK_LINES.map((d) => `<path d="${d}"/>`).join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="${FAVICON_GROUND}"/><g fill="none" stroke="${FAVICON_INK}" stroke-width="2.6" stroke-linecap="round">${lines}</g></svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}
