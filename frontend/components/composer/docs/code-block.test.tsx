import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const shiki = vi.hoisted(() => ({
  codeToHtml: vi.fn(),
  theme: "light" as string,
}));
vi.mock("shiki", () => ({ codeToHtml: shiki.codeToHtml }));
vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: shiki.theme }) }));

import { CodeBlock } from "./code-block";

beforeEach(() => {
  shiki.theme = "light";
  shiki.codeToHtml.mockReset();
  shiki.codeToHtml.mockResolvedValue('<pre class="shiki"><code>HIGHLIGHTED</code></pre>');
});
afterEach(cleanup);

describe("CodeBlock", () => {
  it("shows the plain code immediately, then the highlighted output", async () => {
    render(<CodeBlock code={"a < b"} language="python" />);
    expect(screen.getByText("a < b")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("HIGHLIGHTED")).toBeInTheDocument());
    expect(shiki.codeToHtml).toHaveBeenCalledWith("a < b", {
      lang: "python",
      theme: "github-light",
    });
  });

  it("picks the dark theme from next-themes", async () => {
    shiki.theme = "dark";
    render(<CodeBlock code="x" language="ts" />);
    await waitFor(() => expect(shiki.codeToHtml).toHaveBeenCalled());
    expect(shiki.codeToHtml.mock.calls[0]?.[1]).toMatchObject({ theme: "github-dark" });
  });

  it("keeps the plain code when shiki cannot highlight the language", async () => {
    shiki.codeToHtml.mockRejectedValue(new Error("unknown language"));
    render(<CodeBlock code="odd" language="nope" />);
    await waitFor(() => expect(shiki.codeToHtml).toHaveBeenCalled());
    expect(screen.getByText("odd")).toBeInTheDocument();
  });

  it("shows the language label", () => {
    render(<CodeBlock code="x" language="bash" />);
    expect(screen.getByText("bash")).toBeInTheDocument();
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
});
