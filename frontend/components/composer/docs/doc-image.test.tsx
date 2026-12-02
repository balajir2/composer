import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ apiFetchBlob: vi.fn() }));
vi.mock("@/lib/api/client", () => api);

import { DocImage } from "./doc-image";

const createObjectURL = vi.fn(() => "blob:fake-1");
const revokeObjectURL = vi.fn();
beforeEach(() => {
  api.apiFetchBlob.mockReset();
  createObjectURL.mockClear();
  revokeObjectURL.mockClear();
  Object.assign(URL, { createObjectURL, revokeObjectURL });
});
afterEach(cleanup);

describe("DocImage", () => {
  it("fetches the asset with auth and shows it from a blob URL", async () => {
    api.apiFetchBlob.mockResolvedValue(new Blob(["x"]));
    render(<DocImage src="/documents/assets/a.png" alt="Diagram" />);
    const img = await screen.findByRole("img", { name: "Diagram" });
    expect(img).toHaveAttribute("src", "blob:fake-1");
    expect(api.apiFetchBlob).toHaveBeenCalledWith("/documents/assets/a.png");
  });

  it("falls back to the alt text when the fetch fails", async () => {
    api.apiFetchBlob.mockRejectedValue(new Error("404"));
    render(<DocImage src="/documents/assets/missing.png" alt="Missing diagram" />);
    await waitFor(() => expect(screen.getByText("Missing diagram")).toBeInTheDocument());
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("revokes the blob URL on unmount", async () => {
    api.apiFetchBlob.mockResolvedValue(new Blob(["x"]));
    const { unmount } = render(<DocImage src="/documents/assets/a.png" alt="A" />);
    await screen.findByRole("img");
    unmount();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:fake-1");
  });
});
