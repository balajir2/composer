"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Download, FileText, Settings } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { getWorkflow, updateWorkflow } from "@/lib/api/workflows";
import {
  downloadString,
  exportWorkflowAsJson,
  exportWorkflowAsMarkdown,
} from "@/lib/workflow-import-export";
import { WorkflowCanvas } from "@/components/composer/canvas/workflow-canvas";
import { toast } from "sonner";
import { WorkflowChangedDialog } from "@/components/composer/workflow-changed-dialog";
import { workflowChanged } from "@/lib/workflow-conflict";
import { BuilderPanel } from "@/components/composer/builder-chat/builder-panel";
import { SaveControls } from "@/components/composer/canvas/save-controls";
import { PublishedEndpoint } from "@/components/composer/published-endpoint";
import {
  DesignerExecutionPanel,
  type DesignerExecutionState,
} from "@/components/composer/canvas/designer-execution-panel";
import { toReactFlow, fromReactFlow } from "@/lib/workflow-to-rf";
import type { ComposerNode, ComposerEdge } from "@/lib/workflow-to-rf";
import type { Node as RFNode, Edge as RFEdge } from "reactflow";
import { useAutosave } from "@/lib/use-autosave";
import { warningsByNode, type WorkflowWarning } from "@/lib/workflow-warnings";

// ---------------------------------------------------------------------------
// Mount-vs-edit content comparison
// ---------------------------------------------------------------------------
//
// WorkflowCanvas's onNodesChange/onEdgesChange-firing effects (its
// mount-driven useEffects with no cleanup, workflow-canvas.tsx ~380-386)
// can fire MORE THAN ONCE with the exact same just-loaded data before any
// real user edit ever happens:
//
//  - React 18 Strict Mode (the Next.js dev-mode default) double-invokes
//    BOTH the mount effect (setup -> cleanup(no-op) -> setup) AND the
//    surrounding function component's render body itself. The latter
//    means `toReactFlow(...)` below can run twice per commit, producing
//    two array instances that are deep-equal but NOT the same reference.
//  - ReactFlow itself measures each node's DOM size after first paint and
//    dispatches its own *internal* node-change (setting width/height/
//    positionAbsolute) before our effect even fires — so even a single,
//    non-Strict-Mode mount can hand back an array that is reference-
//    unequal to `initialNodes` despite carrying no meaningful edit.
//
// A previous fix (commit 85b75a4) tracked "have I been invoked before" via
// booleans, which breaks under Strict Mode's double mount-effect (the
// second invocation looks just like a "real" second call). Comparing
// content instead of invocation count sidesteps both problems above: we
// only care whether the semantically-meaningful fields (id/type/position/
// data for nodes; id/source/target/sourceHandle/label for edges) still
// match what was originally loaded, not whether the array happens to be
// the same object.
function nodesMatchInitial(current: RFNode[], initial: RFNode[] | null): boolean {
  if (initial === null) return true;
  if (current === initial) return true;
  if (current.length !== initial.length) return false;
  const initialById = new Map(initial.map((n) => [n.id, n]));
  return current.every((n) => {
    const orig = initialById.get(n.id);
    if (!orig) return false;
    return (
      n.type === orig.type &&
      n.position.x === orig.position.x &&
      n.position.y === orig.position.y &&
      JSON.stringify(n.data ?? {}) === JSON.stringify(orig.data ?? {})
    );
  });
}

function edgesMatchInitial(current: RFEdge[], initial: RFEdge[] | null): boolean {
  if (initial === null) return true;
  if (current === initial) return true;
  if (current.length !== initial.length) return false;
  const initialById = new Map(initial.map((e) => [e.id, e]));
  return current.every((e) => {
    const orig = initialById.get(e.id);
    if (!orig) return false;
    return (
      e.source === orig.source &&
      e.target === orig.target &&
      (e.sourceHandle ?? null) === (orig.sourceHandle ?? null) &&
      (e.label ?? null) === (orig.label ?? null)
    );
  });
}

