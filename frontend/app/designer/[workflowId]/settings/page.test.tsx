import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { getWorkflow } from "@/lib/api/workflows";
import SettingsPage from "./page";

vi.mock("next/navigation", () => ({ useParams: () => ({ workflowId: "wf-1" }) }));
vi.mock("next-auth/react", () => ({
  useSession: () => ({ data: { user: { id: "u1" }, role: "member" } }),
}));
vi.mock("@/lib/api/workflows", () => ({ getWorkflow: vi.fn(), updateWorkflow: vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/components/composer/manage-assignees-dialog", () => ({
  ManageAssigneesDialog: () => null,
}));
vi.mock("@/components/composer/publish-dialog", () => ({ PublishDialog: () => null }));
vi.mock("@/components/composer/published-endpoint", () => ({ PublishedEndpoint: () => null }));

afterEach(cleanup);

it("fills the form from a workflow already in the query cache on the first render", () => {
  // Designer -> Settings: the workflow query is cached, so data exists on render one.
  // The refetch never settles, so only the cached copy can seed the fields.
  vi.mocked(getWorkflow).mockReturnValue(new Promise(() => {}));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["workflow", "wf-1"], {
    id: "wf-1",
    userId: "u1",
    name: "Quarterly report",
    description: "Builds the report",
    category: "analytics",
    tags: ["sales", "crm"],
    isPublic: true,
    isTemplate: true,
    nodes: [],
    edges: [],
  });
  render(
    <QueryClientProvider client={client}>
      <SettingsPage />
    </QueryClientProvider>
  );

  expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Quarterly report");
  expect((screen.getByLabelText(/Description/) as HTMLTextAreaElement).value).toBe(
    "Builds the report"
  );
  expect((screen.getByLabelText(/Category/) as HTMLInputElement).value).toBe("analytics");
  expect((screen.getByLabelText(/Tags/) as HTMLInputElement).value).toBe("sales, crm");
  expect(screen.getByRole("button", { name: "Public" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Template" })).toBeVisible();
});
