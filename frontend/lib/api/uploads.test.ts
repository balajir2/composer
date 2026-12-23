import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next-auth/react", () => ({ getSession: vi.fn().mockResolvedValue(null) }));

import { extractDocumentText } from "./uploads";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockResolvedValue({
    ok: true,
    json: async () => ({
      filename: "a.pdf",
      content_type: "application/pdf",
      size_bytes: 1,
      text: "x",
    }),
  });
  vi.stubGlobal("fetch", fetchMock);
});

describe("extractDocumentText", () => {
  const file = new File(["x"], "a.pdf", { type: "application/pdf" });

  it("posts to the plain URL by default", async () => {
    await extractDocumentText(file);
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(/\/uploads\/extract-text$/);
  });

  it("posts to the plain URL when pageMarkers is false", async () => {
    await extractDocumentText(file, { pageMarkers: false });
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(/\/uploads\/extract-text$/);
  });

  it("adds page_markers=true when pageMarkers is true", async () => {
    await extractDocumentText(file, { pageMarkers: true });
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(
      /\/uploads\/extract-text\?page_markers=true$/
    );
  });
});