export default function DesignerCanvasPage() {
  const params = useParams<{ workflowId: string }>();
  // `key` forces a full remount (resetting every ref/state below) whenever
  // workflowId changes. Next.js's App Router does NOT guarantee an unmount
  // when navigating client-side between two instances of the same dynamic
  // route (e.g. /designer/A -> /designer/B) — the page component can be
  // reconciled as a props update instead of a fresh mount. Without this key,
  // stale refs (nodesRef, initialNodesRef, etc.) from workflow A would leak
  // into workflow B: the "seed refs" logic below only seeds when the ref is
  // still empty/null, so it'd silently keep showing A's canvas data, and
  // the mount-vs-edit dirty tracking below would never re-arm for B's
  // initial load.
  return <DesignerCanvasPageInner key={params.workflowId} workflowId={params.workflowId} />;
}

function DesignerCanvasPageInner({ workflowId }: { workflowId: string }) {
  const queryClient = useQueryClient();

  // Track current canvas state via refs so Save can read the latest without
  // requiring a re-render on every node/edge change event.
  const nodesRef = useRef<RFNode[]>([]);
  const edgesRef = useRef<RFEdge[]>([]);

  // The as-loaded nodes/edges, captured once per mount (see the seed
  // logic below, right after `toReactFlow` runs). onNodesChange/
  // onEdgesChange compare their incoming array's CONTENT against these
  // rather than counting invocations — see the comment above
  // nodesMatchInitial/edgesMatchInitial for why content comparison is
  // required (Strict Mode's double-invoke of both the mount effect and
  // the render body, plus ReactFlow's own post-mount dimension sync,
  // both defeat a simple "first call vs. later calls" counter).
  const initialNodesRef = useRef<RFNode[] | null>(null);
  const initialEdgesRef = useRef<RFEdge[] | null>(null);

  const [isSaving, setIsSaving] = useState(false);

  // The `updatedAt` this page last saw: from the first load, then from each save and
  // builder response it made itself. Sent with every save so the server refuses to
  // overwrite a change someone else made since. Deliberately NOT refreshed from
  // background refetches of the workflow query: the canvas does not show those, so
  // adopting their timestamp would let a save silently overwrite what they carry.
  const seenUpdatedAtRef = useRef<string | undefined>(undefined);
  // Set by the dialog's Overwrite so the next save goes out without the precondition.
  const overwriteNextSaveRef = useRef(false);
  // Set when a save was refused because the workflow changed under us.
  const [saveConflict, setSaveConflict] = useState<{ currentUpdatedAt: string | null } | null>(
    null
  );
  const [resolvingConflict, setResolvingConflict] = useState(false);
  // The draft-run currently in flight (if any).  Set when Run Draft
  // successfully starts an execution; cleared when the user closes the
  // execution panel.  The run stays in-canvas — we do NOT navigate away.
  const [draftExecutionId, setDraftExecutionId] = useState<string | null>(null);
  // Live node-run state, pushed up from DesignerExecutionPanel so the canvas
  // can decorate nodes (running / completed / failed).
  const [runState, setRunState] = useState<DesignerExecutionState | null>(null);

  // Bumped whenever the AI builder replaces the graph. WorkflowCanvas seeds
  // its internal state from `initialNodes`/`initialEdges` on MOUNT ONLY
  // (`useNodesState` -> `useState`), so a prop change alone would NOT repaint
  // the canvas — a new `key` forces a fresh mount that picks up the new graph.
  const [canvasKey, setCanvasKey] = useState(0);

  // The graph the canvas should seed from after a builder turn. We cannot
  // simply let the remount read the `workflow` query's nodes: the
  // invalidateQueries below refetches asynchronously, so at remount time the
  // cached workflow is still the pre-builder one and the canvas would paint
  // stale data. Holding the applied arrays here guarantees the remounted
  // canvas shows exactly what the builder returned.
  const [canvasSeed, setCanvasSeed] = useState<{ nodes: RFNode[]; edges: RFEdge[] } | null>(null);

  const {
    data: workflow,
    isLoading,
    isError,
  } = useQuery({
    queryKey: ["workflow", workflowId],
    queryFn: () => getWorkflow(workflowId),
  });

  // What the server said about the last saved canvas (a required branch left
  // unconnected, ...). Saving still succeeds; running or publishing is refused.
  const [savedWarnings, setSavedWarnings] = useState<WorkflowWarning[] | null>(null);
  const warnings = useMemo(
    () => savedWarnings ?? workflow?.warnings ?? [],
    [savedWarnings, workflow?.warnings]
  );
  const nodeWarnings = useMemo(() => warningsByNode(warnings), [warnings]);

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (!workflow) throw new Error("Workflow not loaded.");
      const { nodes, edges } = fromReactFlow(nodesRef.current, edgesRef.current);
      const overwrite = overwriteNextSaveRef.current;
      overwriteNextSaveRef.current = false;
      // What this save carries becomes the baseline that canvas reports are compared
      // against. The canvas re-reports its (unchanged) nodes on every page render, and
      // against the as-loaded baseline that looked like a fresh edit each time: every
      // save re-armed the debounce, so one edit was re-saved every few seconds forever.
      // Those endless saves bumped `updatedAt` under a running builder turn, which then
      // refused to save over "someone else's change" that was only our own autosave.
      const previousNodes = initialNodesRef.current;
      const previousEdges = initialEdgesRef.current;
      const sentNodes = nodesRef.current;
      const sentEdges = edgesRef.current;
      initialNodesRef.current = sentNodes;
      initialEdgesRef.current = sentEdges;
      try {
        return await updateWorkflow(workflowId, {
          expectedUpdatedAt: overwrite ? undefined : seenUpdatedAtRef.current,
          name: workflow.name,
          description: workflow.description ?? null,
          category: workflow.category ?? null,
          tags: workflow.tags ?? [],
          difficulty: workflow.difficulty ?? null,
          estimatedTime: workflow.estimatedTime ?? null,
          nodes: nodes as Parameters<typeof updateWorkflow>[1]["nodes"],
          edges: edges as Parameters<typeof updateWorkflow>[1]["edges"],
          version: workflow.version ?? null,
          isTemplate: workflow.isTemplate,
          isPublic: workflow.isPublic,
          isProduction: workflow.isProduction ?? null,
          externalSlug: workflow.externalSlug ?? null,
        });
      } catch (err) {
        // Not stored: keep treating the canvas as differing from what is saved.
        if (initialNodesRef.current === sentNodes) initialNodesRef.current = previousNodes;
        if (initialEdgesRef.current === sentEdges) initialEdgesRef.current = previousEdges;
        throw err;
      }
    },
    onSuccess: (saved) => {
      setSavedWarnings(saved.warnings ?? []);
      if (typeof saved.updatedAt === "string") seenUpdatedAtRef.current = saved.updatedAt;
      void queryClient.invalidateQueries({ queryKey: ["workflow", workflowId] });
    },
    onError: (err) => {
      const changed = workflowChanged(err);
      if (changed) setSaveConflict(changed);
    },
  });

  const autosave = useAutosave(async () => {
    await saveMutation.mutateAsync();
  }, 3000);

  async function handleSave() {
    setIsSaving(true);
    try {
      await autosave.saveNow();
    } finally {
      setIsSaving(false);
    }
  }

  // The builder reads the stored workflow, not the live canvas, and saves its
  // result over it. Edits still inside the autosave debounce (or whose save
  // failed) must land first, or the builder undoes them — e.g. deleted edges
  // reappearing. A save already in flight is waited for, not re-sent: saves are
  // serialized so each one carries the stamp the previous response returned.
  async function flushCanvasEdits() {
    await autosave.flush();
  }

  // Apply a builder turn's output to the canvas. The backend persists the
  // workflow before responding, so we mirror it into the canvas refs, take it
  // as the new "as-loaded" baseline (so autosave does not immediately flag the
  // freshly generated graph as an unsaved edit), and remount the canvas so it
  // renders the new nodes/edges.
  function applyBuilderWorkflow(next: { nodes: unknown[]; edges: unknown[]; updatedAt?: unknown }) {
    if (typeof next.updatedAt === "string") seenUpdatedAtRef.current = next.updatedAt;
    showGraph(next);
    void queryClient.invalidateQueries({ queryKey: ["workflow", workflowId] });
  }

  // Replace the canvas with `next` and take it as the as-loaded baseline.
  function showGraph(next: { nodes: unknown[]; edges: unknown[] }) {
    const { rfNodes, rfEdges } = toReactFlow(
      next.nodes as unknown as ComposerNode[],
      next.edges as unknown as ComposerEdge[]
    );
    nodesRef.current = rfNodes;
    edgesRef.current = rfEdges;
    initialNodesRef.current = rfNodes;
    initialEdgesRef.current = rfEdges;
    setCanvasSeed({ nodes: rfNodes, edges: rfEdges });
    setCanvasKey((k) => k + 1);
  }

  // The conflict dialog's Reload: drop local edits and show what is stored now.
  async function reloadFromServer() {
    const fresh = await queryClient.fetchQuery({
      queryKey: ["workflow", workflowId],
      queryFn: () => getWorkflow(workflowId),
      staleTime: 0,
    });
    seenUpdatedAtRef.current = typeof fresh.updatedAt === "string" ? fresh.updatedAt : undefined;
    autosave.reset();
    showGraph(fresh);
  }

  async function handleConflictReload() {
    setResolvingConflict(true);
    try {
      await reloadFromServer();
      setSaveConflict(null);
    } catch {
      toast.error("Could not reload the workflow. Please try again.");
    } finally {
      setResolvingConflict(false);
    }
  }

  async function handleConflictOverwrite() {
    setSaveConflict(null);
    try {
      // Let any save already in flight start (and read the flag) first, so the flag
      // applies to this save and not to one that was merely queued around the click.
      await autosave.settled();
      overwriteNextSaveRef.current = true;
      await autosave.saveNow();
      toast.success("Workflow saved.");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to save workflow.");
    }
  }

  // Read through a ref so the listener, registered once, always asks the current hook.
  const hasPendingWorkRef = useRef(autosave.hasPendingWork);
  hasPendingWorkRef.current = autosave.hasPendingWork;
  useEffect(() => {
    function handleBeforeUnload(e: BeforeUnloadEvent) {
      if (hasPendingWorkRef.current()) {
        e.preventDefault();
        e.returnValue = "";
      }
    }
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, []);

  if (isLoading) {
    return (
      <div className="flex h-[calc(100vh-8rem)] items-center justify-center text-sm text-muted-foreground">
        Loading workflow…
      </div>
    );
  }

  if (isError || !workflow) {
    return (
      <div className="flex h-[calc(100vh-8rem)] items-center justify-center text-sm text-destructive">
        Failed to load workflow.{" "}
        <Link href="/designer" className="ml-2 underline">
          Go back
        </Link>
      </div>
    );
  }

  const { rfNodes, rfEdges } = toReactFlow(
    (workflow.nodes as unknown as ComposerNode[]) ?? [],
    (workflow.edges as unknown as ComposerEdge[]) ?? []
  );

  // Seed refs with the loaded data so an immediate Save works correctly.
  if (nodesRef.current.length === 0 && rfNodes.length > 0) {
    nodesRef.current = rfNodes;
  }
  if (edgesRef.current.length === 0 && rfEdges.length > 0) {
    edgesRef.current = rfEdges;
  }

  if (seenUpdatedAtRef.current === undefined && typeof workflow.updatedAt === "string") {
    seenUpdatedAtRef.current = workflow.updatedAt;
  }

  // Capture the as-loaded baseline exactly once per mount (unlike the
  // seed above, this deliberately does NOT gate on length>0 — an empty
  // brand-new workflow's `[]` is a valid, meaningful baseline to compare
  // future callbacks against).
  if (initialNodesRef.current === null) {
    initialNodesRef.current = rfNodes;
  }
  if (initialEdgesRef.current === null) {
    initialEdgesRef.current = rfEdges;
  }

  // Only hand the builder an execution id when the current draft run has
  // actually failed — otherwise a normal build turn would be misrouted into
  // the diagnose→patch (Sequence B) flow.
  const failedExecutionId =
    draftExecutionId && runState?.status === "failed" ? draftExecutionId : undefined;

  return (
    <div className="flex h-[calc(100vh-6.25rem)] flex-col">
      <WorkflowChangedDialog
        open={saveConflict !== null}
        currentUpdatedAt={saveConflict?.currentUpdatedAt ?? null}
        busy={resolvingConflict}
        onReload={() => void handleConflictReload()}
        onOverwrite={() => void handleConflictOverwrite()}
      />
      {/* Slim canvas top bar */}
      <div className="flex items-center justify-between border-b bg-background px-4 py-2">
        <div className="flex items-center gap-3">
          <Link
            href="/designer"
            className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="h-4 w-4" />
            Workflows
          </Link>
          <span className="text-muted-foreground">/</span>
          <span className="text-sm font-medium">{workflow.name}</span>
          <PublishedEndpoint
            isProduction={Boolean(workflow.isProduction)}
            externalSlug={workflow.externalSlug}
            variant="inline"
          />
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              const slug =
                workflow.name
                  .toLowerCase()
                  .replace(/[^a-z0-9]+/g, "-")
                  .replace(/^-+|-+$/g, "") || "workflow";
              const ts = new Date().toISOString().slice(0, 10);
              downloadString(
                `${slug}-${ts}.json`,
                "application/json",
                exportWorkflowAsJson(workflow)
              );
            }}
            title="Download this workflow as JSON"
          >
            <Download className="mr-1.5 h-3.5 w-3.5" />
            JSON
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              const slug =
                workflow.name
                  .toLowerCase()
                  .replace(/[^a-z0-9]+/g, "-")
                  .replace(/^-+|-+$/g, "") || "workflow";
              const ts = new Date().toISOString().slice(0, 10);
              downloadString(
                `${slug}-${ts}.md`,
                "text/markdown;charset=utf-8",
                exportWorkflowAsMarkdown(workflow)
              );
            }}
            title="Download this workflow as Markdown (with embedded JSON for re-import)"
          >
            <FileText className="mr-1.5 h-3.5 w-3.5" />
            Markdown
          </Button>
          <Link
            href={`/designer/${workflowId}/settings`}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            <Settings className="mr-1.5 h-3.5 w-3.5" />
            Settings
          </Link>
          <SaveControls
            workflowId={workflowId}
            isSaving={isSaving}
            saveStatus={autosave.status}
            warnings={warnings}
            onSave={handleSave}
            getCurrentNodes={() =>
              nodesRef.current.map((n) => ({
                type: String(n.type ?? ""),
                data: (n.data as Record<string, unknown>) ?? {},
              }))
            }
            onExecutionStarted={(executionId) => {
              setDraftExecutionId(executionId);
              setRunState(null);
            }}
          />
        </div>
      </div>

      {/* Canvas + builder panel + execution panel */}
      <div className="flex flex-1 overflow-hidden">
        <div className="flex-1 overflow-hidden">
          <WorkflowCanvas
            key={canvasKey}
            workflowId={workflowId}
            initialNodes={canvasSeed?.nodes ?? rfNodes}
            initialEdges={canvasSeed?.edges ?? rfEdges}
            onNodesChange={(nodes) => {
              nodesRef.current = nodes;
              if (!nodesMatchInitial(nodes, initialNodesRef.current)) {
                autosave.markDirty();
              }
            }}
            onEdgesChange={(edges) => {
              edgesRef.current = edges;
              if (!edgesMatchInitial(edges, initialEdgesRef.current)) {
                autosave.markDirty();
              }
            }}
            runState={runState ?? undefined}
            nodeWarnings={nodeWarnings}
          />
        </div>
        <BuilderPanel
          workflowId={workflowId}
          onWorkflowUpdated={applyBuilderWorkflow}
          beforeSend={flushCanvasEdits}
          getExpectedUpdatedAt={() => seenUpdatedAtRef.current}
          onReload={reloadFromServer}
          executionId={failedExecutionId}
        />
        {draftExecutionId && (
          <DesignerExecutionPanel
            executionId={draftExecutionId}
            onClose={() => {
              setDraftExecutionId(null);
              setRunState(null);
            }}
            onRunStateChange={setRunState}
          />
        )}
      </div>
    </div>
  );
}
