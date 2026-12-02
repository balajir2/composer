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

describe("RoleNav Documents group", () => {
  const ITEMS: [string, string][] = [
    ["Overview", "/docs"],
    ["User manuals", "/docs/manuals/getting-started"],
    ["Flow definitions", "/docs/flows/steps"],
    ["Architecture", "/docs/architecture/architecture"],
    ["Operations", "/docs/operations/overview"],
    ["API reference", "/docs/api/reference"],
  ];

  it.each(["member", "admin"] as const)("shows every item to a %s", (role) => {
    nav.path = "/runs";
    render(<RoleNav userRole={role} />);
    const g = group("Documents");
    for (const [label, href] of ITEMS) {
      expect(within(g).getByRole("link", { name: label })).toHaveAttribute("href", href);
    }
  });

  it("places Documents before Admin", () => {
    renderAt("/runs");
    const header = screen.getByRole("link", { name: /^Documents$/ });
    const admin = screen.getByRole("link", { name: /^Admin$/ });
    expect(header.compareDocumentPosition(admin) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("highlights User manuals on any manuals page", () => {
    renderAt("/docs/manuals/designer-guide");
    const g = group("Documents");
    expect(isActive(g, "User manuals")).toBe(true);
    expect(isActive(g, "Overview")).toBe(false);
  });

  it.each(["/docs", "/docs/overview/capabilities"])("highlights Overview on %s", (path) => {
    renderAt(path);
    expect(isActive(group("Documents"), "Overview")).toBe(true);
  });

  it("does not highlight Overview on other docs pages", () => {
    renderAt("/docs/architecture/decisions");
    const g = group("Documents");
    expect(isActive(g, "Overview")).toBe(false);
    expect(isActive(g, "Architecture")).toBe(true);
  });

  it("highlights Flow definitions on a step page", () => {
    renderAt("/docs/flows/workflows/abc");
    expect(isActive(group("Documents"), "Flow definitions")).toBe(true);
  });
});
