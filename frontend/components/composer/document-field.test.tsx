import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const { extractDocumentText } = vi.hoisted(() => ({ extractDocumentText: vi.fn() }));
vi.mock("@/lib/api/uploads", () => ({ extractDocumentText }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { DocumentField } from "./document-field";

const registered = { name: "doc" } as never;

function pick(container: HTMLElement) {
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new File(["x"], "a.pdf", { type: "application/pdf" });
  fireEvent.change(input, { target: { files: [file] } });
}

beforeEach(() => {
  extractDocumentText.mockReset();
  extractDocumentText.mockResolvedValue({
    filename: "a.pdf",
    content_type: "application/pdf",
    size_bytes: 10,
    text: "hello",
  });
});

describe("DocumentField pageMarkers", () => {
  it("passes pageMarkers: true through to extractDocumentText", async () => {
    const { container } = render(
      <DocumentField
        name="doc"
        required={false}
        setValue={vi.fn()}
        registered={registered}
        pageMarkers
      />
    );
    pick(container);
    await waitFor(() => expect(extractDocumentText).toHaveBeenCalledTimes(1));
    expect(extractDocumentText.mock.calls[0]?.[1]).toEqual({ pageMarkers: true });
    await screen.findByText(/chars extracted/);
  });

  it("passes pageMarkers: false by default", async () => {
    const { container } = render(
      <DocumentField name="doc" required={false} setValue={vi.fn()} registered={registered} />
    );
    pick(container);
    await waitFor(() => expect(extractDocumentText).toHaveBeenCalledTimes(1));
    expect(extractDocumentText.mock.calls[0]?.[1]).toEqual({ pageMarkers: false });
  });
});
