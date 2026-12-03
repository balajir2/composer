import { describe, expect, it } from "vitest";
import { activeHref, navFor } from "./nav-config";

const all = (role: "admin" | "member") => {
  const n = navFor(role);
  return [...n.entries, ...n.groups.flatMap((g) => g.items)];
};

describe("navFor", () => {
  it("gives members five entries and no Admin group", () => {
    const n = navFor("member");
    expect(n.entries.map((e) => e.label)).toEqual(["Workflows", "Run", "History", "Insights"]);
    expect(n.groups.map((g) => g.label)).toEqual(["Documents"]);
  });
  it("gives admins the Admin group and the admin Insights page", () => {
    const n = navFor("admin");
    expect(n.groups.map((g) => g.label)).toEqual(["Documents", "Admin"]);
    expect(n.entries.find((e) => e.label === "Insights")?.href).toBe("/admin/insights");
  });
  it("does not list API keys in the navigation", () => {
    expect(all("admin").some((l) => l.href === "/runs/api-keys")).toBe(false);
  });
});

describe("activeHref", () => {
  it.each([
    ["/designer", "member", "/designer"],
    ["/designer/abc", "member", "/designer"],
    ["/designer/insights", "member", "/designer/insights"],
    ["/designer/insights/", "member", "/designer/insights"],
    ["/designer/insights", "admin", "/admin/insights"],
    ["/runs", "member", "/runs"],
    ["/runs/wf-1", "member", "/runs"],
    ["/runs/history", "member", "/runs/history"],
    ["/runs/api-keys", "member", "/runs"],
    ["/admin", "admin", "/admin"],
    ["/admin/users", "admin", "/admin/users"],
    ["/admin/models", "admin", "/admin/models"],
    ["/admin/tools", "admin", "/admin/tools"],
    ["/admin/insights", "admin", "/admin/insights"],
    ["/docs", "member", "/docs"],
    ["/docs/overview/x", "member", "/docs"],
    ["/docs/manuals/designer-guide", "member", "/docs/manuals/getting-started"],
    ["/docs/workflows/abc", "member", null],
    ["/runs-archive", "member", null],
  ] as const)("on %s (%s) lights %s", (path, role, expected) => {
    expect(activeHref(path, all(role))).toBe(expected);
  });
});
