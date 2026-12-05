# Gates run through make. See CONTRIBUTING.md.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
UV ?= uv
NPM ?= npm
PW_SYSLIBS := $(HOME)/.cache/ms-playwright/syslibs/root/usr/lib/x86_64-linux-gnu
SEEDS ?= 25

.PHONY: setup hooks types fmt lint typecheck test-py test-web dup check-fast harness-smoke mutants-quick \
        engine-smoke e2e evidence-budget check mutants-full engines bench screenshots report linkcheck full demo clean

setup: hooks
	$(UV) sync --frozen
	cd web && $(NPM) ci
	cd web && $(NPM) run gen

hooks:
	git config core.hooksPath tools/git-hooks

types:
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
	cd web && $(NPM) run gen && $(NPM) run lint

typecheck:
	$(UV) run mypy
	cd web && $(NPM) run typecheck

test-py:
	$(UV) run pytest -m "not slow and not engine_tier" --cov --cov-report=term --cov-report=json:out/coverage-py.json

test-web:
	cd web && $(NPM) run test

dup:
	cd web && npx jscpd --config ../.jscpd.json ../src ./src

check-fast: lint typecheck test-py test-web dup
	@echo "check-fast: ok"

harness-smoke:
	$(UV) run tidewater check --engine tidewater --tier model --seeds $(SEEDS) --faults

mutants-quick:
	$(UV) run tidewater mutants --only B01,B03,B06,B12 --searches 3 --no-publish

engine-smoke:
	$(UV) run python tools/engine_smoke.py

e2e:
	cd web && $(NPM) run build
	cd web && LD_LIBRARY_PATH="$(PW_SYSLIBS):$${LD_LIBRARY_PATH:-}" $(NPM) run e2e -- --grep-invert @screenshots

evidence-budget:
	$(UV) run python tools/evidence_budget.py

check: check-fast harness-smoke mutants-quick engine-smoke e2e evidence-budget
	@echo "check: ok"

mutants-full:
	$(UV) run tidewater mutants --searches 20

engines:
	$(UV) run tidewater check --engine tidewater --tier model --publish
	$(UV) run tidewater check --engine all --tier engine --publish

bench:
	$(UV) run tidewater bench all --runs 5

screenshots:
	cd web && $(NPM) run build
	cd web && LD_LIBRARY_PATH="$(PW_SYSLIBS):$${LD_LIBRARY_PATH:-}" $(NPM) run e2e -- --grep @screenshots

report:
	$(UV) run tidewater report -o evidence/

linkcheck:
	$(UV) run python tools/linkcheck.py

full: check mutants-full engines bench report screenshots linkcheck
	@echo "full: ok"

demo:
	$(UV) run tidewater check --engine tidewater --scenario fragment-and-heal --tier model --publish
	cd web && $(NPM) run build && $(NPM) run preview

clean:
	rm -rf out web/dist web/coverage web/public/evidence .mypy_cache .ruff_cache .pytest_cache
