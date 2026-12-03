import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ getDocumentsNav: vi.fn() }));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs/manuals/getting-started" }));

import { DocsShell } from "./docs-shell";

function renderShell(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  api.getDocumentsNav.mockReset();
  api.getDocumentsNav.mockResolvedValue({
    sections: [
      {
        id: "manuals",
        title: "User manuals",
        pages: [{ slug: "manuals/getting-started", title: "Getting started", updated: null }],
      },
    ],
  });
});
afterEach(cleanup);

describe("DocsShell", () => {
  it("shows the page, the tree and breadcrumbs, and hides navigation when printed", async () => {
    renderShell(
      <DocsShell
        breadcrumbs={[{ label: "Documents", href: "/docs" }, { label: "Getting started" }]}
        toc={[{ level: 2, text: "Intro", id: "intro" }]}
      >
        <p>page body</p>
      </DocsShell>
    );
    expect(screen.getByText("page body")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Getting started" })).toHaveAttribute(
      "aria-current",
      "page"
    );
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    const aside = document.querySelector("aside");
    expect(aside?.className).toContain("print:hidden");
  });

  it("sticks its side columns below the app's sticky header", () => {
    renderShell(
      <DocsShell
        breadcrumbs={[{ label: "Documents", href: "/docs" }]}
        toc={[{ level: 2, text: "Intro", id: "intro" }]}
      >
        <p>body</p>
      </DocsShell>
    );
    const asides = document.querySelectorAll("aside");
    expect(asides.length).toBe(2);
    for (const aside of asides) {
      expect(aside.className).toContain("sticky top-18");
      expect(aside.className).toContain("max-h-[calc(100vh-6rem)]");
      expect(aside.className).not.toContain("top-6");
    }
  });

  it("renders inline code without the typography plugin's literal backticks", () => {
    renderShell(
      <DocsShell breadcrumbs={[{ label: "Documents", href: "/docs" }]}>
        <p>
          run <code>node --version</code>
        </p>
      </DocsShell>
    );
    const article = document.querySelector("article");
    expect(article?.className).toContain("prose-code:before:content-none");
    expect(article?.className).toContain("prose-code:after:content-none");
  });

  it("inverts prose for dark mode on screen only, so print stays dark-on-white", () => {
    renderShell(
      <DocsShell breadcrumbs={[{ label: "Documents", href: "/docs" }]}>
        <p>body</p>
      </DocsShell>
    );
    const classes = document.querySelector("article")?.className.split(/\s+/) ?? [];
    expect(classes).toContain("dark:not-print:prose-invert");
    expect(classes).not.toContain("dark:prose-invert");
  });

  it("shows the tree column from xl and the table of contents only from 2xl", () => {
    renderShell(
      <DocsShell breadcrumbs={[]} toc={[{ level: 2, text: "Intro", id: "intro" }]}>
        <p>x</p>
      </DocsShell>
    );
    const [tree, toc] = Array.from(document.querySelectorAll("aside"));
    expect(tree?.className).toContain("xl:block");
    expect(tree?.className).not.toContain("lg:block");
    expect(toc?.className).toContain("2xl:block");
    expect(screen.getByRole("button", { name: "On this page" }).parentElement?.className).toContain(
      "2xl:hidden"
    );
  });

  it("opens the section tree in a sheet from the mobile button", async () => {
    renderShell(
      <DocsShell breadcrumbs={[]}>
        <p>x</p>
      </DocsShell>
    );
    fireEvent.click(screen.getByRole("button", { name: "Browse documents" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("button", { name: "User manuals" })).toBeInTheDocument();
  });

  it("offers an On this page button only when there are headings", () => {
    const { rerender } = renderShell(
      <DocsShell breadcrumbs={[]}>
        <p>x</p>
      </DocsShell>
    );
    expect(screen.queryByRole("button", { name: "On this page" })).toBeNull();
    const client = new QueryClient();
    rerender(
      <QueryClientProvider client={client}>
        <DocsShell breadcrumbs={[]} toc={[{ level: 2, text: "Intro", id: "intro" }]}>
          <p>x</p>
        </DocsShell>
      </QueryClientProvider>
    );
    expect(screen.getByRole("button", { name: "On this page" })).toBeInTheDocument();
  });

  it("shows a retry card when the navigation cannot load", async () => {
    api.getDocumentsNav.mockRejectedValue(new Error("boom"));
    renderShell(
      <DocsShell breadcrumbs={[]}>
        <p>x</p>
      </DocsShell>
    );
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
