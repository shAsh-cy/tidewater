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

.PHONY: setup hooks types fmt lint typecheck test-py test-web dup check-fast date-shift harness-smoke mutants-quick \
        engine-smoke e2e evidence-budget check mutants-full engines bench screenshots report linkcheck full demo clean \
        test-engine test-slow engine-required soak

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

lint:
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

typecheck:
	$(UV) run mypy
	cd web && $(NPM) run typecheck

# The total is gated by fail_under in pyproject.toml, each package by tools/check_coverage.py.
test-py:
	@mkdir -p out
	$(UV) run pytest -m "not slow and not engine_tier" --cov --cov-report=term --cov-report=json:out/coverage-py.json
	$(UV) run python tools/check_coverage.py out/coverage-py.json

test-web:
	cd web && $(NPM) run test

dup:
	cd web && npx jscpd --config ../.jscpd.json ../src ./src ../tests ../bench ../tools

check-fast: lint typecheck test-py test-web dup
	@echo "check-fast: ok"

harness-smoke:
	$(UV) run tidewater check --engine tidewater --tier model --seeds $(SEEDS) --faults

# The tests the fast gate leaves out. test-engine needs the local stack (see engine-required).
test-engine:
	$(UV) run pytest -m engine_tier --no-cov

test-slow:
	$(UV) run pytest -m "slow and not engine_tier" --no-cov

# engine-smoke exits 0 with a "skipped:" line when the stack binaries are missing. In `full`
# that is a failed precondition, not a pass: the engine tier would publish not_run cells.
engine-required:
	@mkdir -p out
	$(UV) run python tools/engine_smoke.py | tee out/engine-smoke.txt
	@if grep -q '^skipped:' out/engine-smoke.txt; then \
	  echo "full: failed precondition: the engine smoke was skipped, so the engine tier cannot run"; exit 1; fi

soak:
	$(UV) run tidewater soak --max-seconds $(SOAK_SECONDS) --max-steps $(SOAK_STEPS) --publish

mutants-quick:
	$(UV) run tidewater mutants --quick

engine-smoke:
	$(UV) run python tools/engine_smoke.py

e2e:
	cd web && $(NPM) run build
	cd web && LD_LIBRARY_PATH="$(PW_SYSLIBS):$${LD_LIBRARY_PATH:-}" $(NPM) run e2e -- --grep-invert @screenshots

evidence-budget:
	$(UV) run python tools/evidence_budget.py

date-shift:
	$(UV) run pytest -m date_shift --no-cov

check: check-fast date-shift harness-smoke mutants-quick engine-smoke e2e evidence-budget
	@echo "check: ok"

mutants-full:
	$(UV) run tidewater mutants --searches 20

engines:
	$(UV) run tidewater check --engine tidewater --tier model --published-size --machine $(MACHINE) --publish
	$(UV) run tidewater check --engine all --tier engine --published-size --publish --gate-reference-only

bench:
	$(UV) run tidewater bench all --runs 5

screenshots:
	cd web && $(NPM) run build
	cd web && LD_LIBRARY_PATH="$(PW_SYSLIBS):$${LD_LIBRARY_PATH:-}" $(NPM) run e2e -- --grep @screenshots

report:
	$(UV) run tidewater report -o evidence/

linkcheck:
	$(UV) run python tools/linkcheck.py

full: engine-required check test-slow test-engine mutants-full engines soak bench report screenshots linkcheck
	@echo "full: ok"

demo:
	$(UV) run tidewater check --engine tidewater --scenario fragment-and-heal --tier model --published-size --publish
	cd web && $(NPM) run build && $(NPM) run preview

clean:
	rm -rf out web/dist web/coverage web/public/evidence .mypy_cache .ruff_cache .pytest_cache
