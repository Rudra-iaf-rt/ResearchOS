import { expect, test } from "@playwright/test";

test("processes a stored document and opens a search result's source page", async ({ page }) => {
  const token = `quartz${Date.now()}`;
  const filename = `evidence-${token}.txt`;
  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL("**/app");
  await page.goto("/app/files");
  await page.getByRole("button", { name: "Upload files", exact: true }).click();
  const upload = page.getByRole("dialog");
  await upload.locator('input[type="file"]').setInputFiles({
    name: filename,
    mimeType: "text/plain",
    buffer: Buffer.from(`Research objective: Measure the response of ${token}.`),
  });
  const uploaded = page.waitForResponse((response) =>
    response.url().endsWith("/files/upload") && response.request().method() === "POST"
  );
  await upload.getByRole("button", { name: /Upload 1 file/i }).click();
  const response = await uploaded;
  expect(response.status()).toBe(201);
  const file = await response.json() as { id: string };
  await upload.getByText("Stored", { exact: true }).waitFor();
  await page.goto(`/app/files?file=${file.id}`);
  const preview = page.getByRole("dialog");
  await preview.getByText("Document intelligence", { exact: true }).click();
  await preview.getByRole("button", { name: "Process document", exact: true }).click();
  await expect(preview.getByText(`Research objective: Measure the response of ${token}.`)).toBeVisible();
  await page.goto("/app/files");
  await page.getByRole("textbox", { name: "Search extracted documents" }).fill(token);
  await page.getByRole("button", { name: "Search documents" }).click();
  await page.getByRole("button", { name: "Extracted page 1" }).click();
  await expect(page.getByRole("button", { name: "Close source page" })).toBeVisible();
  await expect(page.getByText(`Research objective: Measure the response of ${token}.`).last()).toBeVisible();
});
