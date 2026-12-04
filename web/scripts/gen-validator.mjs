// Precompiles one schema validator per document kind so the page needs no eval (strict Content
// Security Policy). Validating by kind gives a precise error path instead of a oneOf failure.
import { mkdir, readFile, writeFile } from "node:fs/promises";
import Ajv from "ajv";
import standaloneCode from "ajv/dist/standalone/index.js";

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
const refs = Object.fromEntries(
  Object.entries(KINDS).map(([kind, definition]) => [kind, `${schema.$id}#/definitions/${definition}`]),
);
const code = standaloneCode(ajv, refs);
await mkdir(new URL("../src/generated/", import.meta.url), { recursive: true });
await writeFile(
  new URL("../src/generated/validate.js", import.meta.url),
  `// Generated. Do not edit.\n${code}\n`,
);
await writeFile(
  new URL("../src/generated/validate.d.ts", import.meta.url),
  [
    "// Generated. Do not edit.",
    'import type * as R from "./report";',
    "export interface ValidationError { instancePath: string; message?: string }",
    "export interface Validator<T> {",
    "  (data: unknown): data is T;",
    "  errors?: ValidationError[] | null;",
    "}",
    ...Object.entries(KINDS).map(
      ([kind, definition]) => `export declare const ${kind}: Validator<R.${definition}>;`,
    ),
    "",
  ].join("\n"),
);
