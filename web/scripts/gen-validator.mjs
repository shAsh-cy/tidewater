// Precompiles one schema validator per document kind so the page needs no eval (strict Content
// Security Policy). Validating by kind gives a precise error path instead of a oneOf failure, and a
// module for each kind means that a view fetches only the rules of what it shows.
import { readFile } from "node:fs/promises";
import Ajv from "ajv";
import standaloneCode from "ajv/dist/standalone/index.js";
import { writeGenerated } from "./write.mjs";

const KINDS = {
  summary: "Summary",
  scenario: "Scenario",
  matrix: "Matrix",
  playback: "Playback",
  cost: "Cost",
  mutants: "Mutants",
  benchmarks: "Benchmarks",
  soak: "Soak",
  bundle: "Bundle",
};

const schemaUrl = new URL("../../src/tidewater/report/schema.json", import.meta.url);
const schema = JSON.parse(await readFile(schemaUrl, "utf8"));
const ajv = new Ajv({ code: { source: true, esm: true }, allErrors: false, strict: false });
ajv.addSchema(schema);
for (const [kind, definition] of Object.entries(KINDS)) {
  const validate = ajv.getSchema(`${schema.$id}#/definitions/${definition}`);
  const file = `../src/generated/validate-${kind}`;
  await writeGenerated(
    new URL(`${file}.js`, import.meta.url),
    `// Generated. Do not edit.\n${standaloneCode(ajv, validate)}\n`,
  );
  await writeGenerated(
    new URL(`${file}.d.ts`, import.meta.url),
    [
      "// Generated. Do not edit.",
      'import type { KindValidator } from "../data/parse";',
      "declare const validate: KindValidator;",
      "export default validate;",
      "",
    ].join("\n"),
  );
}
