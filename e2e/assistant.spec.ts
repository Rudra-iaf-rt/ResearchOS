import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";

async function uploadAndProcess(
  request: APIRequestContext,
  api: string,
  headers: Record<string, string>,
  name: string,
  text: string,
) {
  const upload = await request.post(`${api}/files/upload`, {
    headers,
    multipart: { file: { name, mimeType: "text/plain", buffer: Buffer.from(text) } },
  });
  expect(upload.status(), await upload.text()).toBe(201);
  const file = (await upload.json()) as { id: string };
  const processed = await request.post(`${api}/document-intelligence/files/${file.id}/runs`, {
    headers,
  });
  expect(processed.status(), await processed.text()).toBe(201);
  return file.id;
}

test("answers from a selected stored document and opens its evidence", async ({ page, request }) => {
  const workspace = process.env.RESEARCHOS_E2E_WORKSPACE_ID ?? "0192f5c0-0000-7000-8000-000000000002";
  const api = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}/api/v1/workspaces/${workspace}`;
  const token = `quartz${Date.now()}`;
  const text = `The ${token} calibration ran at 7 megahertz.`;
  const name = `${token}.txt`;
  const headers = { "X-Workspace-Id": workspace };
  const upload = await request.post(`${api}/files/upload`, {
    headers, multipart: { file: { name, mimeType: "text/plain", buffer: Buffer.from(text) } },
  });
  expect(upload.status(), await upload.text()).toBe(201);
  const file = await upload.json() as { id: string };
  const processed = await request.post(`${api}/document-intelligence/files/${file.id}/runs`, { headers });
  expect(processed.status(), await processed.text()).toBe(201);
  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL("**/app");
  await page.goto("/app/assistant");
  const provider = page.getByRole("region", { name: "Assistant provider status" });
  await expect(provider).toContainText("Extractive");
  await expect(provider).toContainText("local-extractive");
  await expect(provider).toContainText("Streaming");
  await expect(provider).toContainText("Server cancellation");
  await page.getByLabel("Conversation title").fill(`Calibration ${token}`);
  await page.getByLabel("Find processed documents").fill(token);
  await page.getByRole("checkbox", { name, exact: true }).check();
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByLabel("Question").fill(`What frequency did the ${token} calibration use?`);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText(text, { exact: false })).toBeVisible();
  await page.getByRole("button", { name: `[1] ${name}, page 1` }).click();
  await expect(page.getByRole("region", { name: "Source evidence" })).toContainText(text);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("region", { name: "Source evidence" })).toHaveCount(0);
  await page.getByRole("button", { name: "Save answer" }).click();
  await expect(page.getByRole("button", { name: "Saved", exact: true })).toBeDisabled();
  const saved = page.getByRole("complementary", { name: "Research conversations" });
  await saved.getByRole("button", { name: `Calibration ${token}`, exact: true }).last().click();
  await page.getByLabel("Personal notes").fill("Checked the original source.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved answer updated.")).toBeVisible();
});

test("shows both sides of conflicting sources and manages the saved answer lifecycle", async ({
  page,
  request,
}) => {
  const workspace = process.env.RESEARCHOS_E2E_WORKSPACE_ID ?? "0192f5c0-0000-7000-8000-000000000002";
  const api = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}/api/v1/workspaces/${workspace}`;
  const token = `cobalt${Date.now()}`;
  const nameA = `${token}-a.txt`;
  const nameB = `${token}-b.txt`;
  const textA = `The ${token} sensor operated at 7 megahertz.`;
  const textB = `The ${token} sensor operated at 41 megahertz.`;
  const headers = { "X-Workspace-Id": workspace };
  await uploadAndProcess(request, api, headers, nameA, textA);
  await uploadAndProcess(request, api, headers, nameB, textB);
  const projectTitle = `Topic ${token}`;
  const projectResponse = await request.post(`${api}/projects`, {
    headers,
    data: {
      title: projectTitle,
      description: "Synthetic topic for a saved assistant answer.",
      startDate: "2026-12-01",
      targetDate: "2027-01-01",
    },
  });
  expect(projectResponse.ok(), await projectResponse.text()).toBeTruthy();

  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL("**/app");
  await page.goto("/app/assistant");
  await page.getByLabel("Conversation title").fill(`Conflict ${token}`);
  await page.getByLabel("Find processed documents").fill(token);
  await page.getByRole("checkbox", { name: nameA, exact: true }).check();
  await page.getByRole("checkbox", { name: nameB, exact: true }).check();
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByLabel("Question").fill(`What frequency did the ${token} sensor operate at?`);
  await page.getByRole("button", { name: "Ask", exact: true }).click();

  const conflicts = page.getByRole("region", { name: "Conflicting evidence" });
  await expect(conflicts).toBeVisible();
  await expect(conflicts).toContainText("Direct contradiction");
  await expect(conflicts).toContainText("7 megahertz");
  await expect(conflicts).toContainText("41 megahertz");
  await expect(conflicts).toContainText(/No resolution was inferred/);

  await conflicts.getByRole("button", { name: "Inspect side 1 source evidence" }).click();
  const sourceRegion = page.getByRole("region", { name: "Source evidence" });
  await expect(sourceRegion).toContainText("7 megahertz");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("region", { name: "Source evidence" })).toHaveCount(0);
  await conflicts.getByRole("button", { name: "Inspect side 2 source evidence" }).click();
  await expect(page.getByRole("region", { name: "Source evidence" })).toContainText("41 megahertz");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("region", { name: "Source evidence" })).toHaveCount(0);

  await page.getByRole("button", { name: "Save answer" }).click();
  await expect(page.getByRole("button", { name: "Saved", exact: true })).toBeDisabled();
  const saved = page.getByRole("complementary", { name: "Research conversations" });
  await saved.getByRole("button", { name: `Conflict ${token}`, exact: true }).last().click();
  await expect(page.getByRole("heading", { name: "Saved answer", exact: true })).toBeVisible();

  await expect(page.getByRole("option", { name: projectTitle })).toBeAttached();
  await page.getByLabel("Saved answer title").fill(`Updated ${token}`);
  await page.getByLabel("Personal notes").fill("Checked both conflicting sources.");
  await page.getByLabel("Research topic (project)").selectOption({ label: projectTitle });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved answer updated.")).toBeVisible();
  await expect(saved.getByRole("button", { name: `Updated ${token}`, exact: true })).toBeVisible();
  await expect(saved.getByText(projectTitle)).toBeVisible();

  await page.getByRole("button", { name: "Archive", exact: true }).click();
  await expect(page.getByText("Saved answer archived.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Unarchive" })).toBeVisible();

  await page.getByRole("button", { name: "Delete answer" }).click();
  await expect(
    page.getByText("Saved answer moved to Trash. It can be restored within 30 days."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Restore answer" })).toBeVisible();
  await page.getByRole("button", { name: "Delete permanently" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "This saved answer is still within the Trash retention period.",
  );
  await expect(page.getByRole("heading", { name: "Saved answer", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Restore answer" }).click();
  await expect(page.getByText("Saved answer restored.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete answer" })).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("researchos-answer.json");
});

test("assistant page passes serious axe rules and fits responsive viewports", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000);
  const workspace = process.env.RESEARCHOS_E2E_WORKSPACE_ID ?? "0192f5c0-0000-7000-8000-000000000002";
  const api = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}/api/v1/workspaces/${workspace}`;
  const token = `a11y${Date.now()}`;
  const name = `${token}.txt`;
  const text = `The ${token} assay measured 5 millimolar.`;
  const headers = { "X-Workspace-Id": workspace };
  await uploadAndProcess(request, api, headers, name, text);

  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL("**/app");
  await page.goto("/app/assistant");
  await expect(page.getByRole("region", { name: "Assistant provider status" })).toContainText(
    "Extractive",
  );
  await page.getByLabel("Conversation title").fill(`A11y ${token}`);
  await page.getByLabel("Find processed documents").fill(token);
  await page.getByRole("checkbox", { name, exact: true }).check();
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByLabel("Question").fill(`What did the ${token} assay measure?`);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText(text, { exact: false })).toBeVisible();

  const results: Record<string, { serious: string[] }> = {};
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect
      .poll(async () =>
        page.evaluate(() => {
          const scope = globalThis as unknown as {
            innerWidth: number;
            document: {
              querySelector(selector: string): {
                getBoundingClientRect(): { left: number; right: number };
                scrollWidth: number;
                clientWidth: number;
              } | null;
            };
          };
          const main = scope.document.querySelector("main");
          if (!main) return false;
          const bounds = main.getBoundingClientRect();
          return (
            bounds.left >= -1 &&
            bounds.right <= scope.innerWidth + 1 &&
            main.scrollWidth <= main.clientWidth + 1
          );
        }),
      )
      .toBe(true);
    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    await test.info().attach(`axe-assistant-${width}.json`, {
      body: JSON.stringify(violations, null, 2),
      contentType: "application/json",
    });
    results[String(width)] = {
      serious: violations
        .filter((item) => item.impact === "serious" || item.impact === "critical")
        .map(
          (item) =>
            `${item.id}: ${item.nodes
              .slice(0, 4)
              .map((node) => node.target.join(" "))
              .join(" | ")}`,
        ),
    };
  }
  expect(results).toEqual({
    "390": { serious: [] },
    "768": { serious: [] },
    "1280": { serious: [] },
  });
});
