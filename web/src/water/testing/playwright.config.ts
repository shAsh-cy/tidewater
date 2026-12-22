// Runs web/e2e/water*.spec.ts against the test page of the water:
//   npx playwright test -c src/water/testing/playwright.config.ts
import { defineConfig } from "@playwright/test";

// Another process may hold the port; set TIDEWATER_WATER_PORT to use a different one.
const port = Number(process.env.TIDEWATER_WATER_PORT ?? "4183");
const origin = `http://127.0.0.1:${port}`;
const config = "src/water/testing/vite.config.ts";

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
    command: `npx vite build -c ${config} && npx vite preview -c ${config} --port ${port} --strictPort --host 127.0.0.1`,
    cwd: "../../..",
    url: origin,
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
