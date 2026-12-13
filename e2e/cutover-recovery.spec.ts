import { expect, test } from "@playwright/test";

const workspace = process.env.RESEARCHOS_E2E_WORKSPACE_ID
  ?? "0192f5c0-0000-7000-8000-000000000002";
const api = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}/api/v1`;
const projects = `${api}/workspaces/${workspace}/projects`;
const headers = { "X-Workspace-Id": workspace };

test("stale project edits preserve the draft and a failed connection recovers", async ({
  page, request,
}) => {
  const marker = Date.now();
  const original = `Recovery fixture ${marker}`;
  const serverEdit = `Concurrent edit ${marker}`;
  const draft = `Reapplied draft ${marker}`;
  const created = await request.post(projects, {
    headers,
    data: {
      title: original,
      description: "A synthetic project that exercises stale edits and request recovery.",
      startDate: "2026-12-01",
      targetDate: "2027-01-01",
    },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  const record = (await created.json()) as { id: string; version: number };
  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL("**/app");
  await page.goto("/app/projects");
  await page.getByRole("link", { name: original }).click();
  await page.getByRole("button", { name: "Edit project" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Project title").fill(draft);

  const changed = await request.patch(`${projects}/${record.id}`, {
    headers: { ...headers, "If-Match": `"${record.version}"` },
    data: { title: serverEdit },
  });
  expect(changed.ok(), await changed.text()).toBeTruthy();
  const save = dialog.getByRole("button", { name: "Save changes" });
  const conflict = page.waitForResponse((response) =>
    response.url().endsWith("/batch-mutations") && response.request().method() === "POST",
  );
  await save.click();
  expect((await conflict).status()).toBe(409);
  await expect(page.getByText(/unsaved changes were kept/i)).toBeVisible();
  await expect(dialog.getByLabel("Project title")).toHaveValue(draft);
  const current = await request.get(`${projects}/${record.id}`, { headers });
  expect((await current.json()).title).toBe(serverEdit);

  await page.reload();
  await expect(page.getByRole("heading", { name: serverEdit })).toBeVisible();
  await page.getByRole("button", { name: "Edit project" }).click();
  await dialog.getByLabel("Project title").fill(draft);
  await page.route("**/batch-mutations", (route) => route.abort("connectionfailed"));
  await save.click();
  await expect(page.getByText("Could not save the project")).toBeVisible();
  await expect(dialog.getByLabel("Project title")).toHaveValue(draft);
  await page.unroute("**/batch-mutations");
  await save.click();
  await expect(page.getByRole("heading", { name: draft })).toBeVisible();
  const recovered = await request.get(`${projects}/${record.id}`, { headers });
  expect((await recovered.json()).title).toBe(draft);
});
