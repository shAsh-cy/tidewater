# 0135: Every page and every view is built by itself

Status: accepted

## Context

The site had two pages. The explorer held all its views behind a "#" in the address, a style sheet of
its own design, and one script of 200 KB (20 KB compressed) that checks every kind of report. A reader who opened the
cost view had also fetched the matrix, the bugs and the rules for both. A title or a description per
view was not possible, since nothing after the "#" reaches a server.

## Decision

- Each view has an address and an HTML file: `/explore/`, `/explore/matrix/`, `/explore/cost/`,
  `/explore/bugs/`, and `/guide/` for the guide. The list is in `web/src/shell/pages.ts`, and the build
  writes each head from it, with one Content Security Policy.
- Moving between views does not load a page. The address follows the state of the page, and the way
  back and a reload lead to the same place, with the scenario or the run that was open.
- An address with a "#" still opens its view.
- The check of a report is one module per kind (`web/src/data/validators.ts`). A view fetches the rules
  and the files that it shows, and the rules are fetched beside the file, not after it.
- `/guide/` is rendered from `docs/BEGINNERS.md` during the build. The build reads the Markdown into a
  tree and the page renders elements, so no text of the document can become markup.

## Rejected alternatives

- A router library: the site has five addresses, and the browser has the history.
- A Markdown library: it would be a new dependency for one document, and most of them write HTML that
  the page would have to trust.
- One check for all kinds, loaded later: each view would still wait for the rules of all others.

## Consequences

- A host must serve the folders as pages. Every static host does.
- A new view needs an entry in `pages.ts` and an HTML file that names its script.
- The renderer knows the Markdown that the guide uses. Another form shows as plain text until
  `web/scripts/markdown.ts` learns it, so a test holds a sample of each form.
- A report that the reader opens may be of any kind, and a bundle still needs the rules of a bundle, 15 KB
  compressed.
