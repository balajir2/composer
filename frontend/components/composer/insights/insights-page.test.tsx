import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getInsights, type InsightsResponse } from "@/lib/api/insights";
import { InsightsPage } from "./insights-page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/designer/insights",
  useSearchParams: () => new URLSearchParams("range=7d"),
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

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <InsightsPage audience="designer" />
    </QueryClientProvider>
  );
}

describe("InsightsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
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
    expect(screen.queryByText("boom")).toBeInTheDocument();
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
  });

  it("shows a retry card when the request fails", async () => {
    vi.mocked(getInsights).mockRejectedValue(new Error("down"));
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
