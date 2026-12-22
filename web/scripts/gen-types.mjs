// Generates TypeScript types from the report JSON Schema. Never edit the output by hand.
import { readFile } from "node:fs/promises";
import { compile } from "json-schema-to-typescript";
import { writeGenerated } from "./write.mjs";

const schemaUrl = new URL("../../src/tidewater/report/schema.json", import.meta.url);
const outUrl = new URL("../src/generated/report.d.ts", import.meta.url);
const schema = JSON.parse(await readFile(schemaUrl, "utf8"));
const banner =
  "/* Generated from src/tidewater/report/schema.json by web/scripts/gen-types.mjs. Do not edit. */";
const ts = await compile(schema, "TidewaterDocument", { bannerComment: banner, additionalProperties: false });
await writeGenerated(outUrl, ts);
