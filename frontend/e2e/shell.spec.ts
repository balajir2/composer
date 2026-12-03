/**
 * shell.spec.ts — pinned sidebar and theme persistence.
 *
 * Needs only a fresh member, so it belongs in the CI smoke set.
 */
import { expect, test } from "@playwright/test";
import { cleanupTestUsers, createTestUser } from "./fixtures/test-user";
import { loginAs } from "./fixtures/login";

test.afterEach(async () => {
  await cleanupTestUsers();
});

test("the sidebar stays in view when the content scrolls", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await page.setViewportSize({ width: 1280, height: 400 });
  await page.goto("/docs/architecture/architecture");
  const sidebar = page.locator("aside").first();
  await expect(sidebar).toBeVisible();
  await page.locator("#app-content").evaluate((el) => el.scrollTo(0, el.scrollHeight));
  const box = await sidebar.boundingBox();
  expect(box?.y).toBe(0);
  await expect(page.getByRole("button", { name: "Account menu" })).toBeInViewport();
});

test("Dark survives a reload with no light first paint", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitemradio", { name: /dark/i }).click();
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);
  await page.reload({ waitUntil: "domcontentloaded" });
  expect(await page.locator("html").getAttribute("class")).toMatch(/\bdark\b/);
});

test("System follows the OS colour scheme", async ({ browser }) => {
  const ctx = await browser.newContext({ colorScheme: "dark" });
  const page = await ctx.newPage();
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);
  await ctx.close();
});
