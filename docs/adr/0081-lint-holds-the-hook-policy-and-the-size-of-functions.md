# 0081: Lint holds the hook policy and the size of functions

Status: accepted

## Context

`CONTRIBUTING.md` states the hook policy of the web app in prose: state is read through
`useStore(selector)`, data is derived in selectors, and an effect is only for something outside
React and carries a reason. The final audits found eight `useMemo` calls that derived data in
components, and 25 functions above the size the standard allows (cyclomatic complexity 10, 40
lines). Nothing failed when they were written, because only a reviewer was checking.

## Decision

- **A hook other than `useStore` needs an entry in an allow-list.** The local lint rule
  `tidewater/hooks-from-allow-list` (`web/eslint/hook-policy.js`) fails on a call of any function
  named like a hook unless `web/eslint/hook-allow-list.js` lists that hook for that file, with a
  reason. An entry with a blank reason does not count. `useController` is listed for every file:
  it reads the controller from context and holds no state.
- **An effect needs a reason.** The rule `tidewater/effect-needs-reason` fails on `useEffect`,
  `useLayoutEffect` or `useInsertionEffect` without a comment directly above it that starts with
  `Reason:`. The `react-hooks` rules stay on.
- **Size is a lint error.** ESLint `complexity` (10) and `max-lines-per-function` (40, blank
  lines and comments not counted) apply to `web/src` outside tests and test support.
- **Derived data has two homes.** What depends on the state is a selector in
  `web/src/state/selectors.ts`; a selector that returns a list keeps the last one it computed, so
  readers of the same state get the same object (`heroChanged`). What depends on one document
  only is a function with a cache keyed on the document object (`scenarioFacts` in
  `web/src/hero/layout.ts`, a `WeakMap`), so it lives exactly as long as the document.
- **The canvas has one effect and no logic in it.** `HeroCanvas` creates a `CanvasBinding`, a
  plain class, and the effect attaches it and returns its detach function.

After this change the app calls, outside `useStore` and `useController`: `useId` six times,
`useContext` three times, `useRef` twice, `useEffect` once, `useSyncExternalStore` once, and no
`useMemo`, `useCallback` or `useState`.

## Rejected alternatives

- `no-restricted-syntax` with a selector per hook. It cannot carry a reason per entry and it
  needs an override block per file, so the list of exceptions would be spread over the config.
- A published plugin for hook restrictions. No runtime or build dependency is added for a rule
  of 40 lines.
- Counting tests under the size limits. A table of cases is long by nature, and splitting it
  hides the cases from each other.
- `useMemo` with the selectors kept in components. It caches per component instance, so two
  readers compute twice, and the renderer, which is outside React, cannot use it at all.
