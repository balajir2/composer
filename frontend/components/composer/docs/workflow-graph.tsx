"use client";

import "reactflow/dist/style.css";

import { useMemo } from "react";
import { GitForkIcon, RepeatIcon, TimerResetIcon } from "lucide-react";
import ReactFlow, {
  Background,
  Handle,
  Position,
  type Edge as RFEdge,
  type Node as RFNode,
  type NodeProps,
} from "reactflow";
import type { WorkflowDoc } from "@/lib/api/documents";
import { visualFor } from "@/components/composer/canvas/node-visuals";

type DocNodeData = WorkflowDoc["nodes"][number];

/** The visible card for one step: icon tile, label and the waits / branch / loop markers. */
export function DocNodeCard({ data }: { data: DocNodeData }) {
  const visual = visualFor(data.type);
  const Icon = visual.icon;
  return (
    <div className="flex min-w-36 items-center gap-2 rounded-lg border bg-card px-3 py-2 text-xs shadow-xs">
      <span
        className={`flex size-6 shrink-0 items-center justify-center rounded ${visual.iconWrapClass}`}
      >
        <Icon aria-hidden className="size-3.5" />
      </span>
      <span className="font-medium text-card-foreground">{data.label}</span>
      <span className="ml-auto flex gap-1 text-muted-foreground">
        {data.waits && (
          <TimerResetIcon aria-label="Waits for all paths" role="img" className="size-3.5" />
        )}
        {data.branch && <GitForkIcon aria-label="Branches" role="img" className="size-3.5" />}
        {data.loop && <RepeatIcon aria-label="Loops" role="img" className="size-3.5" />}
      </span>
    </div>
  );
}

function DocNode({ data }: NodeProps<DocNodeData>) {
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <DocNodeCard data={data} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
}

const NODE_TYPES = { doc: DocNode };

/** A read-only picture of a workflow. The Steps list beside it is the accessible equivalent. */
export function WorkflowGraph({
  nodes,
  edges,
}: {
  nodes: WorkflowDoc["nodes"];
  edges: WorkflowDoc["edges"];
}) {
  const rfNodes = useMemo<RFNode<DocNodeData>[]>(
    () =>
      nodes.map((n) => ({
        id: n.id,
        type: "doc",
        position: { x: n.position.x ?? 0, y: n.position.y ?? 0 },
        data: n,
      })),
    [nodes]
  );
  const rfEdges = useMemo<RFEdge[]>(
    () =>
      edges.map((e, i) => ({
        id: `${e.source}-${e.target}-${i}`,
        source: e.source,
        target: e.target,
        ...(e.branch ? { label: e.branch } : {}),
      })),
    [edges]
  );

  return (
    <div
      role="img"
      aria-label={`Workflow diagram with ${nodes.length} ${nodes.length === 1 ? "step" : "steps"}; the Steps section below lists every step`}
      className="not-prose h-80 w-full overflow-hidden rounded-lg border bg-muted/30"
    >
      <ReactFlow
        nodes={rfNodes}
        edges={rfEdges}
        nodeTypes={NODE_TYPES}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        fitView
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={16} color="var(--canvas-dot)" />
      </ReactFlow>
    </div>
  );
}
