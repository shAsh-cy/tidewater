# 0136: A report can come from an address of the site

Status: accepted

## Context

A reader can open a report file, and every view then shows it in the place of the published evidence.
`tidewater live` will run a scenario on the reader's machine, serve the site from there and open the
explorer on the result. That report has to reach the page without a press on a button, and nobody may
take it for the published evidence.

## Decision

- `?report=<address>` opens a report in the same state that a file does. `at=<time>` and
  `commit=<hash>` say when it was made and from what.
- The address must be on the site itself. Any other is refused before a request is made, and the
  Content Security Policy would stop the request as well.
- On a page that this machine serves (127.0.0.1, localhost or ::1) the bar over the views says "Live run
  on this machine", with the time and the commit, and "This is not the published evidence". On any other
  host it says "Showing your report", whatever the address claims.
- A report under `evidence/` is published evidence, so it is never called a live run, also on this machine.
- Only a whole ISO time with its zone and a commit in hexadecimal digits are shown. Others are left out.
- The page stops reading at 20 MiB, also when the server does not say how large the report is.
- `/explore/` leaves the view to the kind of the report. The address of any other view keeps that view.
- The parameters stay in the address while the report is shown, so a reload keeps it. A report that
  could not be opened keeps them too, so a reload tries again.

## Rejected alternatives

- Time and commit as fields of the report: the format would change for something that only one command
  writes, and a file that is passed on would still claim to be a live run.
- A second page for live runs: it would be the explorer again.

## Consequences

- The command needs no page of its own. It serves the built site and the report, and opens one address.
- A link to the published site with `?report=` can open only what is published there.
- The time and the commit are what the address says. The page cannot check them.
