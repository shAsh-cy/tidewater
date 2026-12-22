# 0067: Report text is shown as prose, with the raw form behind it

Status: accepted

## Context

UI review round 4 (docs/reviews/ui-round-4.md) was the first on published evidence. The page
showed report strings as they are: step reasons that hold a whole stack trace or the stdout and
stderr of a tool, cell reasons of five clauses joined by semicolons with fact keys in brackets,
notes and decisions that cite repository paths. One unbroken word made a playback
439 px wide in a 390 px viewport. With 28 real rows and long decisions the injected-bug
table was 6321 px tall at 1366 px, and its mistake column about 100 px wide.

## Decision

1. The page rewrites report text for reading and never changes its meaning
   (`web/src/format/prose.ts`): "3 file(s)" reads "3 files", "docs/adr/0043" reads "ADR 0043", a
   test file reads as the unit test it is, a status id reads as words, and a fact key in brackets
   is dropped because the words before it say the same.
2. A step is narrated as who did what and how it ended. A reason that is a sentence (at most 160
   characters, no stream names, line breaks, error class names, URIs or paths) stays in the
   sentence. Of anything else the sentence keeps the leading clause when that is a sentence, and
   the error class in words for a step that did not succeed. The recorded text is shown whole
   behind "Raw output of this step", in a wrapping block with the escaped line breaks as lines.
3. A cell shows the first clause of its reason; the other clauses fold behind a disclosure. The
   per-fault table carries the breakdown. What did not occur is shown in the words the reason
   gives for each key.
4. A playback without a violation carries the mark of a pass only when its cell passed.
5. A decision of an injected bug is a full-width line under its row (`note` of `DataTable`), and
   the Decision column is gone. Invariant lists in that table are ids, with one key under it.
   At 1366 px the page with the published 28 rows is 3501 px tall.
6. Text from a report wraps anywhere in the playback, the notes and the narration. A browser
   test asserts a document width of 390 px with a token of 100 characters in the reason, the
   step text, the violation and a file path.
7. On a phone a one-line key of the statuses present, with their counts, sits above the first
   card; the full legend stays under the cards (ADR 0066, decision 7).

## Rejected alternatives

- Cutting a long reason to its last line (the previous pass): it still showed an exception name
  and a note about shortening as the sentence.
- Hiding raw output altogether: a reader who doubts the sentence must be able to check it
  without opening the JSON file.
- Rewriting the texts in the harness only: the page must also read a report someone drops on it,
  written by another version.
- Units on every strip value at 390 px (review L1): measured, the strip grows by 74 px to 213 px
  and the first data of the cost view starts at y 841 of 844.

## Consequences

- A reason that is a sentence but mentions an error class or a path is treated as tool output and
  moves behind the disclosure. The rule errs toward the plain sentence.
- The rewriting rules are patterns. A new kind of key or path in report text shows as it is until
  a pattern is added; the unit tests in `web/src/format/format.test.ts` list the forms covered.
- The strip cannot mark a missed benchmark target (review L16): `summary.json` carries the value
  without the target result. That needs a field in the summary schema.
