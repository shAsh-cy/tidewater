// Writes a generated file by renaming, so that a run beside this one never reads half of it.
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

/** Creates or replaces the file. One that has the content already is left alone. */
export async function writeGenerated(url, content) {
  const wanted = Buffer.from(content);
  const existing = await readFile(url).catch(() => null);
  if (existing?.equals(wanted)) return;
  await mkdir(new URL("./", url), { recursive: true });
  const draft = `${fileURLToPath(url)}.${process.pid}.tmp`;
  await writeFile(draft, wanted);
  await rename(draft, url);
}
