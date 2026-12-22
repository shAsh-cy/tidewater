import { defineConfig } from "@playwright/test";

// A run of a gate has its own port and its own copy of the built site (see the Makefile), so that
// two runs at once do not meet.
const port = Number(process.env.TIDEWATER_E2E_PORT ?? "4173");
const siteDir = process.env.TIDEWATER_SITE_DIR ?? "dist";
const origin = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "e2e",
  // Generous limits: the machine is shared, and a loaded machine must not turn into a false failure.
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: true,
  workers: 3,
  reporter: [["list"]],
  use: { baseURL: origin, viewport: { width: 1366, height: 768 } },
  // The budgets run last and one at a time, so that this suite's own browsers do not compete with
  // what they measure, and no other test waits for a measurement of the machine.
  // The water specs run on their own page: src/water/testing/playwright.config.ts.
  projects: [
    {
      name: "pages",
      testIgnore: [/budgets\.spec\.ts/, "water*.spec.ts", "frame-times.spec.ts", "screenshots.spec.ts"],
    },
    // A project of its own: a filter on the titles does not reach the projects that another depends on.
    { name: "screenshots", testMatch: "screenshots.spec.ts" },
    { name: "budgets", testMatch: /budgets\.spec\.ts/, fullyParallel: false, dependencies: ["pages"] },
    // The time between frames says something only on a quiet machine (docs/adr/0128).
    ...(process.env.TIDEWATER_FRAME_TIMES
      ? [{ name: "frame-times", testMatch: "frame-times.spec.ts", fullyParallel: false }]
      : []),
  ],
  webServer: {
    command: `npx vite preview --outDir "${siteDir}" --port ${port} --strictPort --host 127.0.0.1`,
    url: origin,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
