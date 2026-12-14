# 0110: One writer for published documents

Status: accepted

## Context

The reuse audit (`docs/reviews/final-reuse.md`, M2) found that evidence documents reached
their files through four pieces of code in two byte layouts. `report.documents.dump_json`
sorted keys and kept non-ASCII text. `cli/published.write_document` and inline copies of it
in `harness/engine_check.py` and `harness/mutants.py` wrote keys in insertion order with
ASCII escapes. Under `evidence/`, `benchmarks.json`, `cost.json`, `summary.json` and
`bundle.json` had sorted keys; `matrix.json`, `mutants.json`, `soak.json` and every file
under `scenarios/` and `playbacks/` did not. A diff of a regenerated document of the second
group was stable only while nobody reordered a dictionary literal in the builder. The UTC
timestamp of a document was formatted in two places as well.

## Decision

- `tidewater.report.documents.write_document(path, document, *, compact=False)` is the one
  way a published document reaches a file. It validates the document against the schema,
  serializes it with `dump_json` (sorted keys, one space of indentation or the compact form,
  non-ASCII text kept, a trailing newline) and writes it as UTF-8. An invalid document raises
  `UsageError` and no file is written.
- `tidewater.report.build.timestamp(now_ms)` is the one formatter of `generated_at`.
- `cli/published.py` is removed. `tidewater check --publish` and `tidewater soak --publish`
  call `write_document`; `report.build.build_bundle` writes the summary and the bundle with
  it.

This changes the bytes of `soak.json` and of every file under `scenarios/`: the keys are
now sorted, and a non-ASCII character is written as itself. The parsed content is the same.
The files under `evidence/` are regenerated once after this change.

## Rejected alternatives

- Keep insertion order and make the builders the rule. The order would then be defined by
  dictionary literals in five modules, which is what the audit found unstable.
- Write without validating, because the builders validate already. A writer that accepts any
  dictionary is the seam through which an unvalidated document was published once a new
  caller forgot the builder's check. Validating the largest published scenario document
  (`tidewater-merge-pressure.json`, 74 kB) took a median of 0.27 s over five runs (minimum
  0.09, maximum 0.28, at load average 33), once per published file.

## Consequences

- A regenerated document differs from the committed one only where its content differs.
- `harness/engine_check.py` (`matrix.json`, `playbacks/`) and `harness/mutants.py`
  (`mutants.json`) still serialize inline until their owner switches them to
  `write_document`; until then those files keep insertion order.
- A reader that depended on key order would break. The web app and `report` parse the JSON
  and do not.
