import { expect, test } from "@playwright/test";

const workspaceA =
  process.env.RESEARCHOS_E2E_WORKSPACE_ID ?? "0192f5c0-0000-7000-8000-000000000002";
const workspaceB = "0192f5c0-0000-7000-8000-000000000003";
const originA = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_WEB_PORT ?? "5174"}`;
const originB = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_OTHER_WEB_PORT ?? "5175"}`;
const api = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}/api/v1`;
const demoKey = "researchos.demo.db.v1";
const demoData = "existing local-only data";
const projectsUrl = (workspace: string) => `${api}/workspaces/${workspace}/projects`;

test("two browser sessions sync their own workspace across reloads", async ({
  browser,
  request,
}) => {
  const mark = Date.now();
  const titleA = `WP5 workspace A ${mark}`;
  const titleB = `WP5 workspace B ${mark}`;
  const updated = `WP5 updated A ${mark}`;

  async function createProject(workspace: string, title: string) {
    const response = await request.post(projectsUrl(workspace), {
      headers: { "X-Workspace-Id": workspace },
      data: {
        title,
        description: "Workspace sync verification",
        status: "active",
        startDate: "2026-12-13",
        targetDate: "2027-01-13",
      },
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    return (await response.json()) as { id: string; version: number };
  }

  const projectA = await createProject(workspaceA, titleA);
  await createProject(workspaceB, titleB);
  const first = await browser.newContext({
    storageState: {
      cookies: [],
      origins: [{ origin: originA, localStorage: [{ name: demoKey, value: demoData }] }],
    },
  });
  try {
    const pageA = await first.newPage();
    await pageA.goto(`${originA}/login`);
    await pageA.getByRole("button", { name: /Open demo workspace/i }).click();
    await pageA.waitForURL("**/app");
    await pageA.goto(`${originA}/app/projects`);
    await expect(pageA.getByRole("link", { name: titleA })).toBeVisible();
    await expect(pageA.getByRole("link", { name: titleB })).toHaveCount(0);

    // Simulate a same-origin redeploy configured for B. A's storage is available
    // to B, so its distinct Vite origin cannot mask a storage key collision.
    const { origins } = await first.storageState();
    const savedA = origins.find(({ origin }) => origin === originA);
    const transferred = savedA?.localStorage.filter(
      ({ name }) => name === demoKey || name.startsWith("researchos.cutover."),
    ) ?? [];
    expect(transferred.some(({ name }) => name.startsWith("researchos.cutover.mirror"))).toBe(true);
    const second = await browser.newContext({
      storageState: {
        cookies: [],
        origins: [{ origin: originB, localStorage: transferred }],
      },
    });
    try {
      const pageB = await second.newPage();
      await pageB.goto(`${originB}/login`);
      await pageB.getByRole("button", { name: /Open demo workspace/i }).click();
      await pageB.waitForURL("**/app");
      await pageB.goto(`${originB}/app/projects`);
      await expect(pageB.getByRole("link", { name: titleB })).toBeVisible();
      await expect(pageB.getByRole("link", { name: titleA })).toHaveCount(0);

      const foreign = await pageB.evaluate(
        async ({ url, workspace }) =>
          (await fetch(url, { headers: { "X-Workspace-Id": workspace } })).status,
        { url: `${api}/workspaces/${workspaceA}/sync/snapshot`, workspace: workspaceB },
      );
      expect(foreign).toBe(404);

      const patch = await request.patch(`${projectsUrl(workspaceA)}/${projectA.id}`, {
        headers: { "X-Workspace-Id": workspaceA, "If-Match": `"${projectA.version}"` },
        data: { title: updated },
      });
      expect(patch.ok(), await patch.text()).toBeTruthy();
      const pulled = pageA.waitForResponse((response) =>
        response.url().includes(`/workspaces/${workspaceA}/sync?cursor=`),
      );
      await pageA.reload();
      expect((await pulled).ok()).toBeTruthy();
      await expect(pageA.getByRole("link", { name: updated })).toBeVisible();

      await pageB.reload();
      await expect(pageB.getByRole("link", { name: titleB })).toBeVisible();
      await expect(pageB.getByRole("link", { name: updated })).toHaveCount(0);
      const after = (await second.storageState()).origins.find(({ origin }) => origin === originB);
      const storage = new Map(after?.localStorage.map(({ name, value }) => [name, value]));
      expect(storage.get(demoKey)).toBe(demoData);
      for (const { name, value } of transferred) {
        if (name.startsWith("researchos.cutover.")) expect(storage.get(name)).toBe(value);
      }
    } finally {
      await second.close();
    }
  } finally {
    await first.close();
  }
});
