// Copies evidence/**/*.json into public/evidence so the static site serves it. No backend.
import { existsSync } from "node:fs";
import { mkdir, readFile, readdir, rm } from "node:fs/promises";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { writeGenerated } from "./write.mjs";

const src = new URL("../../evidence/", import.meta.url);
const dst = new URL("../public/evidence/", import.meta.url);

async function filesUnder(directory) {
  if (!existsSync(directory)) return [];
  const entries = await readdir(directory, { recursive: true, withFileTypes: true });
  const root = fileURLToPath(directory);
  return entries.filter((e) => e.isFile()).map((e) => relative(root, join(e.parentPath, e.name)));
}

await mkdir(dst, { recursive: true });
const wanted = (await filesUnder(src)).filter((p) => !p.endsWith(".jsonl.gz") && !p.endsWith(".md"));
await Promise.all(wanted.map(async (p) => writeGenerated(new URL(p, dst), await readFile(new URL(p, src)))));
// Drafts of a run beside this one are not of the site, and are not removed under it.
const left = (await filesUnder(dst)).filter((p) => !wanted.includes(p) && !p.endsWith(".tmp"));
await Promise.all(left.map((p) => rm(new URL(p, dst), { force: true })));
