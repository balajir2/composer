import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const hl = vi.hoisted(() => ({ highlightCode: vi.fn(), theme: "light" as string }));
vi.mock("./highlighter", () => ({ highlightCode: hl.highlightCode }));
vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: hl.theme }) }));

import { CodeBlock } from "./code-block";

beforeEach(() => {
  hl.theme = "light";
  hl.highlightCode.mockReset();
  hl.highlightCode.mockResolvedValue('<pre class="shiki"><code>HIGHLIGHTED</code></pre>');
});
afterEach(cleanup);

describe("CodeBlock", () => {
  it("shows the plain code immediately, then the highlighted output", async () => {
    render(<CodeBlock code={"a < b"} language="python" />);
    expect(screen.getByText("a < b")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("HIGHLIGHTED")).toBeInTheDocument());
    expect(hl.highlightCode).toHaveBeenCalledWith("a < b", "python", "github-light");
  });

  it("picks the dark theme from next-themes", async () => {
    hl.theme = "dark";
    render(<CodeBlock code="x" language="ts" />);
    await waitFor(() => expect(hl.highlightCode).toHaveBeenCalled());
    expect(hl.highlightCode.mock.calls[0]?.[2]).toBe("github-dark");
  });

  it("keeps the plain code when the language has no grammar or loading fails", async () => {
    hl.highlightCode.mockResolvedValueOnce(null);
    const { unmount } = render(<CodeBlock code="odd" language="nope" />);
    await waitFor(() => expect(hl.highlightCode).toHaveBeenCalled());
    expect(screen.getByText("odd")).toBeInTheDocument();
    unmount();
    hl.highlightCode.mockRejectedValueOnce(new Error("boom"));
    render(<CodeBlock code="odd2" language="python" />);
    await waitFor(() => expect(hl.highlightCode).toHaveBeenCalledTimes(2));
    expect(screen.getByText("odd2")).toBeInTheDocument();
  });

  it("shows the language label, and none for an unnamed fence", async () => {
    const { rerender } = render(<CodeBlock code="x" language="bash" />);
    expect(screen.getByText("bash")).toBeInTheDocument();
    await waitFor(() => expect(hl.highlightCode).toHaveBeenCalledTimes(1));
    rerender(<CodeBlock code="y" language="" />);
    expect(screen.queryByText("text")).toBeNull();
    expect(screen.getByText("y")).toBeInTheDocument();
    expect(hl.highlightCode).toHaveBeenCalledTimes(1);
  });

  it("copies the code and announces it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CodeBlock code="npm test" language="bash" />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /copy/i }));
    });
    expect(writeText).toHaveBeenCalledWith("npm test");
    expect(screen.getByRole("status")).toHaveTextContent("Copied");
  });

  it("says so when copying fails", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("denied"));
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CodeBlock code="npm test" language="bash" />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /copy/i }));
    });
    expect(screen.getByRole("status")).toHaveTextContent("Copy failed");
  });
});
