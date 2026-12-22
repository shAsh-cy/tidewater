// Runs web/e2e/water*.spec.ts against the test page of the water:
//   npx playwright test -c src/water/testing/playwright.config.ts
import { defineConfig } from "@playwright/test";

// A run of a gate has its own port and its own copy of the built page (see the Makefile).
const port = Number(process.env.TIDEWATER_WATER_PORT ?? "4183");
const pageDir = process.env.TIDEWATER_WATER_DIR;
const origin = `http://127.0.0.1:${port}`;
const options = `-c src/water/testing/vite.config.ts${pageDir === undefined ? "" : ` --outDir "${pageDir}"`}`;

export default defineConfig({
  testDir: "../../../e2e",
  testMatch: "water*.spec.ts",
  outputDir: "../../../test-results/water",
  // Software rendering on a loaded machine is slow; no test here depends on real time.
  timeout: 180_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: origin, viewport: { width: 1040, height: 600 } },
  webServer: {
    command: `npx vite build ${options} && npx vite preview ${options} --port ${port} --strictPort --host 127.0.0.1`,
    cwd: "../../..",
    url: origin,
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
