// Precompiles the schema validator so the page needs no eval (strict Content Security Policy).
import { mkdir, readFile, writeFile } from "node:fs/promises";
import Ajv from "ajv";
import standaloneCode from "ajv/dist/standalone/index.js";

const schemaUrl = new URL("../../src/tidewater/report/schema.json", import.meta.url);
const schema = JSON.parse(await readFile(schemaUrl, "utf8"));
const ajv = new Ajv({ code: { source: true, esm: true }, allErrors: false, strict: false });
const validate = ajv.compile(schema);
const code = standaloneCode(ajv, validate);
await mkdir(new URL("../src/generated/", import.meta.url), { recursive: true });
await writeFile(
  new URL("../src/generated/validate.js", import.meta.url),
  `// Generated. Do not edit.\n${code}\n`,
);
await writeFile(
  new URL("../src/generated/validate.d.ts", import.meta.url),
  [
    "// Generated. Do not edit.",
    'import type { TidewaterDocument } from "./report";',
    "export interface ValidationError { instancePath: string; message?: string }",
    "declare const validate: {",
    "  (data: unknown): data is TidewaterDocument;",
    "  errors?: ValidationError[] | null;",
    "};",
    "export default validate;",
    "",
  ].join("\n"),
);
