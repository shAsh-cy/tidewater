# Gates run through make. See CONTRIBUTING.md.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
UV ?= uv
NPM ?= npm
PW_SYSLIBS := $(HOME)/.cache/ms-playwright/syslibs/root/usr/lib/x86_64-linux-gnu
SEEDS ?= 25
MACHINE ?= 20
SOAK_SECONDS ?= 600
SOAK_STEPS ?= 1000000
# One process fewer than the cores of the build machine. Each may hold up to 1 GiB (docs/adr/0140).
SOAK_WORKERS ?= 5

# Every gate. `make <gate>` runs the recipe of `<gate>.run` through tools/run_gate.py, which
# writes out/gates/<gate>.json. `make status` fills the gate table of docs/STATUS.md from
# those stamps (docs/adr/0124). The wrapper sets RUN_DIR, a directory of the run, and every tool
# writes its counts there, so that gates can run side by side.
GATES := lint typecheck test-fast test-web dup check-fast test-py date-shift harness-smoke mutants-quick engine-smoke \
         e2e evidence-budget check engine-required test-slow test-engine mutants-full engines soak bench \
         report screenshots linkcheck guide-test full
# Not spelled $(MAKE) in the recipe: make would run such a line under `make -n` and stamp a dry run.
SUBMAKE := $(MAKE)
RUN_DIR ?= $(CURDIR)/out
# What changes the plain gate: the variables of the command line, and these from the environment.
SETTINGS := SEEDS MACHINE SOAK_SECONDS SOAK_STEPS SOAK_WORKERS CACHE
# `make -i` comes first: with it make ends with 0 whatever failed.
IGNORES_ERRORS = $(findstring i,$(filter-out --%,$(firstword -$(MAKEFLAGS))))
OVERRIDES = $(strip $(if $(IGNORES_ERRORS),-i) $(MAKEOVERRIDES) \
              $(foreach name,$(SETTINGS),$(if $(filter environment,$(origin $(name))),$(name)=$($(name)))))

# Four workers: peak memory is measured in docs/adr/0131. A run of tests keeps its files in memory,
# below /dev/shm, unless TMPDIR says otherwise (tests/conftest.py).
PYTEST := $(UV) run pytest -n 4 --dist worksteal
CHECK_TIMES := $(UV) run python tools/check_test_times.py
# Gates that take nothing from each other. Those before the tests are the quick ones, and when one
# of them fails the tests do not start. SUBMAKE starts each as a gate of its own, with its stamp.
SIDE_BY_SIDE := $(SUBMAKE) --no-print-directory --output-sync=target

.PHONY: setup hooks types fmt lint-py lint-web generated status demo clean $(GATES) $(GATES:%=%.run)

# The stamp of the last run goes first, so nothing that fails before the wrapper starts leaves it.
$(GATES): export GATE_OVERRIDES = $(OVERRIDES)
$(GATES):
	@rm -f out/gates/$@.json
	@$(UV) run python tools/run_gate.py $@ -- $(SUBMAKE) --no-print-directory $@.run

status:
	$(UV) run python tools/gate_status.py $(GATES)

setup: hooks
	$(UV) sync --frozen
	cd web && $(NPM) ci
	cd web && $(NPM) run gen

hooks:
	git config core.hooksPath tools/git-hooks

types:
	$(UV) run python tools/gen_report_types.py
	cd web && $(NPM) run gen

fmt:
	$(UV) run ruff format .
	$(UV) run ruff check --fix .
	cd web && $(NPM) run format

# What the same input gave before is not worked out again, unless CACHE is no, as it is in `check`.
# Prettier judges a file by itself, so its cache is by file. An ESLint rule with types reads other
# files too, so its cache belongs to one state of all of them and of the installed packages: one
# changed byte, and every file is linted again. Ruff and import-linter go by the time of a file
# and are quick without a cache, so they never use one. Prettier removes the cache it finds when it
# is told to use none, so it is shown a place that has none.
CACHE ?= yes
CACHED = $(filter yes,$(CACHE))
WEB_CACHE := node_modules/.cache/gates
WEB_DIGEST := find src e2e scripts eslint *.js *.ts *.json node_modules/.package-lock.json -type f -print0 \
  | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-32
CACHE_OF_ESLINT = --cache --cache-strategy content --cache-location "$(WEB_CACHE)/eslint/$$($(WEB_DIGEST))"
CACHE_OF_PRETTIER = --cache --cache-strategy content --cache-location $(WEB_CACHE)/prettier
CACHE_OF_TSC = --incremental --tsBuildInfoFile $(WEB_CACHE)/tsc.tsbuildinfo

# The types and the validator of the web app and its copy of the evidence. Each gate that reads them
# makes them first. A gate that runs such gates side by side makes them before all of those, which
# then find them as they should be and write nothing that another one is reading.
generated:
	cd web && $(NPM) run gen

lint.run: generated
	@$(SIDE_BY_SIDE) -j2 lint-py lint-web
	$(UV) run python tools/check_disclosure.py

