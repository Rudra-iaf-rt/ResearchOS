import { expect, test } from "@playwright/test";

test("operations dashboard displays verified database signals on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const api = `http://127.0.0.1:${process.env.RESEARCHOS_E2E_API_PORT ?? "8011"}/api/v1/operations`;
  const response = await page.goto(`${api}/dashboard`);
  expect(response?.status()).toBe(200);
  await expect(page.getByRole("heading", { name: "Operations", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Active alerts" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Operational metrics" })).toBeVisible();
  await expect(page.getByText("Database signals", { exact: true }).locator("..")).toContainText(
    "Available",
  );
  await expect(page.locator(".overview")).toHaveCSS("display", "grid");
  const table = await page.getByRole("table", { name: "Operational metrics" }).boundingBox();
  expect(table).not.toBeNull();
  expect(table!.x + table!.width).toBeLessThanOrEqual(390);
  await page.getByRole("link", { name: "JSON status" }).click();
  await expect(page.locator("body")).toContainText('"database_signals_available":1');
});
