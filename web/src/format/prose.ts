// Turns text that a report carries (reasons, notes, decisions) into text a reader of the page can
// follow: counts with a proper plural, named references in place of repository paths, and no
// internal keys. The report text itself is never changed; the raw form stays in the report file.
import { formatCount } from "./format";

/** "3 file(s)" becomes "3 files" and "1 file(s)" becomes "1 file"; without a count, the plural. */
export function plainPlurals(text: string): string {
  return text
    .replace(/(\d[\d,]*)((?: [A-Za-z-]+){1,3}?)\(s\)/g, (_match, count: string, words: string) =>
      Number(count.replace(/,/g, "")) === 1 ? `${count}${words}` : `${count}${words}s`,
    )
    .replace(/([A-Za-z])\(s\)/g, "$1s");
}

const STATUS_WORDS: Readonly<Record<string, string>> = {
  not_exercised: "not exercised",
  not_run: "not run",
  not_applicable: "not applicable",
};

/**
 * Repository paths become names ("docs/adr/0043" reads "ADR 0043", a test file reads as the unit
 * test it is), status ids become words, and a fact key in brackets such as "(dangling:committed)"
 * is dropped, because the words before it already say what it stands for.
 */
export function plainReferences(text: string): string {
  return text
    .replace(/docs\/adr\/(\d{4})(?:-[\w-]+)?(?:\.md)?/g, "ADR $1")
    .replace(
      /tests\/(?:[\w-]+\/)*test_(\w+)\.py/g,
      (_match, name: string) => `the ${name.replace(/_/g, " ")} unit test`,
    )
    .replace(/\b(?:not_exercised|not_run|not_applicable)\b/g, (id) => STATUS_WORDS[id] ?? id)
    .replace(/ \([a-z]+(?:-[a-z]+)*:[a-z]+(?:-[a-z]+)*(?:[<>]=?\d+)?\)/g, "");
}

export function plainText(text: string): string {
  return plainPlurals(plainReferences(text));
}

/** The first clause of a reason, and the clauses after it. Reasons join their clauses with "; ". */
export function reasonClauses(reason: string): { headline: string; rest: readonly string[] } {
  const [headline = "", ...rest] = plainText(reason).split("; ");
  return { headline, rest };
}

/**
 * The words a reason gives for a fact key, for example "a dangling-delete removal committed a
 * snapshot" for "dangling:committed". The reason names each missing fact in words and puts the key
 * in brackets after them. Without that pattern the key itself is spelled out.
 */
export function factWords(reason: string, key: string): string {
  const at = reason.indexOf(` (${key})`);
  if (at < 0) return key.replace(/[:-]/g, " ");
  const before = reason.slice(0, at);
  const start = Math.max(
    ...["not seen: ", "), ", "; "].map((mark) => {
      const found = before.lastIndexOf(mark);
      return found < 0 ? 0 : found + mark.length;
    }),
  );
  return plainText(before.slice(start));
}

/** Sentences of a note, one per item, so a long note is not one block. */
export function sentences(text: string): readonly string[] {
  return plainText(text)
    .split(/(?<=[.;])\s+(?=[A-Za-z])/)
    .map((part) => `${part.charAt(0).toUpperCase()}${part.slice(1)}`.replace(/;$/, "."))
    .filter((part) => part !== "");
}

/** Integers of four or more digits in a label get digit grouping, as every other count has. */
export function groupDigits(text: string): string {
  return text.replace(/\b\d{4,}\b/g, (digits) => formatCount(Number(digits)));
}

/**
 * One sentence for a cell whose subject did not occur, built from the words the reason gives for
 * each missing fact: "No dangling-delete removal committed a snapshot, so what this scenario tests
 * did not happen."
 */
export function notExercisedSentence(reason: string, missing: readonly string[]): string {
  const parts = missing.map((key, place) => {
    const words = factWords(reason, key);
    const negated = /^an? /.test(words) ? words.replace(/^an? /, "no ") : `no case of: ${words}`;
    return place === 0 ? `${negated.charAt(0).toUpperCase()}${negated.slice(1)}` : negated;
  });
  return `${parts.join(", and ")}, so what this scenario tests did not happen.`;
}

/** What a fault key of the ambiguous-commit scenario stands for. */
export function faultName(key: string): string {
  const status = /^applied-(\d{3})$/.exec(key);
  if (status) return `commit applied, answered HTTP ${status[1] ?? ""}`;
  if (key === "applied-dropped") return "commit applied, connection dropped";
  return key.replace(/-/g, " ");
}

/** The last two segments of a path or URI: the partition directory and the file name. */
export function shortPath(path: string): string {
  return path
    .split("/")
    .filter((part) => part !== "")
    .slice(-2)
    .join("/");
}

/**
 * Keeps a last word of one or two characters on the line of the word before it, so a sentence
 * that ends in "<" or "x" does not leave that sign alone on a line.
 */
export function noWidow(text: string): string {
  return text.replace(/ (\S{1,2})$/, "\u00a0$1");
}