lint-py:
	$(UV) run ruff format --check --no-cache .
	$(UV) run ruff check --no-cache .
	$(UV) run lint-imports --no-cache
	$(UV) run python tools/check_text.py
	$(UV) run python tools/check_private_imports.py
	$(UV) run python tools/check_determinism.py
	$(UV) run python tools/check_function_length.py
	$(UV) run vulture src bench tools --min-confidence 80
	$(UV) run python tools/gen_report_types.py --check

lint-web:
	cd web && $(NPM) exec -- eslint . $(if $(CACHED),$(CACHE_OF_ESLINT))
	cd web && $(NPM) exec -- prettier --check . $(if $(CACHED),$(CACHE_OF_PRETTIER),--cache-location "$(RUN_DIR)/no-prettier-cache")

# mypy takes a file for unchanged when its size and its time are those of the last run.
typecheck.run: generated
	$(UV) run mypy $(if $(CACHED),,--cache-dir=/dev/null)
	cd web && $(NPM) exec -- tsc $(if $(CACHED),$(CACHE_OF_TSC))

# The tiers of the tests are in tests/conftest.py, with the time a test of each may take in
# tools/check_test_times.py (docs/adr/0131).
test-fast.run:
	$(PYTEST) -m fast --no-cov --junitxml="$(RUN_DIR)/junit/test-fast.xml"
	$(CHECK_TIMES) "$(RUN_DIR)/junit/test-fast.xml"

# The fast tests again, because coverage is gated on the union of both tiers. The total is gated by
# fail_under in pyproject.toml, each package by tools/check_coverage.py.
test-py.run:
	COVERAGE_FILE="$(RUN_DIR)/.coverage" $(PYTEST) -m "fast or model" --cov --cov-report=term \
	  --cov-report=json:"$(RUN_DIR)/coverage-py.json" --junitxml="$(RUN_DIR)/junit/test-py.xml"
	$(UV) run python tools/check_coverage.py "$(RUN_DIR)/coverage-py.json"
	$(CHECK_TIMES) "$(RUN_DIR)/junit/test-py.xml"

test-web.run: generated
	cd web && $(NPM) run test -- --reporter=default --reporter=json --outputFile.json="$(RUN_DIR)/vitest.json" \
	  --coverage.reportsDirectory="$(RUN_DIR)/web-coverage"

dup.run:
	cd web && npx jscpd --config ../.jscpd.json --reporters console,json --output "$(RUN_DIR)/jscpd" ../src ./src ../tests ../bench ../tools

check-fast.run: generated
	@$(SIDE_BY_SIDE) -j2 lint typecheck
	@$(SIDE_BY_SIDE) -j3 test-fast test-web dup
	@echo "check-fast: ok"

# Three processes, because check runs the two long tests of date-shift beside them.
harness-smoke.run:
	$(UV) run tidewater check --engine tidewater --tier model --seeds $(SEEDS) --faults --workers 3 \
	  --out "$(RUN_DIR)/harness-smoke" --summary "$(RUN_DIR)/counts/harness-smoke.json"

# The tiers check leaves out. test-engine needs the local stack (see engine-required): one process,
# and the files of its services on disk.
test-engine.run:
	TMPDIR="$${TMPDIR:-/tmp}" $(UV) run pytest -m engine --no-cov --junitxml="$(RUN_DIR)/junit/test-engine.xml"
	$(CHECK_TIMES) "$(RUN_DIR)/junit/test-engine.xml"

# The slow tests that check runs as date-shift are not run a second time in full.
test-slow.run:
	$(PYTEST) -m "slow and not date_shift" --no-cov --junitxml="$(RUN_DIR)/junit/test-slow.xml"
	$(CHECK_TIMES) "$(RUN_DIR)/junit/test-slow.xml"

# engine-smoke exits 0 with a "skipped:" line when the stack binaries are missing. In `full`
# that is a failed precondition, not a pass: the engine tier would publish not_run cells.
# Elsewhere the gate has no counts, so the wrapper stamps it as skipped.
engine-required.run:
	$(UV) run python tools/engine_smoke.py --summary "$(RUN_DIR)/counts/engine-required.json" \
	  | tee "$(RUN_DIR)/engine-required.txt"
	@if grep -q '^skipped:' "$(RUN_DIR)/engine-required.txt"; then \
	  echo "full: failed precondition: the engine smoke was skipped, so the engine tier cannot run"; exit 1; fi

# A soak in the directory of its run starts from nothing: progress of other code cannot be added to.
soak.run:
	$(UV) run tidewater soak --workers $(SOAK_WORKERS) --max-seconds $(SOAK_SECONDS) --max-steps $(SOAK_STEPS) \
	  --out "$(RUN_DIR)/soak" --failures "$(CURDIR)/out/soak-failures/$(notdir $(RUN_DIR))" --publish \
	  --summary "$(RUN_DIR)/counts/soak.json"

