// Puts docs/BEGINNERS.md into the guide page, as the module "virtual:guide". The document is the only
// source of the guide. While it is not there, the module holds null and the page says so.
import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import type { Plugin } from "vite";
import { parseMarkdown, type Block, type Picture } from "./markdown.ts";

const MODULE = "virtual:guide";
const RESOLVED = `\0${MODULE}`;
const REPOSITORY = "https://github.com/shAsh-cy/tidewater";

/** A link to a file of the repository leads to the repository, and one inside the document stays on the page. */
export function resolveLink(href: string): string {
  if (/^(#|[a-z]+:)/.test(href)) return href;
  return new URL(href, `${REPOSITORY}/blob/main/docs/`).href;
}

/** The pictures keep their place beside the document, seen from the page one folder down. */
function readPicture(file: string, href: string): Picture {
  const box = /viewBox="0 0 (\d+) (\d+)"/.exec(readFileSync(resolve(dirname(file), href), "utf8"));
  if (!box) throw new Error(`${href} has no viewBox to take its size from`);
  return { src: `../${href}`, width: Number(box[1]), height: Number(box[2]) };
}

export function readGuide(file: string): readonly Block[] | null {
  if (!existsSync(file)) return null;
  return parseMarkdown(readFileSync(file, "utf8"), {
    link: resolveLink,
    picture: (href) => readPicture(file, href),
  });
}

/** The pictures of the document by their place on the site. */
function pictures(file: string): ReadonlyMap<string, string> {
  const blocks = readGuide(file) ?? [];
  return new Map(
    blocks.flatMap((block) => {
      if (block.kind !== "picture") return [];
      const place = block.src.replace("../", "");
      return [[place, resolve(dirname(file), place)] as const];
    }),
  );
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
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const picture = pictures(file).get(request.url?.slice(1) ?? "");
        if (picture === undefined) next();
        else response.setHeader("Content-Type", "image/svg+xml").end(readFileSync(picture));
      });
    },
    generateBundle() {
      for (const [fileName, path] of pictures(file))
        this.emitFile({ type: "asset", fileName, source: readFileSync(path) });
    },
  };
}
