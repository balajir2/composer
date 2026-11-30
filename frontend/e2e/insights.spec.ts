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

async function loginAs(page: import("@playwright/test").Page, email: string, password: string) {
  await page.goto("/login");
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  // Admins land on /admin, members on /runs.
  await expect(page).toHaveURL(/\/(runs|admin)/, { timeout: 15_000 });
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
