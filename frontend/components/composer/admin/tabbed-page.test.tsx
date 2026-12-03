import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TabbedPage } from "./tabbed-page";

const nav = vi.hoisted(() => ({ tab: null as string | null, replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.tab ? `tab=${nav.tab}` : ""),
  usePathname: () => "/admin/tools",
  useRouter: () => ({ replace: nav.replace }),
}));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  nav.tab = null;
});

const tabs = [
  { id: "builtin", label: "Built-in tools", content: <p>builtin body</p> },
  { id: "mcp", label: "MCP servers", content: <p>mcp body</p> },
];

describe("TabbedPage", () => {
  it("shows the tab named in ?tab=", () => {
    nav.tab = "mcp";
    render(<TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />);
    expect(screen.getByRole("tab", { name: "MCP servers" })).toHaveAttribute(
      "aria-selected",
      "true"
    );
    expect(screen.getByText("mcp body")).toBeInTheDocument();
  });
  it("falls back to the default for an unknown tab", () => {
    nav.tab = "nope";
    render(<TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />);
    expect(screen.getByText("builtin body")).toBeInTheDocument();
  });
  it("writes the chosen tab to the URL", () => {
    render(<TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />);
    fireEvent.click(screen.getByRole("tab", { name: "MCP servers" }));
    expect(nav.replace).toHaveBeenCalledWith("/admin/tools?tab=mcp", {
      scroll: false,
    });
  });
});

describe("TabbedPage layout", () => {
  it("marks the tabs root horizontal so the list is not stretched", () => {
    const { container } = render(
      <TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />
    );
    const root = container.querySelector('[data-slot="tabs"]');
    expect(root).toHaveAttribute("data-horizontal");
  });
});
