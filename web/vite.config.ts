import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { guide } from "./scripts/guide.ts";
import { landingEvidence } from "./scripts/landing-evidence.ts";
import { PAGE_FILES, pageHeads } from "./scripts/pages.ts";
import { prerender } from "./scripts/prerender.ts";

const EVIDENCE = "../evidence";
const GUIDE = "../docs/BEGINNERS.md";

const TESTS = "src/**/*.test.{ts,tsx}";
/** Tests of modules that never touch the page. A page for each file is a third of the time of a run. */
const TESTS_WITHOUT_A_PAGE = [
  "src/cost/model.test.ts",
  "src/data/data.test.ts",
  "src/design/contrast.test.ts",
  "src/format/format.test.ts",
  "src/state/*.test.ts",
  "src/testing/hookPolicy.test.ts",
];

export default defineConfig({
  plugins: [
    react(),
    pageHeads(),
    landingEvidence(EVIDENCE),
    guide(GUIDE),
    prerender({ evidence: EVIDENCE, guide: GUIDE }),
  ],
  build: {
    target: "es2023",
    sourcemap: false,
    assetsInlineLimit: 0,
    rolldownOptions: { input: PAGE_FILES },
  },
  test: {
    testTimeout: 30_000,
    projects: [
      {
        extends: true,
        test: {
          name: "page",
          environment: "jsdom",
          include: [TESTS],
          exclude: TESTS_WITHOUT_A_PAGE,
          setupFiles: ["src/testing/setup.ts"],
        },
      },
      { extends: true, test: { name: "plain", environment: "node", include: TESTS_WITHOUT_A_PAGE } },
    ],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        "src/generated/**",
        "src/**/main.tsx",
        "src/**/prerender.tsx",
        "src/**/testing/**",
        "src/**/*.test.{ts,tsx}",
        "src/**/*.d.ts",
      ],
      reporter: ["text-summary", "json-summary"],
      thresholds: { lines: 80, statements: 80, branches: 80, functions: 80 },
    },
  },
});
