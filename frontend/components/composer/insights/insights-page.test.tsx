import { cleanup, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getInsights, type InsightsResponse } from "@/lib/api/insights";
import { InsightsPage } from "./insights-page";

const nav = vi.hoisted(() => ({ search: "range=7d" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/designer/insights",
  useSearchParams: () => new URLSearchParams(nav.search),
}));
vi.mock("@/lib/api/insights", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/insights")>()),
  getInsights: vi.fn(),
}));

const data: InsightsResponse = {
  range: "7d",
  generatedAt: "2026-11-29T10:00:00Z",
  scope: "mine",
  headline: {
    runs: 4,
    completed: 2,
    failed: 1,
    successRate: 2 / 3,
    medianRunSeconds: 20,
    inputTokens: 1500,
    outputTokens: 300,
  },
  volume: [{ day: "2026-11-28", completed: 2, failed: 1, canceled: 0, waiting: 1, inProgress: 0 }],
  failures: {
    byCode: [
      {
        failureCode: "execution_error",
        count: 1,
        guidance: "A step failed.",
        workflows: [{ id: "w1", name: "Invoices" }],
      },
    ],
    recent: [
      {
        executionId: "e1",
        workflow: { id: "w1", name: "Invoices" },
        failedAt: "2026-11-28T09:00:00Z",
        failureCode: "execution_error",
        viewable: true,
        error: "boom",
      },
      {
        executionId: null,
        workflow: { id: "w1", name: "Invoices" },
        failedAt: "2026-11-28T08:00:00Z",
        failureCode: "execution_error",
        viewable: false,
        error: null,
      },
    ],
  },
  speed: {
    workflows: [],
    slowestSteps: [],
    approvalWait: { decisions: 0, medianSeconds: null, maxSeconds: null },
  },
  tokens: { byDay: [], byWorkflow: [] },
};

function renderPage(audience: "admin" | "designer" = "designer") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <InsightsPage audience={audience} />
    </QueryClientProvider>
  );
}

describe("InsightsPage", () => {
  beforeEach(() => {
    nav.search = "range=7d";
    vi.mocked(getInsights).mockResolvedValue(data);
  });
  afterEach(() => cleanup());

  it("shows headline numbers", async () => {
    renderPage();
    expect(await screen.findByText("67%")).toBeInTheDocument();
    expect(screen.getByText("20 s")).toBeInTheDocument();
  });

  it("links runs you can open and hides runs you cannot", async () => {
    renderPage();
    const link = await screen.findByRole("link", { name: /Invoices/ });
    expect(link).toHaveAttribute("href", "/runs/w1/executions/e1");
    expect(screen.getByText("Run by another user")).toBeInTheDocument();
    expect(screen.getByText("boom")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Recent failed runs" });
    expect(within(list).getAllByRole("link")).toHaveLength(1);
  });

  it("never renders the error of a run the viewer cannot open", async () => {
    const [first, second] = data.failures.recent;
    vi.mocked(getInsights).mockResolvedValue({
      ...data,
      failures: { ...data.failures, recent: [first!, { ...second!, error: "secret" }] },
    });
    renderPage();
    expect(await screen.findByText("Run by another user")).toBeInTheDocument();
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  it("shows a dash when there is no success rate", async () => {
    vi.mocked(getInsights).mockResolvedValue({
      ...data,
      headline: { ...data.headline, successRate: null },
    });
    renderPage();
    expect(await screen.findByText("Success rate")).toBeInTheDocument();
    const card = screen.getByText("Success rate").closest("[data-slot=card]") as HTMLElement;
    expect(within(card).getByText("—")).toBeInTheDocument();
  });

  it("offers 'Only my workflows' to admins but not designers", async () => {
    renderPage("admin");
    expect(await screen.findByLabelText("Only my workflows")).toBeInTheDocument();
    cleanup();
    renderPage("designer");
    await screen.findByText("Success rate");
    expect(screen.queryByLabelText("Only my workflows")).not.toBeInTheDocument();
  });

  it("passes mine=true for an admin who asks for it", async () => {
    nav.search = "range=7d&mine=true";
    renderPage("admin");
    await screen.findByText("Success rate");
    expect(getInsights).toHaveBeenLastCalledWith({ range: "7d", mine: true });
  });

  it("asks for mine on the designer page, even without the switch", async () => {
    renderPage("designer");
    await screen.findByText("Success rate");
    expect(getInsights).toHaveBeenLastCalledWith({ range: "7d", mine: true });
  });

  it("admin on the designer page gets mine: true", async () => {
    // An admin's role is not visible to the page; the designer audience alone decides.
    nav.search = "range=7d&mine=false";
    renderPage("designer");
    await screen.findByText("Success rate");
    expect(getInsights).toHaveBeenLastCalledWith({ range: "7d", mine: true });
  });

  it("an admin on the admin page sees everything by default", async () => {
    renderPage("admin");
    await screen.findByText("Success rate");
    expect(getInsights).toHaveBeenLastCalledWith({ range: "7d", mine: false });
  });

  it("falls back to 7d for an invalid range", async () => {
    nav.search = "range=1y";
    renderPage();
    await screen.findByText("Success rate");
    expect(getInsights).toHaveBeenLastCalledWith({ range: "7d", mine: true });
    expect(screen.getByLabelText("Time range")).toHaveValue("7d");
  });

  it("shows the approval-wait and token notes", async () => {
    renderPage();
    expect(await screen.findByText(/Counted from 27 Nov 2026/)).toBeInTheDocument();
    expect(screen.getByText(/Token counts start when Insights shipped/)).toBeInTheDocument();
    expect(screen.getByText("Volume")).toBeInTheDocument();
  });

  it("says the slowest steps are sampled", async () => {
    vi.mocked(getInsights).mockResolvedValue({
      ...data,
      speed: {
        ...data.speed,
        slowestSteps: [
          {
            workflow: { id: "w1", name: "Invoices" },
            nodeId: "n1",
            nodeLabel: "Fetch",
            runs: 3,
            medianMs: 1000,
            maxMs: 2000,
          },
        ],
      },
    });
    renderPage();
    expect(
      await screen.findByText("Slowest steps (latest 2,000 runs in this period)")
    ).toBeInTheDocument();
  });

  it("shows an empty message when there are no runs", async () => {
    vi.mocked(getInsights).mockResolvedValue({ ...data, headline: { ...data.headline, runs: 0 } });
    renderPage();
    expect(await screen.findByText("No runs in this period")).toBeInTheDocument();
    expect(screen.queryByText("Volume")).not.toBeInTheDocument();
  });

  it("shows LLM tokens even when no run started in the period", async () => {
    vi.mocked(getInsights).mockResolvedValue({
      ...data,
      headline: { ...data.headline, runs: 0 },
      tokens: {
        byDay: [{ day: "2026-11-28", model: "gpt-test", inputTokens: 10, outputTokens: 5 }],
        byWorkflow: [],
      },
    });
    renderPage();
    expect(await screen.findByText("No runs in this period")).toBeInTheDocument();
    expect(screen.getByText("LLM tokens")).toBeInTheDocument();
  });

  it("does not refetch on window focus", async () => {
    renderPage();
    await screen.findByText("Success rate");
    window.dispatchEvent(new Event("focus"));
    await new Promise((r) => setTimeout(r, 20));
    expect(getInsights).toHaveBeenCalledTimes(1);
  });

  it("shows a retry card when the request fails", async () => {
    vi.mocked(getInsights).mockRejectedValue(new Error("down"));
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
