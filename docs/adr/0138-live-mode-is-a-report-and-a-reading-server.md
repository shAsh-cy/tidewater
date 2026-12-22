# 0138: Live mode is a report and a server that only reads

Status: accepted

## Context

The site shows recorded results. The owner asked for a command that runs a scenario for real and shows
its result in the same explorer. The page must not be taken for the published evidence, and no page may
start or delete anything.

## Decision

- `tidewater live --scenario <name>` runs the scenario in the model tier with the reference engine, at the
  size of the published runs, prints each step, and serves the built site with the result as one report under `/live/` (ADR 0136).
  Each run has a report path of its own, so an old tab never shows a later run under its old time.
- The report is a bundle of the existing format: the verdict, the time-lapse and the run step by step. A
  run that fails, or whose subject did not occur, opens on its verdict. The command ends with the exit code
  that `tidewater check` gives the same run.
- The server is the one of Python's standard library. It listens on 127.0.0.1, on a free port unless one is
  named, and has only GET and HEAD. The report is made before the page is served, so no request can cause
  work.
- A request under another host name is refused. Without that, a page of another site could point its own
  name at this port and read the report.
- The port, the site and the name of the scenario are checked before the run begins.
- The address says when the run ended and the commit of the code. When the code has changes that are not
  committed, no commit is said.
- Ctrl-C during the run ends it without a result. After the run it stops the page.

## Rejected alternatives

- Sending the steps to the page while they happen: the page would need a second way to read data. The
  terminal shows the progress.
- Writing the result under `evidence/`: it would be taken for published evidence.

## Consequences

- The site has to be built once. The command says how when it is not.
- `--table`, the health of the reader's own table on the same page, was cut for time and is open.
