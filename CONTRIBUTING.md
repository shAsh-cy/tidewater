# Contributing

Tidewater is one Python package (`src/tidewater`) and one web app (`web/`). This file is the
standard every change is held to. `docs/STATUS.md` says what currently works.

## Setup

```
make setup      # uv sync, npm ci, generated types, git hook
make check-fast # lint, types, fast tests, web unit tests, duplication
make check      # the same with the model tests and coverage, harness smoke, quick mutants, engine smoke, Playwright smoke
make full       # everything, including benchmarks and the full mutant suite
make guide-test # the commands of docs/BEGINNERS.md, in a fresh clone
make status     # which gates ran on the current code, from their stamps
```

## Layout and dependency direction

```
core <- store <- meter <- iceberg <- engine <- stack <- adapters <- harness <- cli
report depends on core only
```

`core` holds pure types and protocols and performs no I/O. An import-linter contract in
`pyproject.toml` enforces the direction; `make lint` runs it.

## Python

- Python 3.13 through uv, `src/` layout, exact pins in `pyproject.toml`, `uv.lock` committed.
- `ruff` formats and lints (rule set in `pyproject.toml`). In `src`, `bench` and `tools` a
  function has a cyclomatic complexity of at most 10 and takes at most five parameters, with
  no `noqa` for either. Parameters that travel together become a frozen dataclass; a list of
  optional settings becomes one typed dictionary (ADRs 0096 and 0120).
- A function body is at most 40 lines, not counting the docstring, blank lines and comment
  lines. `tools/check_function_length.py` checks it and has no allow-list.
- No dead code: `vulture src bench tools --min-confidence 80` reports nothing. Code that only
  tests call belongs under `tests/`.
- `mypy --strict`. A `type: ignore` needs an error code and a reason comment on the same line.
- Interfaces are `typing.Protocol`s in `core` or at the package root of the owning layer.
  Dependencies are constructed at the edge (`cli`, harness setup) and passed in.
- Small protocols, composition over inheritance, no god objects, no module-level mutable state,
  no singletons except the process-wide logger.
- Errors come from the hierarchy in `core/errors.py`. No bare `except`, no silent fallbacks.
- Logging is structured, carries no secrets, and carries no table data values at info level.
- Wall-clock time, randomness, UUIDs and modification times come from injected sources
  (`Clock`, `IdSource`). Nondeterminism in the model tier is a bug and gets a regression test.
  `tools/check_determinism.py` fails on a reference to the wall clock or to loose randomness
  in model-tier code unless `tools/determinism_allowlist.txt` lists it with a reason (ADR 0092).
- PyIceberg is pinned exactly. Only `tidewater/iceberg/compat.py` may touch PyIceberg private
  APIs, and each one has a probe reported by `tidewater doctor`.
  `tools/check_private_imports.py` fails on a private PyIceberg import anywhere else.
- No per-row Python loops on the data path; use Arrow compute or DuckDB.

## TypeScript and React

- Strict TypeScript, ESLint with the `typescript-eslint` strict and type-checked configs, Prettier.
- Function components only. Each page has one store (`web/src/state/external.ts`), read through
  `useStore(selector)`, built on `useSyncExternalStore`.
- No `useEffect` for derived data; derive in selectors. `useEffect` is only for subscriptions to
  things outside React (canvas renderer lifecycle, resize observer), and each use carries a
  one-line reason comment.
- ESLint holds this policy (ADR 0081): a hook other than `useStore` fails unless
  `web/eslint/hook-allow-list.js` lists that hook for that file with a reason, and an effect
  without a reason comment fails. A new hook call means a new entry in that file, in the same
  change.
- Renderers are plain TypeScript classes, not components.
- Types for report documents are generated from `src/tidewater/report/schema.json`
  (`make types`). Never write them by hand.
- No `innerHTML`, no `dangerouslySetInnerHTML`. Strings from a report are rendered as text.

## Shared rules

- No duplicated logic. Shared formatting, color scales and number formatting live in one module
  per language. `jscpd` gates duplication under 3 percent across `src/`, `web/src/`, `tests/`,
  `bench/` and `tools/`.
- Setup and doubles that the tests of more than one package share live in `tests/support/`.
  The package itself has no module of test doubles: a class that production code is built
  from lives with the things it is one of (ADRs 0121 and 0122).
- Every Python test is in one tier (ADR 0131), which `tests/conftest.py` gives to a test that
  names none: `fast`, or `model` when it uses the harness fixtures. Mark a test `model` when it
  starts processes or runs a command end to end, `slow` when it takes minutes, and `engine` when
  it needs the local stack. `check-fast` runs `fast`; `check` adds `model`; `full` adds the rest.
  `tools/check_test_times.py` fails a test that takes more CPU time than its tier allows.
- `lint` and `typecheck` use caches; `check` runs them with `CACHE=no`, and so can you. Merge on
  a `check`, never on a `check-fast` alone. With its cache, mypy passes a changed file unread when
  the size and the time of the file are those of the last run.
- Tests run on several workers and beside other runs: take ports from the system and files from
  `tmp_path`, which is in memory. Never judge a result by the time something took.
- Tests: pytest with branch coverage, Hypothesis, vitest, Playwright. Coverage is gated in `check` at
  80 percent for Python and for TypeScript separately, and for Python per package as well:
  `tools/check_coverage.py` reads the report of the gate's test run and fails unless `core`,
  `iceberg` and `engine` are each at 90 percent or more and every other package of
  `src/tidewater` at 80 or more. Coverage is raised by testing behaviour, never by testing
  private helpers to move a number.
- Never weaken, skip or delete a test to get a green gate. Never write a number by hand into
  README, docs or UI: figures come from generated files under `evidence/`.
- Tests make no network calls except to services the harness itself starts on localhost.

## Text

README, docs, commit messages, code comments and UI copy are plain and factual. No em dashes,
no emojis, no marketing words. `tools/check_text.py` checks tracked files as part of `make lint`,
and rejects the path of a home directory. The details of a finding whose report is pending stay
out of every tracked file; `tools/check_disclosure.py` searches for them in the same gate (ADR 0125),
and `e2e` and `screenshots` search each site they build.

## Git

- Linear history on `main`: rebase and fast-forward only.
- Each commit is one coherent change that passes `make check-fast`. Subjects are imperative,
  plain, and at most 72 characters. Add a body when the reason is not obvious.
- One hook, `tools/git-hooks/commit-msg`, installed by `make hooks`. It rejects long subjects,
  credit trailers, em dashes and emojis. The gates themselves run through make, not hooks.
- Generated output is not committed, except `evidence/`, `docs/screenshots/` and the generated
  TypeScript types.

## Decisions

Decisions are recorded as ADRs in `docs/adr/NNNN-title.md` using `docs/adr/0000-template.md`.
