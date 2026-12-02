import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ getDocumentsNav: vi.fn(), listWorkflowDocs: vi.fn() }));
const auth = vi.hoisted(() => ({ session: { role: "member" } as Record<string, unknown> }));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs/flows/workflows" }));
vi.mock("next-auth/react", () => ({ useSession: () => ({ data: auth.session }) }));

import { WorkflowList } from "./workflow-list";

function renderList() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <WorkflowList />
    </QueryClientProvider>
  );
}

const items = [
  {
    id: "w1",
    name: "Onboarding",
    description: "Welcome emails",
    status: "production",
    updatedAt: "2026-11-30T10:00:00Z",
  },
  { id: "w2", name: "Invoice triage", description: null, status: "draft", updatedAt: null },
  { id: "w3", name: "Weekly report", description: "Summary", status: "template", updatedAt: null },
];

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  api.getDocumentsNav.mockReset();
  api.getDocumentsNav.mockResolvedValue({ sections: [] });
  api.listWorkflowDocs.mockReset();
  auth.session = { role: "member", user: { id: "u1" } };
});
afterEach(cleanup);

describe("WorkflowList", () => {
  it("lists workflows with status badges, linking to their pages", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 3, items });
    renderList();
    const link = await screen.findByRole("link", { name: /Onboarding/ });
    expect(link).toHaveAttribute("href", "/docs/flows/workflows/w1");
    expect(within(link).getByText("production")).toBeInTheDocument();
    expect(screen.getByText("draft")).toBeInTheDocument();
    expect(screen.getByText("template")).toBeInTheDocument();
    expect(api.listWorkflowDocs).toHaveBeenCalledWith({ limit: 50, offset: 0 });
  });

  it("filters by name as you type", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 3, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter workflows" }), {
      target: { value: "invo" },
    });
    expect(screen.getByRole("link", { name: /Invoice triage/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Onboarding/ })).not.toBeInTheDocument();
  });

  it("says, with the filter text, when nothing on the page matches", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 3, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter workflows" }), {
      target: { value: "zzz" },
    });
    expect(screen.getByText("No workflows on this page match “zzz”")).toBeInTheDocument();
  });

  it("tells a member with none to ask an admin, and still links to the Designer", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 0, items: [] });
    renderList();
    expect(
      await screen.findByText("No workflows yet. Ask an admin to assign workflows to you.")
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the Designer" })).toHaveAttribute(
      "href",
      "/designer"
    );
  });

  it("gives an admin the Designer link without the ask-an-admin text", async () => {
    auth.session = { role: "admin", user: { id: "a1" } };
    api.listWorkflowDocs.mockResolvedValue({ total: 0, items: [] });
    renderList();
    expect(await screen.findByRole("link", { name: "Open the Designer" })).toHaveAttribute(
      "href",
      "/designer"
    );
    expect(screen.queryByText(/Ask an admin/)).not.toBeInTheDocument();
    expect(screen.getByText("No workflows yet.")).toBeInTheDocument();
  });

  it("pages through results with Previous and Next", async () => {
    const many = Array.from({ length: 50 }, (_, i) => ({
      id: `p${i}`,
      name: `Flow ${i}`,
      description: null,
      status: "draft",
      updatedAt: null,
    }));
    api.listWorkflowDocs.mockImplementation(async ({ offset }: { offset: number }) => ({
      total: 120,
      items: offset === 0 ? many : [{ ...many[0], id: "q1", name: "Second page flow" }],
    }));
    renderList();
    await screen.findByText("Showing 1–50 of 120");
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByRole("link", { name: /Second page flow/ });
    expect(api.listWorkflowDocs).toHaveBeenLastCalledWith({ limit: 50, offset: 50 });
    expect(screen.getByText("Showing 51–51 of 120")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    await waitFor(() => expect(screen.getByText("Showing 1–50 of 120")).toBeInTheDocument());
  });

  it("hides pagination when everything fits on one page", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 3, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    expect(screen.queryByRole("button", { name: "Next" })).not.toBeInTheDocument();
  });

  it("hints that the filter covers only the current page, when there are several pages", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 120, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    expect(screen.getByText("Filters the workflows on this page")).toBeInTheDocument();
  });

  it("gives no page-only hint when everything fits on one page", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 3, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    expect(screen.queryByText("Filters the workflows on this page")).not.toBeInTheDocument();
  });

  it("reports the matches on this page while a filter is active", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 120, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter workflows" }), {
      target: { value: "i" },
    });
    expect(screen.getByText("2 matching on this page")).toBeInTheDocument();
    expect(screen.queryByText(/Showing 1/)).not.toBeInTheDocument();
  });

  it("clears the filter when the page changes", async () => {
    api.listWorkflowDocs.mockResolvedValue({ total: 120, items });
    renderList();
    await screen.findByRole("link", { name: /Onboarding/ });
    const box = screen.getByRole("searchbox", { name: "Filter workflows" });
    fireEvent.change(box, { target: { value: "invo" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(screen.getByRole("searchbox", { name: "Filter workflows" })).toHaveValue("")
    );
  });
});
