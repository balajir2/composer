import { cleanup, render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { McpServersPanel } from "./mcp-servers-panel";

// The backend's OAuth callback lands on /admin/mcp-servers?oauth=...&detail=..., which
// redirects to /admin/tools?tab=mcp with the query kept; this panel must then report it.
const nav = vi.hoisted(() => ({ query: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.query),
  useRouter: () => ({ replace: nav.replace }),
}));
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast: toasts }));
vi.mock("@/lib/api/mcp-servers", () => ({
  listMcpServers: vi.fn(async () => []),
  deleteMcpServer: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  nav.query = "";
});

function renderPanel(query: string) {
  nav.query = query;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <McpServersPanel />
    </QueryClientProvider>
  );
}

describe("McpServersPanel OAuth landing", () => {
  it("toasts success and scrubs the query back to the MCP tab", async () => {
    renderPanel("tab=mcp&oauth=success");
    await waitFor(() => expect(toasts.success).toHaveBeenCalledTimes(1));
    expect(nav.replace).toHaveBeenCalledWith("/admin/tools?tab=mcp");
  });

  it("shows the failure detail", async () => {
    renderPanel("tab=mcp&oauth=error&detail=resource+mismatch");
    await waitFor(() =>
      expect(toasts.error).toHaveBeenCalledWith(
        "OAuth failed: resource mismatch",
        expect.anything()
      )
    );
    expect(nav.replace).toHaveBeenCalledWith("/admin/tools?tab=mcp");
  });

  it("does nothing without an oauth flag", async () => {
    renderPanel("tab=mcp");
    await waitFor(() => expect(nav.replace).not.toHaveBeenCalled());
    expect(toasts.success).not.toHaveBeenCalled();
    expect(toasts.error).not.toHaveBeenCalled();
  });
});
