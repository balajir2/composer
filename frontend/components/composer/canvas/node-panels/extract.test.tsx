import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ExtractPanel from "./extract";

vi.mock("@/lib/api/llm-models", () => ({ listEnabledLlmModels: vi.fn().mockResolvedValue([]) }));

function wrap(children: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

const ALLOWED_KEYS = new Set([
  "input",
  "inputVariable",
  "schema",
  "jsonSchema",
  "model",
  "outputShape",
  "instructions",
  "exampleOutput",
  "documentMode",
  "assemblyModel",
  "pagesPerBatch",
  "knownValues",
  "label",
]);

describe("ExtractPanel", () => {
  it("editing the input field calls onChange with input, not inputVariable", () => {
    const onChange = vi.fn();
    render(<ExtractPanel data={{}} onChange={onChange} currentNodeId="ex-1" />);
    fireEvent.change(screen.getByLabelText(/^Input/), {
      target: { value: "{{lastOutput}}" },
    });
    expect(onChange).toHaveBeenCalledWith({ input: "{{lastOutput}}" });
  });

  it("entering valid JSON schema calls onChange with a parsed jsonSchema object", () => {
    const onChange = vi.fn();
    render(<ExtractPanel data={{}} onChange={onChange} currentNodeId="ex-1" />);
    fireEvent.change(screen.getByLabelText(/Output schema/), {
      target: { value: '{"name": "string"}' },
    });
    expect(onChange).toHaveBeenCalledWith({ jsonSchema: { name: "string" } });
  });

  it("entering invalid JSON schema shows an inline error and does not call onChange with jsonSchema", () => {
    const onChange = vi.fn();
    render(<ExtractPanel data={{}} onChange={onChange} currentNodeId="ex-1" />);
    fireEvent.change(screen.getByLabelText(/Output schema/), {
      target: { value: "{bad json" },
    });
    expect(screen.getByText(/Invalid JSON/)).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalledWith(
      expect.objectContaining({ jsonSchema: expect.anything() })
    );
  });

  it("migrates legacy inputVariable/schema fields to canonical names on load", () => {
    const onChange = vi.fn();
    render(
      <ExtractPanel
        data={{ inputVariable: "state.text", schema: '{"a": "string"}' }}
        onChange={onChange}
        currentNodeId="ex-1"
      />
    );
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        input: "state.text",
        jsonSchema: { a: "string" },
        inputVariable: undefined,
        schema: undefined,
      })
    );
  });

  it("an old step shows the upgrade banner and the three old fields", () => {
    const onChange = vi.fn();
    render(wrap(<ExtractPanel data={{}} onChange={onChange} currentNodeId="ex-1" />));
    expect(screen.getByText(/This step uses the old output/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Input/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Output schema/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Model \(optional\)/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Instructions")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Upgrade" }));
    expect(onChange).toHaveBeenCalledWith({ outputShape: "v2" });
  });

  it("an upgraded step shows the new fields and no banner", () => {
    render(
      wrap(<ExtractPanel data={{ outputShape: "v2" }} onChange={vi.fn()} currentNodeId="ex-1" />)
    );
    expect(screen.queryByText(/This step uses the old output/)).toBeNull();
    for (const l of ["Document", "Instructions", "Example output (optional)", "Long documents"]) {
      expect(screen.getByLabelText(l)).toBeInTheDocument();
    }
    expect(screen.getByLabelText(/Output schema/)).toBeInTheDocument();
    expect(screen.getByText("Results are better with instructions.")).toBeInTheDocument();
  });

  it.each([
    ["auto", true],
    ["pages", true],
    ["whole", false],
  ])("Advanced section for documentMode %s: %s", (mode, shown) => {
    render(
      wrap(
        <ExtractPanel
          data={{ outputShape: "v2", documentMode: mode }}
          onChange={vi.fn()}
          currentNodeId="ex-1"
        />
      )
    );
    expect(screen.queryByText("Advanced") !== null).toBe(shown);
  });

  it("bad example JSON shows an error but still stores the text", () => {
    const onChange = vi.fn();
    render(
      wrap(
        <ExtractPanel
          data={{ outputShape: "v2", exampleOutput: "{nope" }}
          onChange={onChange}
          currentNodeId="ex-1"
        />
      )
    );
    expect(screen.getByText("Invalid JSON.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Example output (optional)"), {
      target: { value: "{nope2" },
    });
    expect(onChange).toHaveBeenCalledWith({ exampleOutput: "{nope2" });
  });

  it("loading instructions from a file writes them", async () => {
    const onChange = vi.fn();
    render(
      wrap(<ExtractPanel data={{ outputShape: "v2" }} onChange={onChange} currentNodeId="ex-1" />)
    );
    fireEvent.change(screen.getByLabelText("Load instructions from file"), {
      target: { files: [new File(["Skip footers."], "i.md")] },
    });
    await waitFor(() => expect(onChange).toHaveBeenCalledWith({ instructions: "Skip footers." }));
  });

  it("clamps pages per batch and never writes a key the backend forbids", () => {
    const onChange = vi.fn();
    render(
      wrap(<ExtractPanel data={{ outputShape: "v2" }} onChange={onChange} currentNodeId="ex-1" />)
    );
    const pages = screen.getByLabelText("Pages per batch");
    fireEvent.change(pages, { target: { value: "50" } });
    fireEvent.blur(pages);
    expect(onChange).toHaveBeenCalledWith({ pagesPerBatch: 10 });
    fireEvent.change(screen.getByLabelText("Long documents"), { target: { value: "pages" } });
    fireEvent.change(screen.getByLabelText("Instructions"), { target: { value: "x" } });
    fireEvent.change(screen.getByLabelText("Document"), { target: { value: "{{a}}" } });
    fireEvent.change(screen.getByLabelText(/Output schema/), { target: { value: '{"a":1}' } });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "anthropic" } });
    fireEvent.change(screen.getByLabelText("Assembly model"), { target: { value: "openai" } });
    for (const [patch] of onChange.mock.calls) {
      for (const key of Object.keys(patch)) expect(ALLOWED_KEYS.has(key)).toBe(true);
    }
    expect(onChange.mock.calls.length).toBeGreaterThan(5);
  });

  it("the schema placeholder is a real JSON Schema", () => {
    render(wrap(<ExtractPanel data={{}} onChange={vi.fn()} currentNodeId="ex-1" />));
    const placeholder = screen.getByLabelText(/Output schema/).getAttribute("placeholder") ?? "";
    expect(JSON.parse(placeholder).type).toBe("object");
  });

  it("pages per batch can be cleared and retyped; it commits clamped on blur or Enter", () => {
    const onChange = vi.fn();
    render(
      wrap(<ExtractPanel data={{ outputShape: "v2" }} onChange={onChange} currentNodeId="ex-1" />)
    );
    const pages = screen.getByLabelText("Pages per batch") as HTMLInputElement;
    fireEvent.change(pages, { target: { value: "" } });
    expect(pages.value).toBe("");
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.change(pages, { target: { value: "7" } });
    fireEvent.blur(pages);
    expect(onChange).toHaveBeenLastCalledWith({ pagesPerBatch: 7 });
    fireEvent.change(pages, { target: { value: "25" } });
    fireEvent.blur(pages);
    expect(onChange).toHaveBeenLastCalledWith({ pagesPerBatch: 10 });
    fireEvent.change(pages, { target: { value: "" } });
    fireEvent.blur(pages);
    expect(onChange).toHaveBeenLastCalledWith({ pagesPerBatch: 3 });
    fireEvent.change(pages, { target: { value: "5" } });
    fireEvent.keyDown(pages, { key: "Enter" });
    expect(onChange).toHaveBeenLastCalledWith({ pagesPerBatch: 5 });
  });

  it("the model provider follows the step when the selected step changes", () => {
    const { rerender } = render(
      wrap(
        <ExtractPanel
          data={{ outputShape: "v2", model: "openai/gpt-x" }}
          onChange={vi.fn()}
          currentNodeId="ex-1"
        />
      )
    );
    expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe("openai");
    rerender(
      wrap(
        <ExtractPanel
          data={{ outputShape: "v2", model: "anthropic/claude-sonnet-5-5" }}
          onChange={vi.fn()}
          currentNodeId="ex-2"
        />
      )
    );
    expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe("anthropic");
  });
});

