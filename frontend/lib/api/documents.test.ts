import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }));
vi.mock("./client", () => ({ apiFetch }));

import {
  getDocumentPage,
  getDocumentsNav,
  getSearchIndex,
  getStep,
  getSteps,
  getWorkflowDoc,
  listWorkflowDocs,
} from "./documents";

beforeEach(() => {
  apiFetch.mockReset();
  apiFetch.mockResolvedValue({});
});

describe("documents API", () => {
  it("calls each route", async () => {
    await getDocumentsNav();
    await getSearchIndex();
    await getSteps();
    expect(apiFetch.mock.calls.map((c) => c[0])).toEqual([
      "/documents",
      "/documents/search-index",
      "/documents/steps",
    ]);
  });

  it("keeps the slash in a page slug but encodes each segment", async () => {
    await getDocumentPage("manuals/getting-started");
    await getDocumentPage("a b/c?d");
    expect(apiFetch.mock.calls.map((c) => c[0])).toEqual([
      "/documents/page/manuals/getting-started",
      "/documents/page/a%20b/c%3Fd",
    ]);
  });

  it("encodes ids and step types", async () => {
    await getStep("http");
    await getWorkflowDoc("wf/1");
    expect(apiFetch.mock.calls.map((c) => c[0])).toEqual([
      "/documents/steps/http",
      "/documents/workflows/wf%2F1",
    ]);
  });

  it("builds the workflow list query only from given params", async () => {
    await listWorkflowDocs();
    await listWorkflowDocs({ limit: 25, offset: 50 });
    expect(apiFetch.mock.calls.map((c) => c[0])).toEqual([
      "/documents/workflows",
      "/documents/workflows?limit=25&offset=50",
    ]);
  });
});
