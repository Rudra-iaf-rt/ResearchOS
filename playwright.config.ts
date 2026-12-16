import { defineConfig, devices } from "@playwright/test";

/**
 * Browser cutover E2E (Phase 8.1 WP-4).
 *
 * The API and Vite dev server are real processes. CORS is enabled for the Vite
 * origin, and the app is pointed at the API through the same `VITE_*` variables
 * a deployment would use, so the real transport selector chooses the cutover
 * adapter. The database is a dedicated E2E database prepared by
 * `npm run test:e2e:prepare`; the live `researchos` database is not used.
 */
const DATABASE_URL =
  process.env.RESEARCHOS_E2E_DATABASE_URL ??
  "postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp4_e2e";
const WORKSPACE_ID =
  process.env.RESEARCHOS_E2E_WORKSPACE_ID ??
  "0192f5c0-0000-7000-8000-000000000002";
const OTHER_WORKSPACE_ID = "0192f5c0-0000-7000-8000-000000000003";
const OTHER_WEB_PORT = Number(process.env.RESEARCHOS_E2E_OTHER_WEB_PORT ?? 5175);
const OTHER_WEB_URL = `http://127.0.0.1:${OTHER_WEB_PORT}`;
const LOCAL_WEB_PORT = Number(process.env.RESEARCHOS_E2E_LOCAL_WEB_PORT ?? 5176);
const LOCAL_WEB_URL = `http://127.0.0.1:${LOCAL_WEB_PORT}`;
const API_PORT = Number(process.env.RESEARCHOS_E2E_API_PORT ?? 8011);
const WEB_PORT = Number(process.env.RESEARCHOS_E2E_WEB_PORT ?? 5174);
const API_URL = `http://127.0.0.1:${API_PORT}`;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    channel: process.env.CI ? undefined : "chrome",
    baseURL: WEB_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [
    { name: "chrome-cutover", testIgnore: "**/local-*.spec.ts" },
    { name: "chrome-local", testMatch: "**/local-*.spec.ts", use: { baseURL: LOCAL_WEB_URL } },
  ],
  webServer: [
    {
      command: `npm run dev -- --host 127.0.0.1 --port ${LOCAL_WEB_PORT} --strictPort`,
      url: LOCAL_WEB_URL,
      reuseExistingServer: false,
      timeout: 120_000,
      env: { VITE_SERVER_AUTHORITATIVE: "false", VITE_BACKEND_SHADOW_READ: "false" },
    },
    {
      command: `python -m uvicorn app.main:app --no-proxy-headers --host 127.0.0.1 --port ${API_PORT}`,
      cwd: "backend",
      url: `${API_URL}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        RESEARCHOS_ASSISTANT_PROVIDER: "local",
        RESEARCHOS_ENVIRONMENT: "development",
        RESEARCHOS_DATABASE_URL: DATABASE_URL,
        RESEARCHOS_DEV_PRINCIPAL_ENABLED: "true",
        RESEARCHOS_DEV_IDENTITY_AUTOPROVISION:
          process.env.RESEARCHOS_E2E_DEV_IDENTITY_AUTOPROVISION ?? "true",
        RESEARCHOS_DEV_WORKSPACE_ID: WORKSPACE_ID,
        RESEARCHOS_DEV_WORKSPACE_IDS: JSON.stringify([WORKSPACE_ID, OTHER_WORKSPACE_ID]),
        RESEARCHOS_CORS_ALLOWED_ORIGINS: `${WEB_URL},${OTHER_WEB_URL}`,
        RESEARCHOS_LOG_LEVEL: "WARNING",
        RESEARCHOS_OPERATIONS_ENABLED: "true",
        RESEARCHOS_LOG_FORMAT: "console",
      },
    },
    ...[
      { port: WEB_PORT, url: WEB_URL, workspace: WORKSPACE_ID },
      { port: OTHER_WEB_PORT, url: OTHER_WEB_URL, workspace: OTHER_WORKSPACE_ID },
    ].map(({ port, url, workspace }) => ({
      command: `npm run dev -- --host 127.0.0.1 --port ${port} --strictPort`,
      url,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        VITE_SERVER_AUTHORITATIVE: "true",
        VITE_CUTOVER_BASE_URL: API_URL,
        VITE_CUTOVER_WORKSPACE_ID: workspace,
      },
    })),
  ],
});
