import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerApiError } from "@/lib/api/client";

const api = vi.hoisted(() => ({ getDocumentsNav: vi.fn(), getDocumentPage: vi.fn() }));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs/manuals/designer-guide" }));
vi.mock("./markdown-view", () => ({
  // Mirrors the real renderer: the Markdown's own leading "# Title" becomes the page H1.
  MarkdownView: ({ markdown, afterTitle }: { markdown: string; afterTitle?: React.ReactNode }) => (
    <div data-testid="md">
      {markdown.startsWith("# ") && <h1>{markdown.split("\n")[0]?.slice(2)}</h1>}
      {markdown.startsWith("# ") && afterTitle}
      <p>{markdown}</p>
      <h2 id="nodes">Nodes</h2>
    </div>
  ),
}));

import { DocPageView, hasLeadingTitle } from "./doc-page-view";

const PAGE = {
  slug: "manuals/designer-guide",
  title: "Designer guide",
  sectionId: "manuals",
  sectionTitle: "User manuals",
  markdown: "# Designer guide\n\nBuild flows.\n\n## Nodes\n\ntext",
  headings: [
    { level: 1, text: "Designer guide", id: "designer-guide" },
    { level: 2, text: "Nodes", id: "nodes" },
  ],
  prev: { slug: "manuals/getting-started", title: "Getting started" },
  next: { slug: "manuals/admin-guide", title: "Admin guide" },
  updated: "2026-11-30",
};

function renderView(slug = "manuals/designer-guide") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DocPageView slug={slug} />
    </QueryClientProvider>
  );
}

const scrollIntoView = vi.fn();
beforeEach(() => {
  window.location.hash = "";
  scrollIntoView.mockReset();
  Element.prototype.scrollIntoView = scrollIntoView;
  api.getDocumentsNav.mockReset();
  api.getDocumentsNav.mockResolvedValue({ sections: [] });
  api.getDocumentPage.mockReset();
  api.getDocumentPage.mockResolvedValue(PAGE);
});
afterEach(cleanup);

describe("hasLeadingTitle", () => {
  it("is true only when the Markdown opens with an H1", () => {
    expect(hasLeadingTitle("# Title\n\nBody")).toBe(true);
    expect(hasLeadingTitle("\n# Title")).toBe(true);
    expect(hasLeadingTitle("Intro\n\n# Later")).toBe(false);
    expect(hasLeadingTitle("## Sub first")).toBe(false);
  });
});

describe("DocPageView", () => {
  it("renders the Markdown's own H1 as the one title, with the date and the pager", async () => {
    renderView();
    const h1 = await screen.findByRole("heading", { level: 1, name: "Designer guide" });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText(/Updated Nov 30, 2026/)).toBeInTheDocument();
    expect(screen.getByTestId("md").textContent).toContain("# Designer guide");
    expect(screen.getByRole("link", { name: /Next.*Admin guide/ })).toHaveAttribute(
      "href",
      "/docs/manuals/admin-guide"
    );
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent(
      "DocumentsUser manualsDesigner guide"
    );
    expect(api.getDocumentPage).toHaveBeenCalledWith("manuals/designer-guide");
    await waitFor(() => expect(h1).toHaveFocus());
  });

  it("puts the updated line after the page title, whichever supplies it", async () => {
    renderView();
    const h1 = await screen.findByRole("heading", { level: 1 });
    const date = screen.getByText(/Updated Nov 30, 2026/);
    expect(h1.compareDocumentPosition(date) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    cleanup();
    api.getDocumentPage.mockResolvedValue({ ...PAGE, markdown: "Just text." });
    renderView();
    const own = await screen.findByRole("heading", { level: 1 });
    const date2 = screen.getByText(/Updated Nov 30, 2026/);
    expect(own.compareDocumentPosition(date2) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("survives a malformed hash and focuses the title", async () => {
    window.location.hash = "#%";
    renderView();
    const h1 = await screen.findByRole("heading", { level: 1, name: "Designer guide" });
    await waitFor(() => expect(h1).toHaveFocus());
  });

  it("falls back to the manifest title as the H1 when the Markdown has none", async () => {
    api.getDocumentPage.mockResolvedValue({ ...PAGE, markdown: "Just text." });
    renderView();
    const h1 = await screen.findByRole("heading", { level: 1, name: "Designer guide" });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    await waitFor(() => expect(h1).toHaveFocus());
  });

  it("scrolls to and focuses the heading named in the URL, not the H1", async () => {
    window.location.hash = "#nodes";
    renderView();
    const target = await screen.findByRole("heading", { level: 2, name: "Nodes" });
    await waitFor(() => expect(target).toHaveFocus());
    expect(scrollIntoView.mock.instances).toContain(target);
    expect(screen.getByRole("heading", { level: 1 })).not.toHaveFocus();
  });

  it("falls back to the H1 when the hash names nothing on the page", async () => {
    window.location.hash = "#missing";
    renderView();
    const h1 = await screen.findByRole("heading", { level: 1, name: "Designer guide" });
    await waitFor(() => expect(h1).toHaveFocus());
  });

  it("omits the updated line when there is no date", async () => {
    api.getDocumentPage.mockResolvedValue({ ...PAGE, updated: null });
    renderView();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText(/Updated/)).toBeNull();
  });

  it("shows the not-found view for an unknown page", async () => {
    api.getDocumentPage.mockRejectedValue(new ComposerApiError(404, { detail: "nope" }));
    renderView("nope/missing");
    const h = await screen.findByRole("heading", { name: "Page not found" });
    await waitFor(() => expect(h).toHaveFocus());
  });

  it("shows a retry card when the server fails", async () => {
    api.getDocumentPage.mockRejectedValueOnce(new ComposerApiError(500, null));
    renderView();
    const failed = await screen.findByRole("heading", { name: "This page could not be loaded" });
    await waitFor(() => expect(failed).toHaveFocus());
    const retry = screen.getByRole("button", { name: "Retry" });
    retry.click();
    expect(await screen.findByRole("heading", { level: 1, name: "Designer guide" })).toBeVisible();
    expect(api.getDocumentPage).toHaveBeenCalledTimes(2);
  });
});
