// Every React hook the app calls besides useStore, with the reason it is there. The lint rule
// tidewater/hooks-from-allow-list fails on a hook call that has no entry here, so a new hook is a
// decision someone writes down, not a habit. State belongs in the store and derived data in its
// selectors; see CONTRIBUTING.md.
//
// file: path under web/, or "*" for a hook any component may call.

/** @type {readonly { hook: string, file: string, reason: string }[]} */
export const HOOK_ALLOW_LIST = [
  {
    hook: "useRenderer",
    file: "*",
    reason: "The shared renderer hook: connects an element to code that draws, outside React.",
  },
  {
    hook: "useCallback",
    file: "src/water/useRenderer.ts",
    reason: "The body of useRenderer: keeps the ref callback, so that React attaches a renderer only once.",
  },
  {
    hook: "useProgram",
    file: "src/water/gpu.ts",
    reason: "Not a hook: the WebGL call that selects a shader program, which the rule takes for one.",
  },
  {
    hook: "useController",
    file: "*",
    reason: "Reads the one controller from context. It holds no state and derives nothing.",
  },
  {
    hook: "useContext",
    file: "src/app/controller.ts",
    reason: "The body of useController: the controller is passed down by context.",
  },
  {
    hook: "useContext",
    file: "src/state/external.ts",
    reason: "The body of useStore: the store is passed down by context, so tests can supply their own.",
  },
  {
    hook: "useSyncExternalStore",
    file: "src/state/external.ts",
    reason: "The body of useStore: the one subscription of React to the external store.",
  },
  {
    hook: "useContext",
    file: "src/hero/HeroCanvas.tsx",
    reason: "The canvas binding subscribes to the store itself, outside React, so it needs the store object.",
  },
  {
    hook: "useRef",
    file: "src/hero/HeroCanvas.tsx",
    reason: "Handles on the canvas and the ripple overlay, which the binding draws into.",
  },
  {
    hook: "useEffect",
    file: "src/hero/HeroCanvas.tsx",
    reason: "The one effect of the app: attaches the canvas binding and detaches it on cleanup.",
  },
  {
    hook: "useId",
    file: "src/design/components.tsx",
    reason: "Ids that tie a label, a tooltip or a caption to its control for assistive technology.",
  },
  {
    hook: "useId",
    file: "src/cost/WhatIfPanel.tsx",
    reason: "Ids for the label of the operation select and for the SVG filter behind the chart label.",
  },
  {
    hook: "useId",
    file: "src/hero/HeroView.tsx",
    reason: "Id that ties the label of the scenario picker to its select.",
  },
];