mutants-quick.run:
	$(UV) run tidewater mutants --quick --summary "$(RUN_DIR)/counts/mutants-quick.json"

engine-smoke.run:
	$(UV) run python tools/engine_smoke.py --summary "$(RUN_DIR)/counts/engine-smoke.json"

# The built site, the results and the port belong to the run, so that two runs at once do not meet.
FREE_PORT := python3 -c 'import socket; s = socket.create_server(("127.0.0.1", 0)); print(s.getsockname()[1])'
# Each site is searched for withheld details, which lint cannot do: it runs before there is a site.
SEARCH_SITE := $(UV) run python tools/check_disclosure.py --site
define BROWSER_TESTS
	cd web && $(NPM) run build -- --outDir "$(RUN_DIR)/site"
	$(SEARCH_SITE) "$(RUN_DIR)/site"
	cd web && LD_LIBRARY_PATH="$(PW_SYSLIBS):$${LD_LIBRARY_PATH:-}" \
	  TIDEWATER_E2E_PORT="$$($(FREE_PORT))" TIDEWATER_SITE_DIR="$(RUN_DIR)/site" \
	  PLAYWRIGHT_JSON_OUTPUT_FILE="$(RUN_DIR)/$(1)" \
	  $(NPM) run e2e -- --reporter=list,json --output "$(RUN_DIR)/browser"
endef

e2e.run:
	$(call BROWSER_TESTS,playwright/e2e.json) --grep-invert @screenshots
	cd web && LD_LIBRARY_PATH="$(PW_SYSLIBS):$${LD_LIBRARY_PATH:-}" \
	  TIDEWATER_WATER_PORT="$$($(FREE_PORT))" TIDEWATER_WATER_DIR="$(RUN_DIR)/water-page" \
	  PLAYWRIGHT_JSON_OUTPUT_FILE="$(RUN_DIR)/playwright/water.json" \
	  npx playwright test -c src/water/testing/playwright.config.ts --reporter=list,json \
	  --output "$(RUN_DIR)/browser-water"
	$(SEARCH_SITE) "$(RUN_DIR)/water-page"

evidence-budget.run:
	$(UV) run python tools/evidence_budget.py --summary "$(RUN_DIR)/counts/evidence-budget.json"

date-shift.run:
	$(PYTEST) -m date_shift --no-cov --junitxml="$(RUN_DIR)/junit/date-shift.xml"
	$(CHECK_TIMES) "$(RUN_DIR)/junit/date-shift.xml"

# test-py takes the place of test-fast here: it runs the same tests and more. The browser tests
# measure frame times, so nothing runs beside them.
#
# Python takes bytecode for current when the size and the second of its source are the same, so the
# parts of check compile what they import anew, into the directory of the run.
check.run: export PYTHONPYCACHEPREFIX = $(RUN_DIR)/bytecode
check.run: generated
	@$(SIDE_BY_SIDE) -j2 lint typecheck CACHE=no
	@$(SIDE_BY_SIDE) -j3 test-py test-web dup
	@$(SIDE_BY_SIDE) -j2 harness-smoke date-shift mutants-quick
	@$(SIDE_BY_SIDE) engine-smoke e2e evidence-budget
	@echo "check: ok"

mutants-full.run:
	$(UV) run tidewater mutants --searches 20 --summary "$(RUN_DIR)/counts/mutants-full.json"

engines.run:
	$(UV) run tidewater check --engine tidewater --tier model --published-size --machine $(MACHINE) --publish \
	  --summary "$(RUN_DIR)/counts/engines-model.json"
	$(UV) run tidewater check --engine all --tier engine --published-size --publish --gate-reference-only \
	  --summary "$(RUN_DIR)/counts/engines.json"

bench.run:
	$(UV) run tidewater bench all --runs 5 --summary "$(RUN_DIR)/counts/bench.json"

screenshots.run:
	$(call BROWSER_TESTS,playwright/screenshots.json) --grep @screenshots

report.run:
	$(UV) run tidewater report -o evidence/ --summary "$(RUN_DIR)/counts/report.json"

linkcheck.run:
	$(UV) run python tools/linkcheck.py --summary "$(RUN_DIR)/counts/linkcheck.json"

# The commands of the beginner guide, in a fresh clone of the last commit.
guide-test.run:
	$(UV) run python tools/guide_test.py --summary "$(RUN_DIR)/counts/guide-test.json"

# check comes before the gates that write evidence, so its three looks at the evidence are taken again.
full.run: engine-required check test-slow test-engine mutants-full engines soak bench report evidence-budget screenshots linkcheck guide-test
	$(UV) run python tools/check_disclosure.py
	$(UV) run python tools/check_text.py
	@echo "full: ok"

demo:
	$(UV) run tidewater check --engine tidewater --scenario fragment-and-heal --tier model --published-size --publish
	cd web && $(NPM) run build && $(NPM) run preview

clean:
	rm -rf out web/dist web/coverage web/public/evidence .mypy_cache .ruff_cache .pytest_cache
