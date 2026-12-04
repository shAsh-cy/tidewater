// Copies evidence/**/*.json into public/evidence so the static site serves it. No backend.
import { cp, mkdir, rm } from "node:fs/promises";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const src = fileURLToPath(new URL("../../evidence/", import.meta.url));
const dst = fileURLToPath(new URL("../public/evidence/", import.meta.url));
await rm(dst, { recursive: true, force: true });
await mkdir(dst, { recursive: true });
if (existsSync(src)) {
  await cp(src, dst, { recursive: true, filter: (p) => !p.endsWith(".jsonl.gz") && !p.endsWith(".md") });
}
