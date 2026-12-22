// Puts docs/BEGINNERS.md into the guide page, as the module "virtual:guide". The document is the only
// source of the guide. While it is not there, the module holds null and the page says so.
import { existsSync, readFileSync } from "node:fs";
import type { Plugin } from "vite";
import { parseMarkdown, type Block } from "./markdown.ts";

const MODULE = "virtual:guide";
const RESOLVED = `\0${MODULE}`;
const REPOSITORY = "https://github.com/shAsh-cy/tidewater";

/** A link to a file of the repository leads to the repository, and one inside the document stays on the page. */
export function resolveLink(href: string): string {
  if (/^(#|[a-z]+:)/.test(href)) return href;
  return new URL(href, `${REPOSITORY}/blob/main/docs/`).href;
}

export function readGuide(file: string): readonly Block[] | null {
  return existsSync(file) ? parseMarkdown(readFileSync(file, "utf8"), resolveLink) : null;
}

export function guide(file: string): Plugin {
  return {
    name: "tidewater:guide",
    resolveId: (id) => (id === MODULE ? RESOLVED : null),
    load(id) {
      if (id !== RESOLVED) return null;
      if (existsSync(file)) this.addWatchFile(file);
      return `export default JSON.parse(${JSON.stringify(JSON.stringify(readGuide(file)))});`;
    },
  };
}
