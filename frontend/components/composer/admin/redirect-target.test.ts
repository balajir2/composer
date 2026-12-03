import { describe, expect, it } from "vitest";
import { adminRedirect } from "./redirect-target";

describe("adminRedirect", () => {
  it("keeps the MCP OAuth query", () => {
    expect(
      adminRedirect("/admin/tools", "mcp", {
        oauth: "error",
        detail: "resource mismatch",
      })
    ).toBe("/admin/tools?tab=mcp&oauth=error&detail=resource+mismatch");
  });
  it("adds only the tab when there is no query", () => {
    expect(adminRedirect("/admin/models", "keys", {})).toBe("/admin/models?tab=keys");
  });
  it("ignores an incoming tab and keeps repeated keys", () => {
    expect(adminRedirect("/admin/models", "models", { tab: "x", a: ["1", "2"] })).toBe(
      "/admin/models?tab=models&a=1&a=2"
    );
  });
});
