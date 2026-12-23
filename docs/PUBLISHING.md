# Publishing

The steps below are for the owner. `main` was pushed to GitHub and the site was deployed to Cloudflare
on 2026-12-23. The workflows have never run on GitHub. Check each command against the service's
current documentation on the day.

## Before the first push

1. Run the gate from a fresh clone, so that nothing depends on untracked files:

   ```
   git clone . /tmp/tidewater-fresh
   cd /tmp/tidewater-fresh
   make setup
   make check
   ```

2. Confirm that local-only files are not tracked. This must print nothing:

   ```
   git ls-files -ci --exclude-from=.git/info/exclude
   ```

3. Confirm the history has one author and no secrets:

   ```
   git log --format='%an <%ae>' | sort -u
   git grep -n -I -E 'AKIA[0-9A-Z]{16}|BEGIN (RSA|OPENSSH) PRIVATE KEY' || true
   ```

   The access keys in `src/tidewater/stack/` are fixed values for the local test gateway on
   127.0.0.1. They are not credentials for any real service.

4. Read `docs/FINDINGS.md`. The matrix names a finding in a third-party engine whose report is
   still pending, without its details. The full record is under `local/disclosures/`, which is
   not tracked. `uv run python tools/check_disclosure.py` searches every tracked file for the
   text of the record.

5. Take the benchmarks again on a machine that is doing nothing else, then run
   `make report`. The published runs were taken while other work loaded the build machine;
   `docs/BENCHMARKS.md` records the load average of each run. The ratios to a floor are
   measured within one run and move less than the times, but the planning ratio in
   particular moved with load during development.

   ```
   make bench
   make report
   make check
   ```

6. Check the upstream items again on the day. `docs/UPSTREAM.md` gives the state on
   2026-12-14. The prepared patch is stacked on an open pull request that a stale bot had
   marked; if that pull request was closed, the patch needs a new base before it is opened.

7. The display font file under `web/src/design/fonts/` is a copy from its upstream
   repository under the SIL Open Font License. `docs/design/THEME.md` records the source
   commit and the SHA-256; keep the licence file beside it.

## Create the GitHub repository and push

1. Create an empty repository on GitHub (no README, no licence, no `.gitignore`; the
   repository already has them).
2. Add the remote and push:

   ```
   git remote add origin git@github.com:<account>/tidewater.git
   git push -u origin main
   ```

## GitHub Actions

Two workflows are in `.github/workflows/`. Both are linted with `actionlint` and were never
executed on GitHub; the head of each file says which steps were run locally. Expect to fix small things on the first run.

| Workflow | Trigger | What it does |
|---|---|---|
| `gate.yml` | by hand | one job runs `make check-fast`; a second installs the Playwright browser and runs `make check` |
| `nightly-conformance.yml` | by hand | installs the engine tier with the pinned PyIceberg, Zamboni and iceberg-go releases and runs `tidewater check --engine all --tier engine` |

Steps:

1. In the repository settings, open Actions and allow workflows to run.
2. Open the Actions tab and run `gate` once by hand. Compare its result with the gate results
   in `docs/STATUS.md`.
3. Run `nightly-conformance` once by hand. Both workflows start by hand only. This one downloads
   third-party binaries at pinned versions. `tools/checksums.txt` holds the SHA-256 of each
   pinned download; read the workflow to see which downloads it verifies.
4. No workflow needs a secret. Do not add cloud credentials to the repository settings; runs
   against Cloudflare R2 are started by hand from a local shell and are never part of a gate.

## Deploy the web app

The web app is static files with no backend. The build copies `evidence/*.json` into the
output so that the page shows the committed evidence. It is live at
<https://tidewater.ashyato4.workers.dev/> and does not follow `main` by itself: deploy it again after a change
of the evidence, the guide or the site.

1. Build. The address goes into what a link to the page shows elsewhere:

   ```
   cd web
   npm ci
   TIDEWATER_SITE_URL=https://tidewater.ashyato4.workers.dev npm run build
   uv run python ../tools/check_disclosure.py --site dist
   ```

   The output is `web/dist`.

2. Deploy it as static assets of a Cloudflare Worker. This was done with Wrangler 4.177.0:

   ```
   npx wrangler login
   npx wrangler deploy --name tidewater --assets dist --compatibility-date 2026-12-17
   ```

   The first deployment used `npx wrangler pages deploy dist --project-name tidewater`. Cloudflare now
   turns that into a Worker, and Wrangler then changes `package.json`, its lock file and `.gitignore`
   and writes a `wrangler.jsonc` with another name. None of that is needed or kept here. A new address
   answers 404 for some seconds.

3. The page sets its content security policy in a `<meta>` tag, which cannot carry `frame-ancestors`.
   `web/public/_headers` holds the headers that Cloudflare sends with every file of the site. The build
   copies it into `web/dist`. Check them:

   ```
   curl -sI https://tidewater.ashyato4.workers.dev/ | grep -iE 'content-security|nosniff|referrer'
   ```

4. Open the live site and check:
   - each page, and a reload of it, shows no error in the console: `/`, `/explore/`,
     `/explore/matrix/`, `/explore/cost/`, `/explore/bugs/` and `/guide/`;
   - the numbers on the landing page equal those in `README.md`;
   - dropping `evidence/bundle.json` onto the explorer shows the "your report" banner.

## After publishing

- Upstream contributions prepared during the build are under `local/upstream/`, which is not
  tracked. The owner opens and defends each pull request himself. `docs/UPSTREAM.md` lists
  what was prepared.
- Draft reports of third-party findings are under `local/upstream-drafts/`. `docs/FINDINGS.md` lists them as "report pending" until they are
  filed.
- To publish the details of a finding after its report is public:
  1. Add an entry to `src/tidewater/report/public_findings.json` with `engine`, `version`,
     `scenario` and `report`, the link to the public report.
  2. Move the finding's directory out of `local/disclosures/`, for example to `local/published/`,
     and run `uv run python tools/check_disclosure.py --write` so that its ids are no longer
     searched for.
  3. Run the matrix again (`make engines`) and then `make report`. Or publish the saved records:
     name one cell record and one playback of the same run, and the command puts them back into
     the evidence, then builds the bundle and the tables as `make report` does:

     ```
     uv run tidewater report --restore local/published/<finding>/cell-<digest>.json \
       local/published/<finding>/playback-<digest>.json
     ```

     It checks every record before it writes one. It refuses a finding that step 1 did not name,
     and a record of another run or engine version than `evidence/matrix.json`: after a newer run,
     publish that run's records or run the matrix again. A record saved before 2026-12-22 has no
     `engine_version` or `generated_at`. Add both to the file by hand, and only when they are
     known to be those of the run in `evidence/matrix.json`.
  4. Update `docs/FINDINGS.md`.