describe("ExtractPanel known values", () => {
  const upgraded = { outputShape: "v2" };

  it("writes a parsed object of field paths to templates", () => {
    const onChange = vi.fn();
    render(wrap(<ExtractPanel data={upgraded} onChange={onChange} currentNodeId="x" />));
    fireEvent.change(screen.getByLabelText("Known values (optional)"), {
      target: { value: '{"document.sha256": "{{file.sha256}}"}' },
    });
    expect(onChange).toHaveBeenCalledWith({
      knownValues: { "document.sha256": "{{file.sha256}}" },
    });
  });

  it("shows an error and does not save a non-text value or broken JSON", () => {
    const onChange = vi.fn();
    render(wrap(<ExtractPanel data={upgraded} onChange={onChange} currentNodeId="x" />));
    const box = screen.getByLabelText("Known values (optional)");
    fireEvent.change(box, { target: { value: '{"document.page_count": 5}' } });
    expect(screen.getByText(/Each value must be text/)).toBeTruthy();
    fireEvent.change(box, { target: { value: "{" } });
    expect(screen.getByText("Invalid JSON.")).toBeTruthy();
    expect(onChange).not.toHaveBeenCalledWith(
      expect.objectContaining({ knownValues: expect.anything() })
    );
  });

  it("clears the field when emptied and shows a saved value", () => {
    const onChange = vi.fn();
    render(
      wrap(
        <ExtractPanel
          data={{ ...upgraded, knownValues: { file_name: "{{file.name}}" } }}
          onChange={onChange}
          currentNodeId="x"
        />
      )
    );
    const box = screen.getByLabelText("Known values (optional)") as HTMLTextAreaElement;
    expect(JSON.parse(box.value)).toEqual({ file_name: "{{file.name}}" });
    fireEvent.change(box, { target: { value: "" } });
    expect(onChange).toHaveBeenCalledWith({ knownValues: undefined });
  });
});
