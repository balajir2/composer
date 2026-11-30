import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RoleNav } from "./role-nav";

const nav = vi.hoisted(() => ({ path: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));

afterEach(cleanup);

const ACTIVE = "font-semibold";

function group(label: string): HTMLElement {
  const header = screen.getByRole("link", { name: new RegExp(`^${label}$`) });
  return header.parentElement as HTMLElement;
}
function isActive(g: HTMLElement, name: string): boolean {
  return within(g).getByRole("link", { name }).className.includes(ACTIVE);
}
function renderAt(path: string) {
  nav.path = path;
  render(<RoleNav userRole="admin" />);
}

describe("RoleNav item highlighting", () => {
  it("highlights only Insights on /designer/insights", () => {
    renderAt("/designer/insights");
    const g = group("Designer");
    expect(isActive(g, "Insights")).toBe(true);
    expect(isActive(g, "Workflows")).toBe(false);
  });

  it("keeps Insights active with a trailing slash", () => {
    renderAt("/designer/insights/");
    const g = group("Designer");
    expect(isActive(g, "Insights")).toBe(true);
    expect(isActive(g, "Workflows")).toBe(false);
  });

  it.each(["/designer", "/designer/abc"])("highlights Workflows on %s", (path) => {
    renderAt(path);
    const g = group("Designer");
    expect(isActive(g, "Workflows")).toBe(true);
    expect(isActive(g, "Insights")).toBe(false);
  });

  it("highlights Users, not Dashboard, on /admin/users", () => {
    renderAt("/admin/users");
    const g = group("Admin");
    expect(isActive(g, "Users")).toBe(true);
    expect(isActive(g, "Dashboard")).toBe(false);
  });

  it("highlights Dashboard on /admin", () => {
    renderAt("/admin");
    expect(isActive(group("Admin"), "Dashboard")).toBe(true);
  });

  it("highlights History, not Run a workflow, on /runs/history", () => {
    renderAt("/runs/history");
    const g = group("Run workflows");
    expect(isActive(g, "History")).toBe(true);
    expect(isActive(g, "Run a workflow")).toBe(false);
  });
});
