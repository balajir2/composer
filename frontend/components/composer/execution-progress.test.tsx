import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { subscribeExecution, type ComposerEventHandler } from "@/lib/ws";
import { ExecutionProgress } from "./execution-progress";

vi.mock("next-auth/react", () => ({ useSession: () => ({ data: { accessToken: "token" } }) }));
vi.mock("@/lib/ws", () => ({ subscribeExecution: vi.fn() }));
afterEach(cleanup);
it("forwards each socket event and retains node progress, terminal output, and unsubscribe", () => {
  let receive: ComposerEventHandler = () => {};
  const unsubscribe = vi.fn();
  vi.mocked(subscribeExecution).mockImplementation((_id, _token, callback) => {
    receive = callback;
    return unsubscribe;
  });
  const onEvent = vi.fn();
  const onTerminal = vi.fn();
  const { unmount } = render(
    <ExecutionProgress
      executionId="run-1"
      initialStatus="running"
      onTerminal={onTerminal}
      onEvent={onEvent}
    />
  );
  const base = { executionId: "run-1", tenantId: null, timestamp: "2026-11-26T10:00:00Z" };
  act(() => receive({ ...base, type: "node_started", nodeId: "node-1", nodeName: "First step" }));
  expect(screen.getByText("First step")).toBeVisible();
  act(() => receive({ ...base, type: "node_completed", nodeId: "node-1", output: "node output" }));
  act(() =>
    receive({ ...base, type: "workflow_completed", status: "completed", output: "final output" })
  );
  expect(onEvent).toHaveBeenCalledTimes(3);
  expect(onTerminal).toHaveBeenCalledWith("completed", "final output");
  expect(subscribeExecution).toHaveBeenCalledTimes(1);
  unmount();
  expect(unsubscribe).toHaveBeenCalledTimes(1);
});

it("recognizes a polled canceled status as terminal without socket delivery", () => {
  vi.mocked(subscribeExecution).mockReturnValue(vi.fn());
  const onTerminal = vi.fn();
  const { rerender } = render(
    <ExecutionProgress executionId="run-1" initialStatus="running" onTerminal={onTerminal} />
  );
  expect(screen.getByText(/Waiting for node events/)).toBeVisible();
  rerender(
    <ExecutionProgress executionId="run-1" initialStatus="canceled" onTerminal={onTerminal} />
  );
  expect(screen.getByText("canceled")).toBeVisible();
  expect(screen.queryByText(/Waiting for node events/)).toBeNull();
  expect(screen.getByText(/Execution ended before any node events/)).toBeVisible();
});

it("shows a running step's progress line and drops it once the step completes", () => {
  let receive: ComposerEventHandler = () => {};
  vi.mocked(subscribeExecution).mockImplementation((_id, _token, callback) => {
    receive = callback;
    return vi.fn();
  });
  render(<ExecutionProgress executionId="run-1" initialStatus="running" onTerminal={vi.fn()} />);
  const base = { executionId: "run-1", tenantId: null, timestamp: "2026-11-26T10:00:00Z" };
  act(() => receive({ ...base, type: "node_started", nodeId: "n1", nodeName: "Extract" }));
  act(() =>
    receive({ ...base, type: "node_progress", nodeId: "n1", message: "Reading pages 1�3 of 9" })
  );
  expect(screen.getByText("Reading pages 1�3 of 9")).toBeVisible();
  act(() => receive({ ...base, type: "node_completed", nodeId: "n1", output: "x" }));
  expect(screen.queryByText("Reading pages 1�3 of 9")).toBeNull();
});
