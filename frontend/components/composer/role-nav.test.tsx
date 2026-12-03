import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RoleNav } from "./role-nav";

const nav = vi.hoisted(() => ({ path: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function renderAt(path: string, role: "admin" | "member" = "admin", collapsed = false) {
  nav.path = path;
  render(<RoleNav userRole={role} collapsed={collapsed} />);
}
const current = () =>
  screen.getAllByRole("link").filter((l) => l.getAttribute("aria-current") === "page");

describe("RoleNav", () => {
  it("shows members no Admin group and no API keys link", () => {
    renderAt("/runs", "member");
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
    expect(screen.queryByRole("link", { name: /api keys/i })).toBeNull();
  });

  it("marks exactly one link as the current page", () => {
    renderAt("/designer/insights", "member");
    expect(current().map((l) => l.textContent)).toEqual(["Insights"]);
  });

  it("keeps Documents closed by default outside /docs", () => {
    renderAt("/runs");
    expect(screen.getByRole("button", { name: "Expand Documents" })).toHaveAttribute(
      "aria-expanded",
      "false"
    );
    expect(screen.queryByRole("link", { name: "Architecture" })).toBeNull();
  });

  it("opens Documents on a docs route even if stored closed", () => {
    localStorage.setItem("composer.nav.docs", "0");
    renderAt("/docs/architecture/architecture");
    expect(screen.getByRole("link", { name: "Architecture" })).toHaveAttribute(
      "aria-current",
      "page"
    );
  });

  it("toggles a group with the chevron and remembers it", () => {
    renderAt("/runs");
    act(() => screen.getByRole("button", { name: "Expand Admin" }).click());
    expect(screen.getByRole("link", { name: "Models & keys" })).toBeInTheDocument();
    expect(localStorage.getItem("composer.nav.admin")).toBe("1");
  });

  it("points aria-controls only at a rendered group", () => {
    renderAt("/runs");
    const chevron = screen.getByRole("button", { name: "Expand Documents" });
    expect(chevron).not.toHaveAttribute("aria-controls");
    act(() => chevron.click());
    const id = screen
      .getByRole("button", { name: "Collapse Documents" })
      .getAttribute("aria-controls");
    expect(id && document.getElementById(id)).toBeTruthy();
  });

  it("highlights the rail's Documents icon on a docs page outside the list", () => {
    renderAt("/docs/workflows/abc", "admin", true);
    expect(screen.getByRole("button", { name: "Documents" }).className).toContain(
      "bg-(--brand-pink-alpha)"
    );
  });

  it("lets the chevron close the group the current page is in", () => {
    renderAt("/docs/architecture/architecture");
    act(() => screen.getByRole("button", { name: "Collapse Documents" }).click());
    expect(screen.queryByRole("link", { name: "Architecture" })).toBeNull();
    expect(screen.getByRole("button", { name: "Expand Documents" })).toHaveAttribute(
      "aria-expanded",
      "false"
    );
    // Closed with its page inside: the header carries the indicator.
    const header = screen.getByRole("link", { name: "Documents" }).parentElement as HTMLElement;
    expect(header.className).toContain("bg-(--brand-pink-alpha)");
  });

  it("shows the indicator on a group header for a docs page not in the list", () => {
    renderAt("/docs/workflows/abc");
    const header = screen.getByRole("link", { name: "Documents" });
    expect(header.closest("[data-active]")).toHaveAttribute("data-active", "true");
  });

  it("renders the rail with labelled icon links", () => {
    renderAt("/designer", "admin", true);
    const wf = screen.getByRole("link", { name: "Workflows" });
    expect(wf).toHaveAttribute("aria-current", "page");
    expect(within(wf).queryByText("Workflows", { selector: "span:not(.sr-only)" })).toBeNull();
    expect(screen.getByRole("button", { name: "Documents" })).toBeInTheDocument();
  });
});
