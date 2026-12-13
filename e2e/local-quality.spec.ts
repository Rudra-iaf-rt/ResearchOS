import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function enterDemo(page: Page) {
  await page.goto("/login");
  await page.getByRole("button", { name: /Open demo workspace/i }).click();
  await page.waitForURL("**/app");
}

async function openPage(page: Page, route: string, heading: string | RegExp) {
  await page.goto(route);
  await expect(page.getByRole("heading", { name: heading, exact: true }).first()).toBeVisible();
}

async function expectNoSeriousViolations(page: Page, label: string) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  await test.info().attach(`axe-${label}.json`, {
    body: JSON.stringify(violations, null, 2),
    contentType: "application/json",
  });
  const failures = violations
    .filter((item) => item.impact === "serious" || item.impact === "critical")
    .map((item) => ({
      rule: item.id,
      elements: item.nodes.slice(0, 6).map((node) => node.target.join(" ")),
    }));
  expect(failures, label).toEqual([]);
}

for (const width of [390, 768, 1280]) {
  test(`responsive navigation, pages and project form at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await enterDemo(page);
    const menu = page.getByRole("button", { name: "Open navigation menu" });
    if (await menu.isVisible()) {
      await menu.click();
      await expect(page.getByRole("link", { name: "Projects", exact: true }).last()).toBeVisible();
      await page.keyboard.press("Escape");
    }
    await openPage(page, "/app/projects", "Projects");
    await expectNoSeriousViolations(page, `projects-${width}`);
    await page.getByRole("button", { name: /New project/i }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByLabel("Project title")).toBeVisible();
    const bounds = await dialog.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width + 1);
    await expectNoSeriousViolations(page, `project-dialog-${width}`);
    await page.keyboard.press("Escape");

    await openPage(page, "/app/experiments", "Experiments");
    const table = page.getByRole("table");
    if (await table.isVisible()) {
      const main = page.getByRole("main");
      const mainBounds = await main.boundingBox();
      expect(mainBounds!.x + mainBounds!.width).toBeLessThanOrEqual(width + 1);
    }
    await openPage(page, "/app/knowledge", "Knowledge graph");
    await expect(page.getByLabel("Filter knowledge graph by project")).toBeVisible();
    await expect(page.getByRole("button", { name: "Fit graph to view" })).toBeVisible();
  });
}

test("primary local research screens pass serious and critical axe rules", async ({ page }) => {
  test.setTimeout(150_000);
  await enterDemo(page);
  const routes = [
    ["/app/log", "Research log"],
    ["/app/tasks", "Tasks & milestones"],
    ["/app/experiments", "Experiments"],
    ["/app/hypotheses", "Hypotheses"],
    ["/app/reviews", "Reviews"],
    ["/app/trash", "Trash"],
    ["/app/import", "Import research data"],
    ["/app/settings/data", "Data & exports"],
    ["/app/knowledge", "Knowledge graph"],
  ] as const;
  const results: string[] = [];
  for (const [route, heading] of routes) {
    try {
      await openPage(page, route, heading);
      await expectNoSeriousViolations(page, heading);
    } catch (error) {
      results.push(`${route}: ${String(error)}`);
    }
  }
  expect(results).toEqual([]);
});

test("exports data, downloads a backup and restores a verified copy", async ({ page }) => {
  await enterDemo(page);
  await openPage(page, "/app/settings/data", "Data & exports");
  const exported = page.waitForEvent("download");
  await page.getByRole("button", { name: /Export JSON/i }).click();
  expect((await exported).suggestedFilename()).toMatch(/\.json$/i);
  await page.getByRole("tab", { name: "Backup" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Create backup" }).click();
  const backup = await download;
  expect(backup.suggestedFilename()).toMatch(/\.json$/i);
  await page.getByRole("tab", { name: "Restore" }).click();
  await page.locator('input[type="file"]').setInputFiles((await backup.path())!);
  await expect(page.getByText(/Checksum verified/)).toBeVisible();
  await page.getByRole("button", { name: "Merge into workspace" }).click();
  await expect(page.getByText(/Backup merged/i).first())
    .toBeVisible();
});
