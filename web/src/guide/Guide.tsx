// The guide for beginners, from docs/BEGINNERS.md. Each chapter is a section, a little deeper than
// the one before it.
import { Fragment, type ReactNode } from "react";
import type { Block, Inline } from "../../scripts/markdown";
import type { Theme } from "../design/tokens";
import { document as inRepository } from "../shell/links";
import { SiteFooter } from "../shell/SiteFooter";
import { SiteHeader } from "../shell/SiteHeader";
import type { UseStore } from "../state/external";

function Words({ words }: { words: readonly Inline[] }) {
  return words.map((word, i) => {
    if (typeof word === "string") return <Fragment key={i}>{word}</Fragment>;
    if (word.kind === "code") return <code key={i}>{word.text}</code>;
    const inside = <Words words={word.children} />;
    if (word.kind === "link")
      return (
        <a key={i} href={word.href}>
          {inside}
        </a>
      );
    return word.kind === "strong" ? <strong key={i}>{inside}</strong> : <em key={i}>{inside}</em>;
  });
}

type Of<K extends Block["kind"]> = Extract<Block, { kind: K }>;

function Table({ table: { head, rows } }: { table: Of<"table"> }) {
  return (
    <div className="guide__table" role="group" tabIndex={0} aria-label="Table">
      <table>
        <thead>
          <tr>
            {head.map((cell, i) => (
              <th key={i} scope="col">
                <Words words={cell} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, k) => (
                <td key={k}>
                  <Words words={cell} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function List({ list: { ordered, items } }: { list: Of<"list"> }) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag>
      {items.map((item, i) => (
        <li key={i}>
          <Blocks blocks={item} />
        </li>
      ))}
    </Tag>
  );
}

function Heading({ heading: { level, id, children } }: { heading: Of<"heading"> }) {
  const Tag = level <= 2 ? "h2" : level === 3 ? "h3" : "h4";
  return (
    <Tag id={id}>
      <Words words={children} />
    </Tag>
  );
}

function Piece({ block }: { block: Block }): ReactNode {
  switch (block.kind) {
    case "heading":
      return <Heading heading={block} />;
    case "text":
      return (
        <p>
          <Words words={block.children} />
        </p>
      );
    case "code":
      return (
        <pre tabIndex={0} className={block.language === "text" ? "guide__output" : undefined}>
          <code>{block.text}</code>
        </pre>
      );
    case "picture":
      return (
        <div className="guide__picture" role="group" tabIndex={0} aria-label="Picture">
          <img src={block.src} width={block.width} height={block.height} alt={block.words} loading="lazy" />
        </div>
      );
    case "list":
      return <List list={block} />;
    case "quote":
      return (
        <blockquote>
          <Blocks blocks={block.children} />
        </blockquote>
      );
    case "table":
      return <Table table={block} />;
  }
}

function Blocks({ blocks }: { blocks: readonly Block[] }) {
  return blocks.map((block, i) => <Piece key={i} block={block} />);
}

interface Chapter {
  readonly head: Of<"heading">;
  readonly blocks: readonly Block[];
}

/** The blocks before the first chapter, and the chapters. */
function chapters(blocks: readonly Block[]): { intro: readonly Block[]; all: readonly Chapter[] } {
  const starts = blocks.flatMap((block, i) => (block.kind === "heading" && block.level === 2 ? [i] : []));
  const all = starts.flatMap((start, k) => {
    const head = blocks[start];
    return head?.kind === "heading" ? [{ head, blocks: blocks.slice(start, starts[k + 1]) }] : [];
  });
  return { intro: blocks.slice(0, starts[0]), all };
}

const TITLE = "Guide for beginners";

function Intro({ intro, all }: ReturnType<typeof chapters>) {
  const [first, ...rest] = intro;
  const titled = first?.kind === "heading";
  return (
    <section className="section section--1 view">
      <div className="site-wrap guide__intro">
        <div className="guide__text">
          <h1>{titled ? <Words words={first.children} /> : TITLE}</h1>
          <Blocks blocks={titled ? rest : intro} />
        </div>
        {all.length > 1 ? (
          <nav className="guide__contents" aria-label="Contents">
            <ol>
              {all.map(({ head }) => (
                <li key={head.id}>
                  <a href={`#${head.id}`}>
                    <Words words={head.children} />
                  </a>
                </li>
              ))}
            </ol>
          </nav>
        ) : null}
      </div>
    </section>
  );
}

function Missing() {
  return (
    <section className="section section--1 view">
      <div className="site-wrap guide__text">
        <h1>{TITLE}</h1>
        <p>
          The guide is still being written. Until it is here, the{" "}
          <a href={inRepository("README.md")}>README</a> explains the project.
        </p>
      </div>
    </section>
  );
}

interface GuideProps {
  readonly blocks: readonly Block[] | null;
  readonly useStore: UseStore<{ readonly theme: Theme }>;
  readonly onToggleTheme: () => void;
}

export function Guide({ blocks, useStore, onToggleTheme }: GuideProps) {
  const theme = useStore((s) => s.theme);
  const read = blocks && chapters(blocks);
  return (
    <div className="page">
      <SiteHeader part="guide" theme={theme} onToggleTheme={onToggleTheme} />
      <main>
        {read ? <Intro {...read} /> : <Missing />}
        {read?.all.map(({ head, blocks: inside }, i) => {
          const depth = 1 + Math.round(((i + 1) / read.all.length) * 4);
          return (
            <section key={head.id} className={`section section--${depth} guide`} aria-labelledby={head.id}>
              <div className="site-wrap guide__text">
                <Blocks blocks={inside} />
              </div>
            </section>
          );
        })}
      </main>
      <SiteFooter />
    </div>
  );
}
