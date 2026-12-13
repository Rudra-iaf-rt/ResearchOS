import { expect, test } from "@playwright/test";

/**
 * Phase 8.1 WP-4 browser cutover evidence.
 *
 * The app is served by Vite with `VITE_SERVER_AUTHORITATIVE` configured, so the
 * real selector in `src/services/transport/index.ts` chooses the HTTP facade.
 * A user interaction in Chrome must therefore commit a row to the backend
 * through a credentialed cross-origin request, and that row must be visible to
 * a direct server query afterwards.
 */

const WORKSPACE_ID =
  process.env.RESEARCHOS_E2E_WORKSPACE_ID ??
  "0192f5c0-0000-7000-8000-000000000002";
const API_URL = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}`;
const WEB_ORIGIN = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_WEB_PORT ?? "5174"}`;

function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

test("a browser-created project is written through cutover, survives reload, and is CORS-visible", async ({
  page,
  request,
}) => {
  const title = `WP-4 browser E2E ${Date.now()}`;

  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL(/\/app$/);

  await page.goto("/app/projects");
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();

  const batchPromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().includes(`/api/v1/workspaces/${WORKSPACE_ID}/batch-mutations`),
    { timeout: 60_000 },
  );

  await page.getByRole("button", { name: /New project/i }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Project title").fill(title);
  await dialog
    .getByLabel("Description")
    .fill("Created by the WP-4 browser cutover test.");
  await dialog.getByRole("button", { name: "Create project" }).click();

  const batchResponse = await batchPromise;
  expect(batchResponse.status()).toBe(200);

  // The browser only delivers a cross-origin response after a successful
  // preflight, so these headers prove the configured allow-list was used.
  const headers = batchResponse.headers();
  expect(headers["access-control-allow-origin"]).toBe(WEB_ORIGIN);
  expect(headers["access-control-allow-credentials"]).toBe("true");

  const batchBody = (await batchResponse.json()) as {
    results: Array<{
      collection: string;
      op: string;
      id: string;
      clientRef?: string | null;
    }>;
  };
  const projectResult = batchBody.results.find(
    (result) => result.collection === "projects" && result.op === "create",
  );
  expect(projectResult, "the batch must create a server project").toBeTruthy();

  await expect(
    page.getByRole("link", { name: new RegExp(escapeRegex(title)) }),
  ).toBeVisible();

  // Direct server read: independent of the browser's local mirror.
  const listResponse = await request.get(
    `${API_URL}/api/v1/workspaces/${WORKSPACE_ID}/projects`,
    {
      headers: { "X-Workspace-Id": WORKSPACE_ID },
      params: { search: title, pageSize: 100 },
    },
  );
  expect(listResponse.ok()).toBeTruthy();
  const listBody = (await listResponse.json()) as {
    items: Array<{ id: string; title: string; version: number }>;
  };
  const serverRow = listBody.items.find((item) => item.title === title);
  expect(serverRow, "the server must return the browser-created project").toBeTruthy();
  expect(serverRow?.id).toBe(projectResult?.id);

  const detailResponse = await request.get(
    `${API_URL}/api/v1/workspaces/${WORKSPACE_ID}/projects/${serverRow?.id}`,
    { headers: { "X-Workspace-Id": WORKSPACE_ID } },
  );
  expect(detailResponse.ok()).toBeTruthy();
  expect(detailResponse.headers()["etag"]).toBe(`"${serverRow?.version}"`);

  // Reload the application: the project remains part of the workspace.
  await page.reload();
  await expect(
    page.getByRole("link", { name: new RegExp(escapeRegex(title)) }),
  ).toBeVisible({ timeout: 30_000 });
});
