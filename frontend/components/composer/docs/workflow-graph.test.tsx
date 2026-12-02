import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const rf = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }));
vi.mock("reactflow", async () => {
  const actual = await vi.importActual<typeof import("reactflow")>("reactflow");
  return {
    ...actual,
    default: (props: Record<string, unknown>) => {
      rf.props = props;
      const nodes = props.nodes as { id: string; data: { label: string } }[];
      return (
        <div data-testid="rf">
          {nodes.map((n) => (
            <div key={n.id} data-testid={`node-${n.id}`}>
              {n.data.label}
            </div>
          ))}
        </div>
      );
    },
  };
});

import { DocNodeCard, WorkflowGraph } from "./workflow-graph";

afterEach(cleanup);

const nodes = [
  {
    id: "a",
    type: "start",
    label: "Start",
    position: { x: 0, y: 0 },
    waits: false,
    branch: false,
    loop: false,
  },
  {
    id: "b",
    type: "if-else",
    label: "Check",
    position: { x: 100, y: 0 },
    waits: false,
    branch: true,
    loop: false,
  },
  {
    id: "c",
    type: "join",
    label: "Merge",
    position: { x: 200, y: 0 },
    waits: true,
    branch: false,
    loop: false,
  },
];
const edges = [
  { source: "a", target: "b", branch: null },
  { source: "b", target: "c", branch: "true" },
];

describe("WorkflowGraph", () => {
  it("is a read-only, fit-to-view diagram labelled for screen readers", () => {
    render(<WorkflowGraph nodes={nodes} edges={edges} />);
    const img = screen.getByRole("img", {
      name: "Workflow diagram with 3 steps; the Steps section below lists every step",
    });
    expect(img).toHaveClass("h-80", "border");
    expect(rf.props).toMatchObject({
      nodesDraggable: false,
      nodesConnectable: false,
      elementsSelectable: false,
      fitView: true,
      proOptions: { hideAttribution: true },
    });
    expect(rf.props?.panOnDrag).not.toBe(false);
    expect(rf.props?.zoomOnScroll).not.toBe(false);
  });

  it("uses the singular for one step", () => {
    render(<WorkflowGraph nodes={nodes.slice(0, 1)} edges={[]} />);
    expect(
      screen.getByRole("img", {
        name: "Workflow diagram with 1 step; the Steps section below lists every step",
      })
    ).toBeInTheDocument();
  });

  it("passes markup-like labels through as plain strings", () => {
    const evil = "<img src=x onerror=alert(1)><script>alert(1)</script>";
    const { container } = render(
      <WorkflowGraph
        nodes={[{ ...nodes[0]!, label: evil }]}
        edges={[{ source: "a", target: "a", branch: evil }]}
      />
    );
    expect(screen.getByTestId("node-a")).toHaveTextContent(evil);
    expect((rf.props?.edges as { label?: string }[])[0]?.label).toBe(evil);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  it("converts nodes and labels edges with their branch", () => {
    render(<WorkflowGraph nodes={nodes} edges={edges} />);
    const rfNodes = rf.props?.nodes as { id: string; position: unknown }[];
    expect(rfNodes.map((n) => n.id)).toEqual(["a", "b", "c"]);
    expect(rfNodes[1]?.position).toEqual({ x: 100, y: 0 });
    const rfEdges = rf.props?.edges as { source: string; label?: string }[];
    expect(rfEdges[0]?.label).toBeUndefined();
    expect(rfEdges[1]?.label).toBe("true");
  });
});

describe("DocNodeCard", () => {
  const card = (over: Partial<(typeof nodes)[number]>) =>
    render(<DocNodeCard data={{ ...nodes[0]!, ...over }} />);

  it("renders a markup-like label as literal text", () => {
    const evil = "<img src=x onerror=alert(1)>";
    const { container } = card({ label: evil });
    expect(screen.getByText(evil)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });
  it("flags a step that waits for all paths", () => {
    card({ waits: true });
    expect(screen.getByLabelText("Waits for all paths")).toBeInTheDocument();
  });
  it("marks branching steps with a fork and looping steps with a loop", () => {
    card({ branch: true, loop: true });
    expect(screen.getByLabelText("Branches")).toBeInTheDocument();
    expect(screen.getByLabelText("Loops")).toBeInTheDocument();
  });
  it("shows no markers on a plain step", () => {
    card({});
    expect(screen.queryByLabelText("Waits for all paths")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Branches")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Loops")).not.toBeInTheDocument();
  });
});
