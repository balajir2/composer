import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerApiError } from "@/lib/api/client";

const api = vi.hoisted(() => ({
  getDocumentsNav: vi.fn(),
  getSearchIndex: vi.fn().mockResolvedValue([]),
  getSteps: vi.fn(),
  getStep: vi.fn(),
}));
vi.mock("@/lib/api/documents", () => api);
vi.mock("next/navigation", () => ({ usePathname: () => "/docs/flows/steps" }));

import { StepIndex, StepPage } from "./step-reference";

function wrap(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  for (const fn of Object.values(api)) fn.mockReset();
  api.getSearchIndex.mockResolvedValue([]);
  api.getDocumentsNav.mockResolvedValue({ sections: [] });
});
afterEach(cleanup);

const SUMMARIES = [
  { type: "start", label: "Start", category: "Flow", purpose: "Begins the run." },
  { type: "if-else", label: "If / Else", category: "Flow", purpose: "Branches on a condition." },
  { type: "agent", label: "Agent", category: "AI", purpose: "Calls a model." },
  { type: "transform", label: "Transform", category: "Data", purpose: "Reshapes data." },
  { type: "http", label: "HTTP", category: "Integrations", purpose: "Calls an API." },
  { type: "file-trigger", label: "File trigger", category: "Files", purpose: "Reads a file." },
  {
    type: "user-approval",
    label: "User approval",
    category: "People",
    purpose: "Waits for a person.",
  },
];

describe("StepIndex", () => {
  it("groups the cards under each category in backend order, linking to the step page", async () => {
    api.getSteps.mockResolvedValue(SUMMARIES);
    wrap(<StepIndex />);
    await screen.findByRole("heading", { level: 2, name: "Flow" });
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Flow", "AI", "Data", "Integrations", "Files", "People"]);
    const link = screen.getByRole("link", { name: /If \/ Else/ });
    expect(link).toHaveAttribute("href", "/docs/flows/steps/if-else");
    expect(within(link).getByText("Branches on a condition.")).toBeInTheDocument();
    const flowSection = screen.getByRole("heading", { name: "Flow" }).closest("section")!;
    expect(within(flowSection).getAllByRole("link")).toHaveLength(2);
  });

  it("offers a retry when the catalogue fails to load", async () => {
    api.getSteps.mockRejectedValueOnce(new Error("boom")).mockResolvedValue(SUMMARIES);
    wrap(<StepIndex />);
    await screen.findByText("Check your connection and try again.");
    screen.getByRole("button", { name: "Retry" }).click();
    await screen.findByRole("heading", { level: 2, name: "Flow" });
  });
});

const STEP = {
  type: "http",
  label: "HTTP",
  category: "Integrations",
  purpose: "Calls an HTTP API.",
  credentials: ["An API key for the target service"],
  fields: [
    {
      name: "url",
      type: "string",
      required: true,
      default: null,
      description: "Target URL",
      secret: false,
    },
    {
      name: "method",
      type: "string",
      required: false,
      default: "'GET'",
      description: null,
      secret: false,
    },
    {
      name: "apiKey",
      type: "string",
      required: false,
      default: null,
      description: "Key",
      secret: true,
    },
  ],
  notes: ["Retries twice.", "Waits for all paths."],
};

describe("StepPage", () => {
  it("renders the settings table under the #settings heading with its five columns", async () => {
    api.getStep.mockResolvedValue(STEP);
    wrap(<StepPage type="http" />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Settings" });
    expect(heading).toHaveAttribute("id", "settings");
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers).toEqual(["Name", "Type", "Required", "Default", "Description"]);
    const row = screen.getByRole("row", { name: /url/ });
    expect(within(row).getByText("Yes")).toBeInTheDocument();
    expect(within(row).getByText("Target URL")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /method/ })).toHaveTextContent("'GET'");
    expect(screen.getByRole("heading", { level: 1, name: "HTTP" })).toBeInTheDocument();
    expect(screen.getByText("Calls an HTTP API.")).toBeInTheDocument();
  });

  it("marks secret fields with a lock and 'Stored encrypted', and no default", async () => {
    api.getStep.mockResolvedValue(STEP);
    wrap(<StepPage type="http" />);
    const row = await screen.findByRole("row", { name: /apiKey/ });
    expect(within(row).getByText("Stored encrypted")).toBeInTheDocument();
    expect(within(row).getByLabelText("Secret")).toBeInTheDocument();
  });

  it("lists behaviour notes and credentials", async () => {
    api.getStep.mockResolvedValue(STEP);
    wrap(<StepPage type="http" />);
    const behaviour = await screen.findByRole("heading", { level: 2, name: "Behaviour" });
    const list = behaviour.nextElementSibling as HTMLElement;
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((l) => l.textContent)
    ).toEqual(["Retries twice.", "Waits for all paths."]);
    expect(screen.getByRole("heading", { level: 2, name: "Credentials" })).toBeInTheDocument();
    expect(screen.getByText("An API key for the target service")).toBeInTheDocument();
  });

  it("omits Credentials when there are none and shows the breadcrumb trail", async () => {
    api.getStep.mockResolvedValue({ ...STEP, credentials: [] });
    wrap(<StepPage type="http" />);
    await screen.findByRole("heading", { level: 2, name: "Settings" });
    expect(screen.queryByRole("heading", { name: "Credentials" })).not.toBeInTheDocument();
    const crumbs = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
    expect(crumbs.getByRole("link", { name: "Step reference" })).toHaveAttribute(
      "href",
      "/docs/flows/steps"
    );
    expect(crumbs.getByText("HTTP")).toHaveAttribute("aria-current", "page");
  });

  it("renders not-found for an unknown step type", async () => {
    api.getStep.mockRejectedValue(new ComposerApiError(404, "not found"));
    wrap(<StepPage type="nope" />);
    await waitFor(() => expect(screen.getByText("Page not found")).toBeInTheDocument());
  });
});
