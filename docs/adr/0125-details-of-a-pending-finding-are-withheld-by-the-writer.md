# 0125: The writer withholds the details of a pending finding

Status: accepted

## Context

`docs/FINDINGS.md` says that a finding in a third-party engine is reported to the maintainers of
the engine before its details are published. The published matrix, a playback, the bundle,
screenshots and several documents held the details of a finding that had not been reported.

## Decision

- Matrix cells and playbacks have a `disclosure`: `public` or `pending`. The writer decides it
  (`report/disclosure.py`, called by `write_document`, ADR 0110); what a caller puts there does
  not count. A violation of the reference engine is `public`. A violation of any other engine is
  `pending` unless `src/tidewater/report/public_findings.json` names its engine, version and
  scenario with the link to the public report. A finding nobody has classified is not published.
- `observed` cells follow the same rule as `finding` cells. The same defect can repeat three
  times in one run of the matrix and not in the next.
- Any other cell of a third-party engine that carries an invariant, or a fault with a violation,
  follows the rule as well. The status of the cell is the word of the caller.
- A pending cell keeps its engine, scenario, tier and status, and its reason is "report pending".
  A playback or a time-lapse with a pending violation is not written, an existing file is
  removed, and the bundle leaves it out.
- The names and the times of runs are made neutral. The numbered name of a run becomes `cell`, the
  times of a playback count from its first step, and an id that begins with a time (UUID version 7)
  becomes one of the same form without a time, the same one in every document. A clock time in the
  output of an engine becomes `<time>`. So the ids in a
  playback are not those that the tool printed. The outcomes, rows and files of the published runs are
  unchanged.
- The bundle builder passes every document it reads through the same rule and writes a file that
  held more again, so evidence of an earlier version does not survive `make report`. What reads
  evidence for a table gets it without the details too.
- The full record goes to the directory the caller passes, `local/disclosures/` by default for
  `tidewater check --tier engine` and beside the evidence for the bundle builder. A caller that
  passes none gets an error, and nothing is written. Git does not track it. A file is named by the digest of its
  content, so a later run replaces no record. The printed lines of the command withhold the
  reason too, because the output of a workflow of a public repository is public.
- A cell that becomes public changes its `finding_status` from "pending report" to "reported".
  `tidewater report --restore` puts saved records back through the writer. A record says which run
  it is of. It goes only into the matrix of that run, into a cell that is still withheld, and a
  playback only beside the cell that shows its violation. All records are checked before one is
  written, so a newer result is never replaced.
- `tools/check_disclosure.py`, part of `make lint`, searches the name and text of every tracked
  file and the built site. Where `local/disclosures/` exists, in the worktree or in the main
  checkout, it compares the texts and ids of the records, without regard to case, spacing,
  markdown quote markers and JSON escapes. In every environment it compares ids with salted
  digests, and applies a structural rule: the evidence holds nothing the writer would withhold,
  whatever its labels say, and no paragraph of a markdown file names its engine and scenario together
  with a fault, an invariant, a status code or a result. The headings, lead lines in bold, list items
  and column heads that a text stands under count as part of it, for the names and for the detail.
  The output says which searches ran.
- A name the documents use for the pending cell counts as its engine and scenario: "the finding
  playback", "the finding cell", "the finding detail" and the screenshot `matrix-playback-finding`.

## Rejected alternatives

- A flag of the caller: forgetting it would publish.
- Redacting in the web app: the evidence files are public as well.
- Storing digests of sentences too. A short sentence can be guessed, and the
  digest would confirm the guess. Only file and snapshot ids are stored.

## Consequences

- A paraphrase of a record is out of reach of the search. Only the doc rule can meet one, when the
  paragraph names the engine and the scenario.
- In a fresh clone a sentence of the record in a source file, or in a document that does not name
  the engine and the scenario, is not found. On the build machine and in its worktrees it is.
- Known limits of the checks of text (`tools/check_disclosure.py`, `tools/check_text.py`): terminal
  colour codes inside a sentence; a home path written with `//wsl$/`; other words for a result or
  for an error; other names for the pending cell ("this cell", "the
  one engine that fails"); a comment, a test or a text of the web app that tells a detail in words the
  records do not have; a detail in the first cell of a row whose value stands under the column of the
  engine.
- Publishing a finding is one entry in `public_findings.json` and a new run or the restored
  records; `docs/PUBLISHING.md` has the steps. Evidence that was written while
  the finding was pending stays without details until then.
