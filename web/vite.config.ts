import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { landingEvidence } from "./scripts/landing-evidence.ts";
import { prerender } from "./scripts/prerender.ts";

export default defineConfig({
  plugins: [react(), landingEvidence("../evidence"), prerender("../evidence")],
  build: {
    target: "es2023",
    sourcemap: false,
    assetsInlineLimit: 0,
    rolldownOptions: { input: ["index.html", "explore/index.html"] },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/testing/setup.ts"],
    testTimeout: 30_000,
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        "src/generated/**",
        "src/main.tsx",
        "src/landing/main.tsx",
        "src/landing/prerender.tsx",
        "src/**/testing/**",
        "src/**/*.test.{ts,tsx}",
        "src/**/*.d.ts",
      ],
      reporter: ["text-summary", "json-summary"],
      thresholds: { lines: 80, statements: 80, branches: 80, functions: 80 },
    },
  },
});
