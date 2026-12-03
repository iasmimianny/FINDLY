import { defineConfig, devices } from "@playwright/test";

/**
 * E2E do contrato antifraude do mural.
 *
 * Pré-requisitos:
 * - stack Findly rodando (por padrão `http://localhost:3000` no front e
 *   `http://localhost:8000` no Django);
 * - dados demo carregados: `docker compose exec -T web python manage.py seed_demo`.
 *
 * Rode com `npm run test:e2e`. Para outro alvo:
 * `E2E_BASE_URL=http://localhost:3001 npm run test:e2e`.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 1 : undefined,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  outputDir: "test-results",
  reporter: process.env.CI
    ? [["github"], ["html", { open: "never" }]]
    : [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
