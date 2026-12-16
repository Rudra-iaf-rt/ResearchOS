import { expect, test } from "@playwright/test";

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
  await page.getByLabel("Conversation title").fill(`Calibration ${token}`);
  await page.getByLabel("Find processed documents").fill(token);
  await page.getByRole("checkbox", { name, exact: true }).check();
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByLabel("Question").fill(`What frequency did the ${token} calibration use?`);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText(text, { exact: false })).toBeVisible();
  await page.getByRole("button", { name: `[1] ${name}, page 1` }).click();
  await expect(page.getByRole("region", { name: "Source evidence" })).toContainText(text);
  await page.getByRole("button", { name: "Save answer" }).click();
  await expect(page.getByRole("button", { name: "Saved", exact: true })).toBeDisabled();
  const saved = page.getByRole("complementary", { name: "Research conversations" });
  await saved.getByRole("button", { name: `Calibration ${token}`, exact: true }).last().click();
  await page.getByLabel("Personal notes").fill("Checked the original source.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved answer updated.")).toBeVisible();

});
