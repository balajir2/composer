import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerApiError } from "@/lib/api/client";

const api = vi.hoisted(() => ({ getDocumentsNav: vi.fn(), getDocumentPage: vi.fn() }));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs/manuals/designer-guide" }));
vi.mock("./markdown-view", () => ({
  MarkdownView: ({ markdown }: { markdown: string }) => <div data-testid="md">{markdown}</div>,
}));

import { DocPageView, stripLeadingTitle } from "./doc-page-view";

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

beforeEach(() => {
  api.getDocumentsNav.mockReset();
  api.getDocumentsNav.mockResolvedValue({ sections: [] });
  api.getDocumentPage.mockReset();
  api.getDocumentPage.mockResolvedValue(PAGE);
});
afterEach(cleanup);

describe("stripLeadingTitle", () => {
  it("removes a leading H1 only", () => {
    expect(stripLeadingTitle("# Title\n\nBody\n\n# Other")).toBe("Body\n\n# Other");
    expect(stripLeadingTitle("Intro\n\n# Later")).toBe("Intro\n\n# Later");
    expect(stripLeadingTitle("## Sub first")).toBe("## Sub first");
  });
});

describe("DocPageView", () => {
  it("renders title, updated date, markdown without its own H1, and the pager", async () => {
    renderView();
    const h1 = await screen.findByRole("heading", { level: 1, name: "Designer guide" });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText(/Updated Nov 30, 2026/)).toBeInTheDocument();
    expect(screen.getByTestId("md").textContent).not.toContain("# Designer guide");
    expect(screen.getByTestId("md").textContent).toContain("Build flows.");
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

  it("omits the updated line when there is no date", async () => {
    api.getDocumentPage.mockResolvedValue({ ...PAGE, updated: null });
    renderView();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText(/Updated/)).toBeNull();
  });

  it("shows the not-found view for an unknown page", async () => {
    api.getDocumentPage.mockRejectedValue(new ComposerApiError(404, { detail: "nope" }));
    renderView("nope/missing");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });

  it("shows a retry card when the server fails", async () => {
    api.getDocumentPage.mockRejectedValueOnce(new ComposerApiError(500, null));
    renderView();
    const retry = await screen.findByRole("button", { name: "Retry" });
    retry.click();
    expect(await screen.findByRole("heading", { level: 1, name: "Designer guide" })).toBeVisible();
    expect(api.getDocumentPage).toHaveBeenCalledTimes(2);
  });
});
