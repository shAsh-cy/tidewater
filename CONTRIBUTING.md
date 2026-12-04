# Contributing

Tidewater is one Python package (`src/tidewater`) and one web app (`web/`). This file is the
standard every change is held to. `docs/STATUS.md` says what currently works.

## Setup

```
make setup      # uv sync, npm ci, generated types, git hook
make check-fast # lint, types, unit tests, coverage, duplication
make check      # check-fast plus harness smoke, quick mutants, engine smoke, Playwright smoke
make full       # everything, including benchmarks and the full mutant suite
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
- `ruff` formats and lints (rule set in `pyproject.toml`, mccabe complexity at most 10).
- `mypy --strict`. A `type: ignore` needs an error code and a reason comment on the same line.
- Interfaces are `typing.Protocol`s in `core` or at the package root of the owning layer.
  Dependencies are constructed at the edge (`cli`, harness setup) and passed in.
- Small protocols, composition over inheritance, no god objects, no module-level mutable state,
  no singletons except the process-wide logger.
- Errors come from the hierarchy in `core/errors.py`. No bare `except`, no silent fallbacks.
- Logging is structured, carries no secrets, and carries no table data values at info level.
- Wall-clock time, randomness, UUIDs and modification times come from injected sources
  (`Clock`, `IdSource`). Nondeterminism in the model tier is a bug and gets a regression test.
- PyIceberg is pinned exactly. Only `tidewater/iceberg/compat.py` may touch PyIceberg private
  APIs, and each one has a probe reported by `tidewater doctor`.
- No per-row Python loops on the data path; use Arrow compute or DuckDB.

## TypeScript and React

- Strict TypeScript, ESLint with the `typescript-eslint` strict and type-checked configs, Prettier.
- Function components only. State lives in `web/src/state/store.ts` and is read through
  `useStore(selector)`, built on `useSyncExternalStore`.
- No `useEffect` for derived data; derive in selectors. `useEffect` is only for subscriptions to
  things outside React (canvas renderer lifecycle, resize observer), and each use carries a
  one-line reason comment.
- Renderers are plain TypeScript classes, not components.
- Types for report documents are generated from `src/tidewater/report/schema.json`
  (`make types`). Never write them by hand.
- No `innerHTML`, no `dangerouslySetInnerHTML`. Strings from a report are rendered as text.

## Shared rules

- No duplicated logic. Shared formatting, color scales and number formatting live in one module
  per language. `jscpd` gates duplication under 3 percent across `src/` and `web/src/`.
- Tests: pytest with branch coverage, Hypothesis, vitest, Playwright. Coverage is gated at
  80 percent for Python and for TypeScript separately. Aim for 90 percent in `core`, `iceberg`
  and `engine`.
- Never weaken, skip or delete a test to get a green gate. Never write a number by hand into
  README, docs or UI: figures come from generated files under `evidence/`.
- Tests make no network calls except to services the harness itself starts on localhost.

## Text

README, docs, commit messages, code comments and UI copy are plain and factual. No em dashes,
no emojis, no marketing words. `tools/check_text.py` checks tracked files as part of `make lint`.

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
