import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SaveControls } from "./save-controls";

vi.mock("@/lib/api/executions", () => ({ createExecution: vi.fn() }));
vi.mock("@/lib/api/uploads", () => ({ extractDocumentText: vi.fn() }));

const MESSAGE =
  'User approval step "approval-1" has no "rejected" path. Connect its "rejected" handle to a step (for example End).';

function renderControls(warnings?: Parameters<typeof SaveControls>[0]["warnings"]) {
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <SaveControls
        workflowId="wf1"
        saveStatus="saved"
        onSave={vi.fn()}
        getCurrentNodes={() => []}
        onExecutionStarted={vi.fn()}
        warnings={warnings}
      />
    </QueryClientProvider>
  );
}

describe("SaveControls warnings", () => {
  it("summarises the server's warnings next to Save / Run", () => {
    renderControls([
      {
        code: "missing_branch",
        nodeId: "approval-1",
        branch: "rejected",
        message: MESSAGE,
        blocking: true,
      },
    ]);
    const box = screen.getByTestId("save-warnings");
    expect(box).toHaveTextContent("1 problem");
    expect(box).toHaveTextContent(MESSAGE);
  });

  it("shows a warning without a branch and does not claim the workflow can't run", () => {
    const msg = 'Step "Set it" uses {{x}} in stateValue, which no Start input defines.';
    renderControls([
      { code: "unknown_variable", nodeId: "ss", branch: null, message: msg, blocking: false },
    ]);
    const box = screen.getByTestId("save-warnings");
    expect(box).toHaveTextContent("1 problem");
    expect(box).not.toHaveTextContent("can't run yet");
    expect(box).toHaveTextContent(msg);
  });

  it("says the workflow can't run yet for a join_mixed_inputs warning", () => {
    const msg = 'Step "j" mixes parallel paths with alternative paths in a way it cannot ...';
    renderControls([
      { code: "join_mixed_inputs", nodeId: "j", branch: null, message: msg, blocking: true },
    ]);
    const box = screen.getByTestId("save-warnings");
    expect(box).toHaveTextContent("1 problem: this workflow can't run yet");
    expect(box).toHaveTextContent(msg);
  });

  it("shows a loop warning without claiming the workflow can't run", () => {
    const msg =
      'Step "M" runs once per loop iteration of "Loop" (w), plus once after the loop ends.';
    renderControls([
      { code: "loop_repeats", nodeId: "M", branch: null, message: msg, blocking: false },
    ]);
    const box = screen.getByTestId("save-warnings");
    expect(box).toHaveTextContent("1 problem");
    expect(box).not.toHaveTextContent("can't run yet");
    expect(box).toHaveTextContent(msg);
  });

  it("shows a lane-escape warning without claiming the workflow can't run", () => {
    const msg = 'Step "j" waits for every parallel path, but the path through "c" can finish ...';
    renderControls([
      { code: "join_lane_escapes", nodeId: "j", branch: null, message: msg, blocking: false },
    ]);
    const box = screen.getByTestId("save-warnings");
    expect(box).toHaveTextContent("1 problem");
    expect(box).not.toHaveTextContent("can't run yet");
    expect(box).toHaveTextContent(msg);
  });

  it("shows nothing when there are no warnings", () => {
    renderControls([]);
    expect(screen.queryByTestId("save-warnings")).toBeNull();
  });
});
