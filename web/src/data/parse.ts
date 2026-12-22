// Parses and validates report text. Used for fetched evidence and for dropped files alike.
import { formatBytes, formatCount, MIB } from "../format/format";
import type { TidewaterDocument } from "../generated/report";

export interface ValidationIssue {
  instancePath: string;
  message?: string;
}

export interface KindValidator {
  (data: unknown): boolean;
  errors?: ValidationIssue[] | null;
}

export type DocumentKind = TidewaterDocument["kind"];

/** How to get the validator of each kind of document. */
export type Validators = Readonly<Record<DocumentKind, () => Promise<KindValidator>>>;

export type ParseResult =
  { readonly ok: true; readonly doc: TidewaterDocument } | { readonly ok: false; readonly reason: string };

export const SUPPORTED_SCHEMA_VERSION = "1.0";
export const MAX_REPORT_BYTES = 20 * MIB;
/** Longest array and most values a document may hold. A file inside the size cap can still carry
 * enough rows to freeze the tab that renders them; such a file is refused before validation. */
export const MAX_ARRAY_ITEMS = 100_000;
export const MAX_VALUES = 3_000_000;

/** Null when the value is inside both limits, or the reason it is not. Walks without recursion. */
export function sizeProblem(value: unknown): string | null {
  const pending: unknown[] = [value];
  let seen = 0;
  while (pending.length > 0) {
    const next = pending.pop();
    seen += 1;
    if (seen > MAX_VALUES) return `The file holds more than ${formatCount(MAX_VALUES)} values.`;
    if (Array.isArray(next)) {
      if (next.length > MAX_ARRAY_ITEMS) {
        return `The file holds a list of ${formatCount(next.length)} items; the limit is ${formatCount(MAX_ARRAY_ITEMS)}.`;
      }
      for (const item of next) pending.push(item);
    } else if (typeof next === "object" && next !== null) {
      for (const item of Object.values(next)) pending.push(item);
    }
  }
  return null;
}

function fail(reason: string): ParseResult {
  return { ok: false, reason };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isKind(kind: unknown, validators: Validators): kind is DocumentKind {
  return typeof kind === "string" && Object.hasOwn(validators, kind);
}

function schemaFailure(kind: DocumentKind, validator: KindValidator): ParseResult {
  const issue = validator.errors?.[0];
  const where = issue?.instancePath ? `at ${issue.instancePath}` : "at the top level";
  return fail(
    `The ${kind} document does not match the report schema ${where}: ${issue?.message ?? "invalid"}.`,
  );
}

export async function parseDocument(text: string, validators: Validators): Promise<ParseResult> {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (error) {
    return fail(`The file is not valid JSON (${error instanceof Error ? error.message : "parse error"}).`);
  }
  if (!isRecord(value)) return fail("The file is JSON but not a report document (expected an object).");
  const tooLarge = sizeProblem(value);
  if (tooLarge !== null) return fail(tooLarge);
  if (value.schema_version !== SUPPORTED_SCHEMA_VERSION) {
    return fail(
      `Unsupported report schema version ${JSON.stringify(value.schema_version ?? null)}; this page reads version ${SUPPORTED_SCHEMA_VERSION}.`,
    );
  }
  const kind = value.kind;
  if (!isKind(kind, validators)) {
    return fail(`Unknown document kind ${JSON.stringify(kind ?? null)}.`);
  }
  const validator = await validators[kind]();
  if (!validator(value)) return schemaFailure(kind, validator);
  // The validator for this kind accepted the value, so it has the generated type.
  return { ok: true, doc: value as unknown as TidewaterDocument };
}

/** The text of a report that is fetched. Reading stops at the limit: a server need not say the size. */
export function readReport(body: ReadableStream<Uint8Array<ArrayBuffer>>): Promise<string> {
  let size = 0;
  const counted = new TransformStream<Uint8Array<ArrayBuffer>, Uint8Array<ArrayBuffer>>({
    transform(chunk, passed) {
      size += chunk.byteLength;
      if (size > MAX_REPORT_BYTES)
        throw new Error(`it is over the limit of ${formatBytes(MAX_REPORT_BYTES)}`);
      passed.enqueue(chunk);
    },
  });
  return new Response(body.pipeThrough(counted)).text();
}

/** Minimal view of a File, so tests need no browser File. */
export interface ReportFile {
  readonly name: string;
  readonly size: number;
  text: () => Promise<string>;
}

/** Reads a dropped file with the size cap applied before any content is read. */
export async function parseReportFile(file: ReportFile, validators: Validators): Promise<ParseResult> {
  if (file.size > MAX_REPORT_BYTES) {
    return fail(`The file is ${formatBytes(file.size)}, over the limit of ${formatBytes(MAX_REPORT_BYTES)}.`);
  }
  return parseDocument(await file.text(), validators);
}
