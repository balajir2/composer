import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ getDocumentsNav: vi.fn(), getDocumentPage: vi.fn() }));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs" }));
vi.mock("./markdown-view", () => ({
  MarkdownView: ({ markdown, demoteTitle }: { markdown: string; demoteTitle?: boolean }) => (
    <div data-testid="md" data-demote={String(!!demoteTitle)}>
      {markdown}
    </div>
  ),
}));

import { DocsLanding } from "./docs-landing";
import { DocsNotFound } from "./docs-not-found";

function wrap(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  api.getDocumentsNav.mockReset();
  api.getDocumentsNav.mockResolvedValue({ sections: [] });
  api.getDocumentPage.mockReset();
  api.getDocumentPage.mockResolvedValue({
    slug: "overview/readme",
    title: "Composer",
    sectionId: "overview",
    sectionTitle: "Overview",
    markdown: "# Composer\n\nWelcome text.",
    headings: [],
    prev: null,
    next: null,
    updated: null,
  });
});
afterEach(cleanup);

describe("DocsLanding", () => {
  it("shows the hero, a search button, Start here cards and the overview", async () => {
    wrap(<DocsLanding />);
    expect(screen.getByRole("heading", { level: 1, name: "Composer documentation" })).toBeVisible();
    expect(screen.getByRole("button", { name: /Search documentation/ })).toBeInTheDocument();
    const cards: [string, string][] = [
      ["Getting started", "/docs/manuals/getting-started"],
      ["Designer guide", "/docs/manuals/designer-guide"],
      ["Step reference", "/docs/flows/steps"],
      ["Architecture", "/docs/architecture/architecture"],
    ];
    for (const [name, href] of cards) {
      expect(screen.getByRole("link", { name: new RegExp(name) })).toHaveAttribute("href", href);
    }
    expect(await screen.findByTestId("md")).toHaveTextContent("Welcome text.");
    // The README keeps its own H1 (so heading ids match the server) but shows it as an H2.
    expect(screen.getByTestId("md")).toHaveAttribute("data-demote", "true");
  });
});

describe("DocsNotFound", () => {
  it("explains, offers search, and links to every section", () => {
    wrap(<DocsNotFound />);
    const h = screen.getByRole("heading", { name: "Page not found" });
    expect(h).toBeVisible();
    expect(h).toHaveFocus();
    expect(screen.getByRole("button", { name: /Search documentation/ })).toBeInTheDocument();
    for (const name of [
      "User manuals",
      "Flow definitions",
      "Architecture",
      "Operations",
      "API reference",
    ]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
  });
});
