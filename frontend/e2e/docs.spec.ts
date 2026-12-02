/**
 * docs.spec.ts — the in-app Documents section.
 *
 * Tests:
 *   1. An anonymous visit to /docs redirects to /login.
 *   2. Ctrl+K search finds the Designer guide and opens it.
 *   3. The generated step reference shows a "Settings" heading.
 *
 * Requires: uvicorn (serving docs/ and docs/manifest.json) + next running.
 */

import { test, expect } from "@playwright/test";
import { createTestUser, cleanupTestUsers } from "./fixtures/test-user";
import { loginAs } from "./fixtures/login";

test.afterEach(async () => {
  await cleanupTestUsers();
});

test("anonymous visit to /docs redirects to /login", async ({ page }) => {
  await page.goto("/docs");
  await expect(page).toHaveURL(/\/login/, { timeout: 15_000 });
});

test("Ctrl+K search opens the Designer guide", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);

  await page.goto("/docs");
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({
    timeout: 15_000,
  });

  await page.keyboard.press("Control+K");
  const search = page.getByPlaceholder("Search documentation…");
  await expect(search).toBeVisible();
  await search.fill("designer");
  // Results are debounced / loaded from the search index; wait for one.
  await expect(page.getByRole("option").first()).toBeVisible({ timeout: 15_000 });
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/docs\/manuals\/designer-guide/, { timeout: 15_000 });
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
});

test("step reference page has a Settings heading", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);

  await page.goto("/docs/flows/steps/http");
  const settings = page.getByRole("heading", { name: "Settings" }).first();
  await expect(settings).toBeVisible({ timeout: 15_000 });
  await expect(settings).toHaveAttribute("id", "settings");
});
