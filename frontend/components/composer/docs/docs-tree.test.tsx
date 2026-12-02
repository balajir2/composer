import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { NavSection } from "@/lib/api/documents";
import { DocsTree } from "./docs-tree";

const nav = vi.hoisted(() => ({ path: "/docs" }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));

afterEach(cleanup);

const SECTIONS: NavSection[] = [
  {
    id: "overview",
    title: "Overview",
    pages: [{ slug: "overview/readme", title: "Composer", updated: null }],
  },
  {
    id: "manuals",
    title: "User manuals",
    pages: [
      { slug: "manuals/getting-started", title: "Getting started", updated: null },
      { slug: "manuals/designer-guide", title: "Designer guide", updated: null },
    ],
  },
  {
    id: "architecture",
    title: "Architecture",
    pages: [{ slug: "architecture/architecture", title: "Architecture", updated: null }],
  },
];

function renderAt(path: string) {
  nav.path = path;
  render(<DocsTree sections={SECTIONS} />);
}

describe("DocsTree", () => {
  it("marks only the active page with aria-current", () => {
    renderAt("/docs/manuals/designer-guide");
    const current = screen.getAllByRole("link").filter((a) => a.getAttribute("aria-current"));
    expect(current).toHaveLength(1);
    expect(current[0]).toHaveTextContent("Designer guide");
    expect(current[0]).toHaveAttribute("aria-current", "page");
  });

  it("expands the section holding the active page and collapses the others", () => {
    renderAt("/docs/manuals/designer-guide");
    expect(screen.getByRole("button", { name: "User manuals" })).toHaveAttribute(
      "aria-expanded",
      "true"
    );
    expect(screen.getByRole("button", { name: "Architecture" })).toHaveAttribute(
      "aria-expanded",
      "false"
    );
    expect(screen.queryByRole("link", { name: "Getting started" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Composer" })).toBeNull();
  });

  it("sets aria-controls only while the controlled list exists", () => {
    renderAt("/docs/manuals/designer-guide");
    const open = screen.getByRole("button", { name: "User manuals" });
    const closed = screen.getByRole("button", { name: "Architecture" });
    expect(document.getElementById(open.getAttribute("aria-controls") ?? "")).not.toBeNull();
    expect(closed).not.toHaveAttribute("aria-controls");
  });

  it("toggles a section open and closed", () => {
    renderAt("/docs/manuals/designer-guide");
    fireEvent.click(screen.getByRole("button", { name: "Architecture" }));
    expect(screen.getByRole("link", { name: "Architecture", hidden: false })).toHaveAttribute(
      "href",
      "/docs/architecture/architecture"
    );
    fireEvent.click(screen.getByRole("button", { name: "User manuals" }));
    expect(screen.queryByRole("link", { name: "Designer guide" })).toBeNull();
  });

  it("links to each page under /docs", () => {
    renderAt("/docs/manuals/getting-started");
    expect(screen.getByRole("link", { name: "Designer guide" })).toHaveAttribute(
      "href",
      "/docs/manuals/designer-guide"
    );
  });

  it("includes the generated Flow definitions entries, active on their pages", () => {
    renderAt("/docs/flows/steps/http");
    const section = screen.getByRole("button", { name: "Flow definitions" });
    expect(section).toHaveAttribute("aria-expanded", "true");
    const list = section.parentElement as HTMLElement;
    expect(within(list).getByRole("link", { name: "Step reference" })).toHaveAttribute(
      "href",
      "/docs/flows/steps"
    );
    expect(within(list).getByRole("link", { name: "Step reference" })).toHaveAttribute(
      "aria-current",
      "page"
    );
    expect(within(list).getByRole("link", { name: "Workflows" })).toHaveAttribute(
      "href",
      "/docs/flows/workflows"
    );
  });

  it("puts Flow definitions after the manuals", () => {
    renderAt("/docs");
    const titles = screen.getAllByRole("button").map((b) => b.textContent);
    expect(titles).toEqual(["Overview", "User manuals", "Flow definitions", "Architecture"]);
  });

  it("calls onNavigate when a link is followed", () => {
    const onNavigate = vi.fn();
    nav.path = "/docs/manuals/getting-started";
    render(<DocsTree sections={SECTIONS} onNavigate={onNavigate} />);
    fireEvent.click(screen.getByRole("link", { name: "Designer guide" }));
    expect(onNavigate).toHaveBeenCalled();
  });
});
