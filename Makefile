# Gates run through make. See CONTRIBUTING.md.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
UV ?= uv
NPM ?= npm
PW_SYSLIBS := $(HOME)/.cache/ms-playwright/syslibs/root/usr/lib/x86_64-linux-gnu
SEEDS ?= 25
MACHINE ?= 20
SOAK_SECONDS ?= 600
SOAK_STEPS ?= 20000

# Every gate. `make <gate>` runs the recipe of `<gate>.run` through tools/run_gate.py, which
# writes out/gates/<gate>.json. `make status` fills the gate table of docs/STATUS.md from
# those stamps (docs/adr/0124). The wrapper sets RUN_DIR, a directory of the run, and every tool
# writes its counts there, so that gates can run side by side.
GATES := lint typecheck test-py test-web dup check-fast date-shift harness-smoke mutants-quick engine-smoke \
         e2e evidence-budget check engine-required test-slow test-engine mutants-full engines soak bench \
         report screenshots linkcheck full
# Not spelled $(MAKE) in the recipe: make would run such a line under `make -n` and stamp a dry run.
SUBMAKE := $(MAKE)
RUN_DIR ?= $(CURDIR)/out
# What changes the plain gate: the variables of the command line, and these from the environment.
SETTINGS := SEEDS MACHINE SOAK_SECONDS SOAK_STEPS
# `make -i` comes first: with it make ends with 0 whatever failed.
IGNORES_ERRORS = $(findstring i,$(filter-out --%,$(firstword -$(MAKEFLAGS))))
OVERRIDES = $(strip $(if $(IGNORES_ERRORS),-i) $(MAKEOVERRIDES) \
              $(foreach name,$(SETTINGS),$(if $(filter environment,$(origin $(name))),$(name)=$($(name)))))

.PHONY: setup hooks types fmt status demo clean $(GATES) $(GATES:%=%.run)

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

lint.run:
	$(UV) run ruff format --check .
	$(UV) run ruff check .
	$(UV) run lint-imports
	$(UV) run python tools/check_text.py
	$(UV) run python tools/check_private_imports.py
	$(UV) run python tools/check_determinism.py
	$(UV) run python tools/check_function_length.py
	$(UV) run vulture src bench tools --min-confidence 80
	$(UV) run python tools/gen_report_types.py --check
	cd web && $(NPM) run gen && $(NPM) run lint
	$(UV) run python tools/check_disclosure.py

typecheck.run:
	$(UV) run mypy
	cd web && $(NPM) run typecheck

# The total is gated by fail_under in pyproject.toml, each package by tools/check_coverage.py.
test-py.run:
	COVERAGE_FILE="$(RUN_DIR)/.coverage" $(UV) run pytest -m "not slow and not engine_tier and not engine" --cov --cov-report=term \
	  --cov-report=json:"$(RUN_DIR)/coverage-py.json" --junitxml="$(RUN_DIR)/junit/test-py.xml"
	$(UV) run python tools/check_coverage.py "$(RUN_DIR)/coverage-py.json"

test-web.run:
	cd web && $(NPM) run test -- --reporter=default --reporter=json --outputFile.json="$(RUN_DIR)/vitest.json" \
	  --coverage.reportsDirectory="$(RUN_DIR)/web-coverage"

dup.run:
	cd web && npx jscpd --config ../.jscpd.json --reporters console,json --output "$(RUN_DIR)/jscpd" ../src ./src ../tests ../bench ../tools

check-fast.run: lint typecheck test-py test-web dup
	@echo "check-fast: ok"

harness-smoke.run:
	$(UV) run tidewater check --engine tidewater --tier model --seeds $(SEEDS) --faults \
	  --out "$(RUN_DIR)/harness-smoke" --summary "$(RUN_DIR)/counts/harness-smoke.json"

# The tests the fast gate leaves out. test-engine needs the local stack (see engine-required).
test-engine.run:
	$(UV) run pytest -m "engine_tier or engine" --no-cov --junitxml="$(RUN_DIR)/junit/test-engine.xml"

test-slow.run:
	$(UV) run pytest -m "slow and not engine_tier and not engine" --no-cov --junitxml="$(RUN_DIR)/junit/test-slow.xml"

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
	$(UV) run tidewater soak --max-seconds $(SOAK_SECONDS) --max-steps $(SOAK_STEPS) --out "$(RUN_DIR)/soak" --publish \
	  --summary "$(RUN_DIR)/counts/soak.json"

mutants-quick.run:
	$(UV) run tidewater mutants --quick --summary "$(RUN_DIR)/counts/mutants-quick.json"

engine-smoke.run:
	$(UV) run python tools/engine_smoke.py --summary "$(RUN_DIR)/counts/engine-smoke.json"

# The built site, the results and the port belong to the run, so that two runs at once do not meet.
FREE_PORT := python3 -c 'import socket; s = socket.create_server(("127.0.0.1", 0)); print(s.getsockname()[1])'
define BROWSER_TESTS
	cd web && $(NPM) run build -- --outDir "$(RUN_DIR)/site"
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

evidence-budget.run:
	$(UV) run python tools/evidence_budget.py --summary "$(RUN_DIR)/counts/evidence-budget.json"

date-shift.run:
	$(UV) run pytest -m date_shift --no-cov --junitxml="$(RUN_DIR)/junit/date-shift.xml"

check.run: check-fast date-shift harness-smoke mutants-quick engine-smoke e2e evidence-budget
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

full.run: engine-required check test-slow test-engine mutants-full engines soak bench report screenshots linkcheck
	@echo "full: ok"

demo:
	$(UV) run tidewater check --engine tidewater --scenario fragment-and-heal --tier model --published-size --publish
	cd web && $(NPM) run build && $(NPM) run preview

clean:
	rm -rf out web/dist web/coverage web/public/evidence .mypy_cache .ruff_cache .pytest_cache
