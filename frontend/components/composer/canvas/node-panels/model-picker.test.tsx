import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ModelPicker } from "./model-picker";

const { listEnabledLlmModels } = vi.hoisted(() => ({ listEnabledLlmModels: vi.fn() }));
vi.mock("@/lib/api/llm-models", () => ({ listEnabledLlmModels }));

function wrap(children: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

const model = (modelId: string) => ({ id: modelId, provider: "anthropic", modelId, label: "" });

beforeEach(() => {
  vi.clearAllMocks();
  listEnabledLlmModels.mockResolvedValue([model("claude-a"), model("claude-b")]);
});

describe("ModelPicker", () => {
  it("writes only the combined provider/model string", async () => {
    const onChange = vi.fn();
    render(
      wrap(<ModelPicker id="m" label="Model" value="" onChange={onChange} emptyHint="Default." />)
    );
    expect(screen.getByText("Default.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "anthropic" } });
    expect(onChange).toHaveBeenLastCalledWith("");
    fireEvent.change(await screen.findByLabelText("Select model"), {
      target: { value: "anthropic/claude-b" },
    });
    expect(onChange).toHaveBeenLastCalledWith("anthropic/claude-b");
    for (const call of onChange.mock.calls) expect(typeof call[0]).toBe("string");
  });

  it("warns when the stored model is no longer enabled", async () => {
    render(
      wrap(
        <ModelPicker
          id="m"
          label="Model"
          value="anthropic/claude-gone"
          onChange={vi.fn()}
          emptyHint="Default."
        />
      )
    );
    expect(await screen.findByText(/no longer available/)).toBeInTheDocument();
    expect(screen.getByText(/claude-gone \(unavailable/)).toBeInTheDocument();
  });
});
