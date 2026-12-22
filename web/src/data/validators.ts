// The rules of each kind of report document, from the schema. Each kind is a chunk of its own, so a
// page fetches the rules of what it shows. A new kind of document does not compile without an entry.
import type { Validators } from "./parse";

export const VALIDATORS: Validators = {
  summary: async () => (await import("../generated/validate-summary.js")).default,
  scenario: async () => (await import("../generated/validate-scenario.js")).default,
  matrix: async () => (await import("../generated/validate-matrix.js")).default,
  playback: async () => (await import("../generated/validate-playback.js")).default,
  cost: async () => (await import("../generated/validate-cost.js")).default,
  mutants: async () => (await import("../generated/validate-mutants.js")).default,
  benchmarks: async () => (await import("../generated/validate-benchmarks.js")).default,
  soak: async () => (await import("../generated/validate-soak.js")).default,
  bundle: async () => (await import("../generated/validate-bundle.js")).default,
};
