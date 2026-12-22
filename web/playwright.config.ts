import { defineConfig } from "@playwright/test";

// Another process may hold the default preview port; set TIDEWATER_E2E_PORT to use a different one.
const port = Number(process.env.TIDEWATER_E2E_PORT ?? "4173");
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
  // The budget measurements run first and one at a time, so this suite's own browsers do not
  // compete with the timing it measures.
  // The water specs run on their own page: src/water/testing/playwright.config.ts.
  projects: [
    { name: "budgets", testMatch: /budgets\.spec\.ts/, fullyParallel: false },
    { name: "pages", testIgnore: [/budgets\.spec\.ts/, "water*.spec.ts"], dependencies: ["budgets"] },
  ],
  webServer: {
    command: `npx vite preview --port ${port} --strictPort --host 127.0.0.1`,
    url: origin,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
