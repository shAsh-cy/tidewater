// Reads the part of Markdown that the documents of this repository use into a tree, for the build.
// The page renders the tree as elements, so nothing in a document can become markup of its own.

export type Inline =
  | string
  | { readonly kind: "code"; readonly text: string }
  | { readonly kind: "strong" | "em"; readonly children: readonly Inline[] }
  | { readonly kind: "link"; readonly href: string; readonly children: readonly Inline[] };

export type Item = readonly Block[];

export type Block =
  | {
      readonly kind: "heading";
      readonly level: number;
      readonly id: string;
      readonly children: readonly Inline[];
    }
  | { readonly kind: "text"; readonly children: readonly Inline[] }
  /** The language is the word after the fence. */
  | { readonly kind: "code"; readonly text: string; readonly language: string }
  | ({ readonly kind: "picture"; readonly words: string } & Picture)
  | { readonly kind: "list"; readonly ordered: boolean; readonly items: readonly Item[] }
  | { readonly kind: "quote"; readonly children: readonly Block[] }
  | {
      readonly kind: "table";
      readonly head: readonly (readonly Inline[])[];
      readonly rows: readonly (readonly (readonly Inline[])[])[];
    };

export interface Picture {
  readonly src: string;
  readonly width: number;
  readonly height: number;
}

/** Turns what a document points at into what works on the site. */
export interface Resolve {
  readonly link: (href: string) => string;
  readonly picture: (href: string) => Picture;
}

const INLINE = /`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)|\*([^*\s][^*]*)\*|\b_([^_]+)_\b/g;

export function parseInline(text: string, resolve: Resolve): readonly Inline[] {
  const out: Inline[] = [];
  let from = 0;
  for (const match of text.matchAll(INLINE)) {
    if (match.index > from) out.push(text.slice(from, match.index));
    from = match.index + match[0].length;
    const [, code, strong, label, href, star, line] = match;
    if (code !== undefined) out.push({ kind: "code", text: code });
    else if (strong !== undefined) out.push({ kind: "strong", children: parseInline(strong, resolve) });
    else if (label !== undefined && href !== undefined)
      out.push({ kind: "link", href: resolve.link(href), children: parseInline(label, resolve) });
    else out.push({ kind: "em", children: parseInline(star ?? line ?? "", resolve) });
  }
  if (from < text.length) out.push(text.slice(from));
  return out;
}

/** The text of a heading as the end of an address, by the rule of GitHub. */
export function slug(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .trim()
    .replace(/\s/g, "-");
}

const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const FENCE = /^\s*```(\S*)/;
const PICTURE = /^!\[([^\]]+)\]\(([^)\s]+)\)\s*$/;
const COMMENT = /^\s*<!--/;
const HEADING = /^(#{1,6})\s+(.*?)\s*#*$/;
const RULE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split(/(?<!\\)\|/)
    .map((cell) => cell.trim().replaceAll("\\|", "|"));

class Reader {
  readonly #lines: readonly string[];
  readonly #resolve: Resolve;
  #at = 0;

  constructor(lines: readonly string[], resolve: Resolve) {
    this.#lines = lines;
    this.#resolve = resolve;
  }

  get #line(): string | undefined {
    return this.#lines[this.#at];
  }

  /** Takes lines as long as they fit. */
  #take(fits: (line: string) => boolean): string[] {
    const from = this.#at;
    while (this.#line !== undefined && fits(this.#line)) this.#at += 1;
    return this.#lines.slice(from, this.#at);
  }

  #inline(text: string): readonly Inline[] {
    return parseInline(text, this.#resolve);
  }

  read(): readonly Block[] {
    const blocks: Block[] = [];
    while (this.#line !== undefined) {
      const line = this.#line;
      if (line.trim() === "") this.#at += 1;
      else if (COMMENT.test(line)) this.#comment();
      else blocks.push(this.#block(line));
    }
    return blocks;
  }

  #comment(): void {
    this.#take((line) => !line.includes("-->"));
    this.#at += 1;
  }

  #block(line: string): Block {
    const [, words, picture] = PICTURE.exec(line) ?? [];
    if (words !== undefined && picture !== undefined) {
      this.#at += 1;
      return { kind: "picture", words, ...this.#resolve.picture(picture) };
    }
    const heading = HEADING.exec(line);
    if (heading) {
      this.#at += 1;
      const text = heading[2] ?? "";
      const id = slug(text.replace(/\]\([^)]*\)/g, "]"));
      return { kind: "heading", level: heading[1]?.length ?? 1, id, children: this.#inline(text) };
    }
    if (FENCE.test(line)) return this.#fence(line);
    if (ITEM.test(line)) return this.#list(line);
    if (line.startsWith(">")) {
      const inside = this.#take((l) => l.startsWith(">")).map((l) => l.replace(/^>\s?/, ""));
      return { kind: "quote", children: new Reader(inside, this.#resolve).read() };
    }
    if (line.includes("|") && RULE.test(this.#lines[this.#at + 1] ?? "")) return this.#table();
    return this.#text();
  }

  #fence(line: string): Block {
    this.#at += 1;
    const inside = this.#take((l) => !FENCE.test(l));
    this.#at += 1;
    return { kind: "code", text: inside.join("\n"), language: FENCE.exec(line)?.[1] ?? "" };
  }

  #table(): Block {
    const [head = "", , ...rows] = this.#take((line) => line.includes("|"));
    const read = (line: string) => cells(line).map((cell) => this.#inline(cell));
    return { kind: "table", head: read(head), rows: rows.map(read) };
  }

  #text(): Block {
    const first = this.#at;
    const lines = this.#take(
      (line) =>
        this.#at === first ||
        (line.trim() !== "" &&
          ![HEADING, FENCE, ITEM, PICTURE, COMMENT].some((start) => start.test(line)) &&
          !line.startsWith(">")),
    );
    return { kind: "text", children: this.#inline(lines.map((line) => line.trim()).join(" ")) };
  }

  /** The items at the depth of the first one. What stands deeper belongs to the item above it. */
  #list(line: string): Block {
    const depth = ITEM.exec(line)?.[1]?.length ?? 0;
    const items: Item[] = [];
    for (;;) {
      const item = ITEM.exec(this.#line ?? "");
      if (item?.[1]?.length !== depth) break;
      this.#at += 1;
      const inside = depth + (item[2]?.length ?? 1) + 1;
      const more = this.#take(
        (l) => l.trim() !== "" && (ITEM.exec(l)?.[1]?.length ?? inside) > depth && !HEADING.test(l),
      );
      const lines = [
        item[3] ?? "",
        ...more.map((l) => ((/^\s*/.exec(l)?.[0].length ?? 0) >= inside ? l.slice(inside) : l.trim())),
      ];
      items.push(new Reader(lines, this.#resolve).read());
      const next = this.#lines.slice(this.#at).findIndex((l) => l.trim() !== "");
      // An empty line between two items does not end the list.
      if (next > 0 && ITEM.exec(this.#lines[this.#at + next] ?? "")?.[1]?.length === depth) this.#at += next;
    }
    return { kind: "list", ordered: /\d/.test(ITEM.exec(line)?.[2] ?? ""), items };
  }
}

export function parseMarkdown(text: string, resolve: Resolve): readonly Block[] {
  return new Reader(text.split(/\r?\n/), resolve).read();
}
