import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mm = vi.hoisted(() => ({ initialize: vi.fn(), render: vi.fn(), theme: "light" }));
vi.mock("mermaid", () => ({ default: { initialize: mm.initialize, render: mm.render } }));
vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: mm.theme }) }));

import { MermaidBlock } from "./mermaid-block";

beforeEach(() => {
  mm.theme = "light";
  mm.initialize.mockReset();
  mm.render.mockReset();
});
afterEach(cleanup);

describe("MermaidBlock", () => {
  it("initialises in strict mode and draws the diagram", async () => {
    mm.render.mockResolvedValue({ svg: '<svg data-testid="drawn"></svg>' });
    render(<MermaidBlock code="graph TD; A-->B" />);
    await waitFor(() => expect(screen.getByTestId("drawn")).toBeInTheDocument());
    expect(mm.initialize).toHaveBeenCalledWith({
      startOnLoad: false,
      securityLevel: "strict",
      suppressErrorRendering: true,
      theme: "default",
    });
    expect(mm.render.mock.calls[0]?.[1]).toBe("graph TD; A-->B");
  });

  it("uses the dark theme in dark mode", async () => {
    mm.theme = "dark";
    mm.render.mockResolvedValue({ svg: "<svg></svg>" });
    render(<MermaidBlock code="graph TD; A-->B" />);
    await waitFor(() => expect(mm.render).toHaveBeenCalled());
    expect(mm.initialize.mock.calls[0]?.[0]).toMatchObject({ theme: "dark" });
  });

  it("shows the source and a notice when the diagram cannot be drawn", async () => {
    mm.render.mockRejectedValue(new Error("Parse error"));
    render(<MermaidBlock code="not a diagram" />);
    await waitFor(() => expect(screen.getByText("Diagram could not be drawn")).toBeInTheDocument());
    expect(screen.getByText("not a diagram")).toBeInTheDocument();
  });
});
