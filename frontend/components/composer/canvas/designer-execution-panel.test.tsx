import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { getExecution } from "@/lib/api/executions";
import { DesignerExecutionPanel } from "./designer-execution-panel";

vi.mock("next-auth/react", () => ({ useSession: () => ({ data: null }) }));
vi.mock("@/lib/api/executions", () => ({ getExecution: vi.fn(), resumeExecution: vi.fn() }));
vi.mock("@/lib/ws", () => ({ subscribeExecution: vi.fn(() => vi.fn()) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

afterEach(cleanup);

it("shows a terminal status already in the query cache on the first render", () => {
  // The refetch never settles, so only the cached execution can set the status.
  vi.mocked(getExecution).mockReturnValue(new Promise(() => {}));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["execution", "run-1"], { id: "run-1", status: "completed" });
  render(
    <QueryClientProvider client={client}>
      <DesignerExecutionPanel executionId="run-1" onClose={() => {}} />
    </QueryClientProvider>
  );
  expect(screen.getByText("completed")).toBeVisible();
});
