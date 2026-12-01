import { expect, type Page } from "@playwright/test";

/**
 * Sign in through the login form. Admins land on /admin and members on /runs,
 * so either landing page counts as a successful sign-in.
 */
export async function loginAs(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/(runs|admin)/, { timeout: 15_000 });
}
