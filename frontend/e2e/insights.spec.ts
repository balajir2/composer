/**
 * insights.spec.ts — Insights page smoke tests.
 *
 * Tests:
 *   1. Admin opens /admin/insights, sees headline numbers, changes the range.
 *   2. A member opens /designer/insights and has no "Only my workflows" toggle.
 *
 * Requires: uvicorn + next dev running (or CI webServer config).
 */

import { test, expect } from "@playwright/test";
import { execSync } from "child_process";
import path from "path";
import { createTestUser, cleanupTestUsers } from "./fixtures/test-user";
import { loginAs } from "./fixtures/login";

test.afterEach(async () => {
  await cleanupTestUsers();
});

function promoteToAdmin(email: string): void {
  const scriptPath = path.join(__dirname, "..", "scripts", "promote_admin.py");
  const pythonBin =
    process.env.COMPOSER_PYTHON ??
    path.join(
      __dirname,
      "..",
      "..",
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python"
    );
  execSync(`"${pythonBin}" "${scriptPath}" "${email}"`, { stdio: "inherit" });
}

test("admin opens Insights and sees headline numbers and the range picker", async ({ page }) => {
  const user = await createTestUser();
  promoteToAdmin(user.email);
  await loginAs(page, user.email, user.password);
  await page.goto("/admin/insights");
  await expect(page.getByRole("heading", { name: "Insights" })).toBeVisible();
  await expect(page.getByText("Success rate")).toBeVisible();
  await page.getByLabel("Time range").selectOption("30d");
  await expect(page).toHaveURL(/range=30d/);
  await expect(page.getByText("Only my workflows")).toBeVisible();
});

test("a member opens Insights from the Designer menu", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await page.goto("/designer/insights");
  await expect(page.getByRole("heading", { name: "Insights" })).toBeVisible();
  await expect(page.getByText("Only my workflows")).toHaveCount(0);
});
