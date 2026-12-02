import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerApiError } from "@/lib/api/client";

const api = vi.hoisted(() => ({
  getDocumentsNav: vi.fn(),
  getSearchIndex: vi.fn().mockResolvedValue([]),
  getWorkflowDoc: vi.fn(),
}));
const auth = vi.hoisted(() => ({ session: {} as Record<string, unknown> }));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs/flows/workflows/w1" }));
vi.mock("next-auth/react", () => ({ useSession: () => ({ data: auth.session }) }));
vi.mock("./workflow-graph", () => ({
  WorkflowGraph: ({ nodes }: { nodes: unknown[] }) => <div data-testid="graph">{nodes.length}</div>,
}));

import { WorkflowDocView } from "./workflow-doc-view";

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <WorkflowDocView id="w1" />
    </QueryClientProvider>
  );
}

const node = (id: string, type: string, label: string, branch = false) => ({
  id,
  type,
  label,
  position: { x: 0, y: 0 },
  waits: false,
  branch,
  loop: false,
});

const DOC = {
  id: "w1",
  name: "Onboarding",
  description: "Welcomes new hires.",
  ownerId: "owner-1",
  status: "production",
  isPublic: false,
  updatedAt: "2026-11-30T10:00:00Z",
  nodes: [
    node("s", "start", "Start"),
    node("i", "if-else", "Is manager", true),
    node("e", "email", "Send email"),
  ],
  edges: [],
  inputs: [
    {
      name: "employee",
      type: "string",
      required: true,
      description: "Who joins",
      defaultValue: null,
    },
    { name: "team", type: "string", required: false, description: "", defaultValue: "ops" },
  ],
  steps: [
    {
      id: "s",
      type: "start",
      label: "Start",
      settings: [],
      next: [{ source: "s", target: "i", branch: null }],
    },
    {
      id: "i",
      type: "if-else",
      label: "Is manager",
      settings: [["condition", "role == 'manager'"]],
      next: [{ source: "i", target: "e", branch: "true" }],
    },
    {
      id: "e",
      type: "email",
      label: "Send email",
      settings: [
        ["apiKey", "••••"],
        ["to", "a@b.c"],
      ],
      next: [],
    },
  ],
  warnings: [
    {
      code: "missing_branch",
      nodeId: "i",
      branch: "false",
      message: "Branch 'false' leads nowhere.",
    },
  ],
  outputs: ["summary", "sent"],
};

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  api.getDocumentsNav.mockReset();
  api.getSearchIndex.mockResolvedValue([]);
  api.getDocumentsNav.mockResolvedValue({ sections: [] });
  api.getWorkflowDoc.mockReset();
  api.getWorkflowDoc.mockResolvedValue(DOC);
  auth.session = { role: "member", user: { id: "someone-else" } };
});
afterEach(cleanup);

describe("WorkflowDocView", () => {
  it("shows the name, status, update date and description", async () => {
    renderView();
    expect(
      await screen.findByRole("heading", { level: 1, name: "Onboarding" })
    ).toBeInTheDocument();
    expect(screen.getByText("production")).toBeInTheDocument();
    expect(screen.getByText(/^Updated /)).toBeInTheDocument();
    expect(screen.getByText("Welcomes new hires.")).toBeInTheDocument();
    expect(screen.getByTestId("graph")).toHaveTextContent("3");
  });

  it("hides Open in Designer from a non-owner member but offers Run", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, warnings: [] });
    renderView();
    await screen.findByRole("heading", { level: 1, name: "Onboarding" });
    expect(screen.queryByRole("link", { name: "Open in Designer" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Run" })).toHaveAttribute("href", "/runs/w1");
  });

  it("offers Open in Designer to the owner", async () => {
    auth.session = { role: "member", user: { id: "owner-1" } };
    renderView();
    expect(await screen.findByRole("link", { name: "Open in Designer" })).toHaveAttribute(
      "href",
      "/designer/w1"
    );
  });

  it("offers Open in Designer to an admin who is not the owner", async () => {
    auth.session = { role: "admin", user: { id: "admin-9" } };
    renderView();
    expect(await screen.findByRole("link", { name: "Open in Designer" })).toBeInTheDocument();
  });

  it("does not treat a missing owner or session id as ownership", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, ownerId: null });
    auth.session = { role: "member" };
    renderView();
    await screen.findByRole("heading", { level: 1, name: "Onboarding" });
    expect(screen.queryByRole("link", { name: "Open in Designer" })).not.toBeInTheDocument();
  });

  it("lists steps in run order with type links, settings and where branches lead", async () => {
    renderView();
    const heading = await screen.findByRole("heading", { level: 2, name: "Steps" });
    const list = heading.nextElementSibling as HTMLElement;
    const steps = within(list).getAllByTestId("step");
    expect(steps.map((li) => within(li).getByRole("heading").textContent)).toEqual([
      "Start",
      "Is manager",
      "Send email",
    ]);
    const second = steps[1]!;
    expect(within(second).getByRole("link", { name: "Step reference: If / Else" })).toHaveAttribute(
      "href",
      "/docs/flows/steps/if-else"
    );
    expect(within(second).getByText("condition")).toBeInTheDocument();
    expect(within(second).getByText("role == 'manager'")).toBeInTheDocument();
    expect(within(second).getByText(/true → Send email/)).toBeInTheDocument();
    expect(within(steps[2]!).getByText("••••")).toBeInTheDocument();
  });

  it("renders the inputs table, outputs and a warning callout", async () => {
    renderView();
    const inputs = await screen.findByRole("heading", { level: 2, name: "Inputs" });
    const table = inputs.nextElementSibling as HTMLElement;
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((h) => h.textContent)
    ).toEqual(["Name", "Type", "Required", "Default", "Description"]);
    expect(within(table).getByRole("row", { name: /employee/ })).toHaveTextContent("Yes");
    expect(within(table).getByRole("row", { name: /team/ })).toHaveTextContent("ops");
    expect(screen.getByText("Branch 'false' leads nowhere.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Warnings" })).toBeInTheDocument();
    const outputs = screen.getByRole("heading", { level: 2, name: "Outputs" });
    expect(
      within(outputs.nextElementSibling as HTMLElement).getByText("summary")
    ).toBeInTheDocument();
  });

  it("omits Warnings and explains empty Inputs and Outputs", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, warnings: [], inputs: [], outputs: [] });
    renderView();
    await screen.findByRole("heading", { level: 1, name: "Onboarding" });
    expect(screen.queryByRole("heading", { name: "Warnings" })).not.toBeInTheDocument();
    expect(screen.getByText("This workflow takes no inputs.")).toBeInTheDocument();
    expect(screen.getByText("This workflow declares no outputs.")).toBeInTheDocument();
  });

  it("renders the not-found text for a 404", async () => {
    api.getWorkflowDoc.mockRejectedValue(new ComposerApiError(404, "nope"));
    renderView();
    await waitFor(() =>
      expect(
        screen.getByText("This workflow doesn't exist or you don't have access to it.")
      ).toBeInTheDocument()
    );
    expect(screen.getByText("Page not found")).toBeInTheDocument();
  });

  it("renders markup-like workflow content as literal text", async () => {
    const IMG = "<img src=x onerror=alert(1)>";
    const SCRIPT = "<script>alert(1)</script>";
    api.getWorkflowDoc.mockResolvedValue({
      ...DOC,
      name: `Name ${IMG}`,
      description: `Desc ${SCRIPT}`,
      steps: [
        {
          id: "s",
          type: "start",
          label: `Label ${IMG}`,
          settings: [["prompt", `Value ${SCRIPT}`]],
          next: [{ source: "s", target: "e", branch: `br ${IMG}` }],
        },
        { id: "e", type: "end", label: "End", settings: [], next: [] },
      ],
      warnings: [{ code: "x", nodeId: "s", branch: null, message: `Warn ${SCRIPT}` }],
    });
    const { container } = renderView();
    expect(
      await screen.findByRole("heading", { level: 1, name: `Name ${IMG}` })
    ).toBeInTheDocument();
    expect(screen.getByText(`Desc ${SCRIPT}`)).toBeInTheDocument();
    expect(screen.getByText(`Label ${IMG}`)).toBeInTheDocument();
    expect(screen.getByText(`Value ${SCRIPT}`)).toBeInTheDocument();
    expect(screen.getByText(`Warn ${SCRIPT}`)).toBeInTheDocument();
    expect(screen.getByText(`br ${IMG} → End`)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  const MIXED = [
    { code: "missing_branch", nodeId: "i", branch: "false", message: "False leads nowhere." },
    { code: "join_mixed_inputs", nodeId: "e", branch: null, message: "Join mixes inputs." },
    { code: "loop_repeats", nodeId: "e", branch: null, message: "Runs once per loop." },
    { code: "unknown_variable", nodeId: "e", branch: null, message: "Unknown variable x." },
  ];

  it("groups blocking warnings under Can't run yet and advisory ones under Advice", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, warnings: MIXED });
    renderView();
    const blocking = (await screen.findByRole("heading", { name: "Can't run yet" }))
      .nextElementSibling as HTMLElement;
    expect(
      within(blocking)
        .getAllByRole("listitem")
        .map((l) => l.textContent)
    ).toEqual(["False leads nowhere.", "Join mixes inputs."]);
    const advice = screen.getByRole("heading", { name: "Advice" })
      .nextElementSibling as HTMLElement;
    expect(
      within(advice)
        .getAllByRole("listitem")
        .map((l) => l.textContent)
    ).toEqual(["Runs once per loop.", "Unknown variable x."]);
  });

  it("omits the group that has no warnings", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, warnings: [MIXED[2]] });
    renderView();
    await screen.findByRole("heading", { name: "Advice" });
    expect(screen.queryByRole("heading", { name: "Can't run yet" })).not.toBeInTheDocument();
  });

  it("disables Run, with an explanation, while a blocking warning exists", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, warnings: MIXED });
    renderView();
    const run = await screen.findByRole("button", { name: "Run" });
    expect(run).toHaveAttribute("aria-disabled", "true");
    expect(screen.queryByRole("link", { name: "Run" })).not.toBeInTheDocument();
    expect(screen.getByText("Fix the issues below before running")).toBeInTheDocument();
  });

  it("keeps Run enabled when warnings are only advisory", async () => {
    api.getWorkflowDoc.mockResolvedValue({ ...DOC, warnings: [MIXED[2], MIXED[3]] });
    renderView();
    expect(await screen.findByRole("link", { name: "Run" })).toHaveAttribute("href", "/runs/w1");
    expect(screen.queryByText("Fix the issues below before running")).not.toBeInTheDocument();
  });
});
