"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { CheckCircle2, ChevronRight, Info, Send, Sparkles, Wand2 } from "lucide-react";
import {
  listBuilderModels,
  sendBuilderMessage,
  type BuilderEvent,
  type BuilderModels,
} from "@/lib/api/builder";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { workflowChanged } from "@/lib/workflow-conflict";
import { WorkflowChangedDialog } from "@/components/composer/workflow-changed-dialog";
import { PlanCard } from "./plan-card";
import { CredentialRequestCard } from "./credential-request-card";
import { PatchDiffCard } from "./patch-diff-card";

type Msg = { role: "user" | "assistant"; text: string; events: BuilderEvent[] };

const MODEL_STORAGE_KEY = "composer.builder.model";

function readSavedModel(): string | null {
  try {
    return window.localStorage.getItem(MODEL_STORAGE_KEY);
  } catch {
    return null;
  }
}

function saveModel(id: string) {
  try {
    window.localStorage.setItem(MODEL_STORAGE_KEY, id);
  } catch {
    // Remembering the choice is a convenience only.
  }
}

const COLLAPSED_STORAGE_KEY = "composer.builder.collapsed";

// The collapsed choice lives in an external store (localStorage) so the first client render
// agrees with the server (expanded) and no effect is needed to apply the saved value.
const collapsedListeners = new Set<() => void>();
// Used only when localStorage is unavailable, so the toggle still works for this page view.
let collapsedFallback: boolean | null = null;

function readCollapsed(): boolean {
  try {
    const v = window.localStorage.getItem(COLLAPSED_STORAGE_KEY);
    if (v !== null) return v === "1";
  } catch {
    // Fall through to the in-memory value.
  }
  return collapsedFallback ?? false;
}

function saveCollapsed(collapsed: boolean) {
  try {
    window.localStorage.setItem(COLLAPSED_STORAGE_KEY, collapsed ? "1" : "0");
    collapsedFallback = null;
  } catch {
    // Remembering the choice is a convenience only; keep it for this page view.
    collapsedFallback = collapsed;
  }
  collapsedListeners.forEach((l) => l());
}

function subscribeCollapsed(listener: () => void) {
  collapsedListeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    collapsedListeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

const SUGGESTIONS = [
  "Search the web for a topic the user gives me and summarize what it finds",
  "When a file is uploaded, extract key details and email me a summary",
  "Answer customer questions from our knowledge base and open a Jira ticket if unsure",
];

// Inline notices for events that are not cards (plan / credential / patch).
function Notice({ event }: { event: BuilderEvent }) {
  if (event.type === "stage_applied") {
    return (
      <div className="flex items-center gap-1.5 rounded-lg bg-success-muted px-2.5 py-1.5 text-xs text-success">
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden />
        <span>
          Added to canvas · {event.node_count} nodes, {event.edge_count} connections
        </span>
      </div>
    );
  }
  const text =
    event.type === "message"
      ? event.content
      : event.type === "error"
        ? event.detail
        : event.type === "session_expired"
          ? "That session expired, so I started a fresh one. Please resend your last request."
          : null;
  if (text === null) return null;
  return (
    <div className="flex items-start gap-1.5 rounded-lg bg-warning-muted px-2.5 py-1.5 text-xs text-warning">
      <Info className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden />
      <span className="wrap-break-word whitespace-pre-wrap">{text}</span>
    </div>
  );
}

function Bubble({ role, children }: { role: Msg["role"]; children: React.ReactNode }) {
  const user = role === "user";
  return (
    <div className={cn("flex", user ? "justify-end" : "justify-start")}>
      <div
        data-role={role}
        className={cn(
          "max-w-[88%] rounded-2xl px-3 py-2 text-sm leading-relaxed wrap-break-word whitespace-pre-wrap shadow-xs",
          user
            ? "rounded-br-sm bg-linear-to-br from-violet-600 to-fuchsia-600 text-white"
            : "rounded-bl-sm border border-violet-200 bg-violet-50 text-violet-950 dark:border-violet-800 dark:bg-violet-950/40 dark:text-violet-100"
        )}
      >
        {children}
      </div>
    </div>
  );
}

export function BuilderPanel({
  workflowId,
  onWorkflowUpdated,
  executionId,
  beforeSend,
  getExpectedUpdatedAt,
  onReload,
}: {
  workflowId: string;
  onWorkflowUpdated: (workflow: {
    nodes: unknown[];
    edges: unknown[];
    updatedAt?: unknown;
  }) => void;
  executionId?: string;
  /**
   * Persist any unsaved canvas edits. The builder reads the workflow from the
   * database and writes its result back, so an edit still waiting on the
   * autosave debounce would otherwise be overwritten by the builder's turn.
   */
  beforeSend?: () => Promise<void>;
  /**
   * The workflow's `updatedAt` as this page last saw it, sent with every message so the
   * server refuses (409) to build on, and save over, a workflow someone else changed.
   */
  getExpectedUpdatedAt?: () => string | undefined;
  /** Discard local state and load the latest workflow (the dialog's Reload). */
  onReload?: () => Promise<void>;
}) {
  const [sessionId, setSessionId] = useState<string | undefined>();
  const [transcript, setTranscript] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  // "<message index>:<event index>" of plan / patch cards the user already acted on.
  const [resolved, setResolved] = useState<Set<string>>(new Set());
  const endRef = useRef<HTMLDivElement | null>(null);
  // Models the admin allows; `null` until loaded (or if loading failed, in which
  // case the server default is used).
  const [models, setModels] = useState<BuilderModels | null>(null);
  const [model, setModel] = useState<string | undefined>();
  // A message the server refused because the workflow changed under us, kept so
  // Overwrite can resend it.
  const [conflict, setConflict] = useState<{
    text: string;
    executionId?: string;
    cardKey?: string;
    currentUpdatedAt: string | null;
  } | null>(null);
  const [resolving, setResolving] = useState(false);
  const collapsed = useSyncExternalStore(subscribeCollapsed, readCollapsed, () => false);

  useEffect(() => {
    let cancelled = false;
    listBuilderModels()
      .then((m) => {
        if (cancelled) return;
        setModels(m);
        const saved = readSavedModel();
        setModel(saved && m.models.some((o) => o.id === saved) ? saved : m.default);
      })
      .catch(() => {
        // Fall back to the server default; the panel still works.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [transcript, busy]);

  async function send(text: string, executionId?: string, cardKey?: string, overwrite = false) {
    if (!text.trim() || busy) return;
    setBusy(true);
    if (cardKey) setResolved((r) => new Set(r).add(cardKey));
    // Internal sentinel messages (patch approve/reject) are not shown as user text.
    if (!overwrite && !text.startsWith("__")) {
      setTranscript((t) => [...t, { role: "user", text, events: [] }]);
    }
    setInput("");
    if (beforeSend) {
      try {
        await beforeSend();
      } catch {
        // Running the builder now would build on (and save over) the stale
        // graph, silently undoing the user's edits. Stop and say so instead,
        // and re-enable the card that was clicked so the user can retry.
        if (cardKey)
          setResolved((r) => {
            const next = new Set(r);
            next.delete(cardKey);
            return next;
          });
        setTranscript((t) => [
          ...t,
          {
            role: "assistant",
            text: "I couldn't save your latest canvas edits, so I didn't run that request. Save the canvas and try again.",
            events: [],
          },
        ]);
        setBusy(false);
        return;
      }
    }
    try {
      const res = await sendBuilderMessage(workflowId, {
        message: text,
        sessionId,
        executionId,
        model,
        expectedUpdatedAt: overwrite ? undefined : getExpectedUpdatedAt?.(),
      });
      if (res.events.some((e) => e.type === "session_expired")) {
        setSessionId(undefined); // next turn opens a fresh session
      } else {
        setSessionId(res.sessionId);
      }
      setTranscript((t) => [...t, { role: "assistant", text: res.reply, events: res.events }]);
      if (res.workflow) onWorkflowUpdated(res.workflow as never);
    } catch (err) {
      const changed = workflowChanged(err);
      if (changed) {
        // Nothing was written. Let the user choose before anything is overwritten.
        if (cardKey)
          setResolved((r) => {
            const next = new Set(r);
            next.delete(cardKey);
            return next;
          });
        setConflict({ text, executionId, cardKey, currentUpdatedAt: changed.currentUpdatedAt });
        setBusy(false);
        return;
      }
      setTranscript((t) => [
        ...t,
        {
          role: "assistant",
          text: "Something went wrong reaching the builder. Please try again.",
          events: [],
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  async function handleReload() {
    setResolving(true);
    try {
      await onReload?.();
      setConflict(null);
    } catch {
      // Keep the dialog open so the user can retry or choose Overwrite.
      toast.error("Could not reload the workflow. Please try again.");
    } finally {
      setResolving(false);
    }
  }

  function handleOverwrite() {
    if (!conflict) return;
    const { text, executionId, cardKey } = conflict;
    setConflict(null);
    void send(text, executionId, cardKey, true);
  }

  return (
    <div
      className={cn(
        "flex h-full shrink-0 flex-col overflow-hidden border-l border-violet-200 bg-background transition-[width] duration-200 motion-reduce:transition-none dark:border-violet-900",
        collapsed ? "w-12" : "w-96"
      )}
    >
      <WorkflowChangedDialog
        open={conflict !== null}
        currentUpdatedAt={conflict?.currentUpdatedAt ?? null}
        busy={resolving}
        onReload={() => void handleReload()}
        onOverwrite={handleOverwrite}
      />
      {collapsed ? (
        <button
          type="button"
          aria-label="Open AI assistant"
          aria-expanded={false}
          title="Open AI assistant"
          onClick={() => saveCollapsed(false)}
          className="relative flex h-full w-full flex-col items-center gap-3 bg-linear-to-b from-violet-600 to-fuchsia-600 py-3 text-white hover:from-violet-500 hover:to-fuchsia-500 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-white focus-visible:outline-solid"
        >
          <Sparkles
            className={cn("h-5 w-5", busy && "animate-pulse motion-reduce:animate-none")}
            aria-hidden
          />
          {executionId && (
            <span
              role="img"
              aria-label="A run failed. Open the assistant to diagnose it."
              className="absolute top-9 right-2 h-2.5 w-2.5 rounded-full bg-amber-300 ring-2 ring-fuchsia-600"
            />
          )}
          <span className="text-xs font-semibold tracking-wide [text-orientation:mixed] [writing-mode:vertical-rl]">
            Build with AI
          </span>
        </button>
      ) : (
        <div className="flex h-full w-96 min-w-0 flex-col">
          <div className="flex items-center gap-2 border-b bg-linear-to-r from-violet-600 to-fuchsia-600 px-3 py-2.5 text-white">
            <Sparkles
              className={cn("h-4 w-4", busy && "animate-pulse motion-reduce:animate-none")}
              aria-hidden
            />
            <span className="text-sm font-semibold">Build with AI</span>
            {models && models.models.length > 1 ? (
              <select
                aria-label="Model"
                className="ml-auto max-w-36 truncate rounded-md border border-white/30 bg-background px-2 py-1 text-xs text-foreground"
                value={model ?? models.default}
                disabled={busy}
                onChange={(e) => {
                  setModel(e.target.value);
                  saveModel(e.target.value);
                }}
              >
                {models.models.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : (
              models && (
                <span className="ml-auto max-w-36 truncate text-xs text-white">
                  {models.models[0]?.label}
                </span>
              )
            )}
            <button
              type="button"
              aria-label="Collapse AI assistant"
              aria-expanded={true}
              title="Collapse AI assistant"
              onClick={() => saveCollapsed(true)}
              className={cn(
                "flex h-7 w-7 shrink-0 items-center justify-center rounded-md hover:bg-white/20 focus-visible:outline-2 focus-visible:outline-white focus-visible:outline-solid",
                !models && "ml-auto"
              )}
            >
              <ChevronRight className="h-4 w-4" aria-hidden />
            </button>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto p-3" aria-live="polite">
            {transcript.length === 0 && (
              <div className="space-y-3 pt-2">
                <p className="text-sm text-muted-foreground">
                  Describe what you want to automate and I&apos;ll draft the workflow on the canvas.
                  I propose a plan first, so nothing changes until you approve it.
                </p>
                <div className="space-y-2">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      data-testid="builder-suggestion"
                      disabled={busy}
                      onClick={() => send(s)}
                      className="flex w-full items-start gap-2 rounded-xl border border-violet-300 bg-card px-3 py-2 text-left text-sm hover:bg-linear-to-r hover:from-violet-50 hover:to-fuchsia-50 disabled:opacity-50 dark:border-violet-700 dark:hover:from-violet-950/60 dark:hover:to-fuchsia-950/60"
                    >
                      <Wand2
                        className="mt-0.5 h-3.5 w-3.5 shrink-0 text-violet-600 dark:text-violet-300"
                        aria-hidden
                      />
                      <span>{s}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {transcript.map((m, i) => (
              <div key={i} className="space-y-2">
                {m.text && <Bubble role={m.role}>{m.text}</Bubble>}
                {m.events.map((e, j) => {
                  const key = `${i}:${j}`;
                  return (
                    <div key={key}>
                      {e.type === "plan" && (
                        <PlanCard
                          stages={e.stages}
                          approved={resolved.has(key)}
                          disabled={busy}
                          onApprove={() => send("approve the plan", undefined, key)}
                        />
                      )}
                      {e.type === "credential_request" && (
                        <CredentialRequestCard kind={e.kind} detail={e.detail} />
                      )}
                      {e.type === "patch_proposal" && (
                        <PatchDiffCard
                          explanation={e.explanation}
                          decided={resolved.has(key)}
                          disabled={busy}
                          onApprove={() => send("__APPROVE_PATCH__", undefined, key)}
                          onReject={() => send("__REJECT_PATCH__", undefined, key)}
                        />
                      )}
                      <Notice event={e} />
                    </div>
                  );
                })}
              </div>
            ))}
            {busy && (
              <div className="flex justify-start" role="status" aria-label="Builder is working">
                <div className="flex items-center gap-1 rounded-2xl rounded-bl-sm border border-violet-200 bg-violet-50 px-3 py-3 dark:border-violet-800 dark:bg-violet-950/40">
                  {[0, 1, 2].map((d) => (
                    <span
                      key={d}
                      className="h-1.5 w-1.5 animate-bounce rounded-full bg-violet-500 motion-reduce:animate-none dark:bg-violet-300"
                      style={{ animationDelay: `${d * 150}ms` }}
                    />
                  ))}
                </div>
              </div>
            )}
            <div ref={endRef} />
          </div>
          <div className="border-t p-3">
            {executionId && (
              <button
                type="button"
                disabled={busy}
                onClick={() => send("Diagnose this failed run and suggest a fix.", executionId)}
                className="mb-2 w-full rounded-md border border-destructive/40 bg-destructive/10 px-2 py-1 text-xs text-destructive hover:bg-destructive/20 disabled:opacity-50"
              >
                Ask about the failed run
              </button>
            )}
            <div className="flex items-end gap-2">
              <textarea
                rows={2}
                className="min-w-0 flex-1 resize-none rounded-xl border bg-background px-3 py-2 text-sm focus:ring-2 focus:ring-violet-500/50 focus:outline-hidden disabled:opacity-60"
                value={input}
                disabled={busy}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    send(input);
                  }
                }}
                placeholder="Describe your workflow…"
              />
              <button
                type="button"
                aria-label="Send"
                disabled={busy || !input.trim()}
                onClick={() => send(input)}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-linear-to-br from-violet-600 to-fuchsia-600 text-white hover:from-violet-500 hover:to-fuchsia-500 disabled:opacity-40"
              >
                <Send className="h-4 w-4" aria-hidden />
              </button>
            </div>
            <p className="mt-1.5 text-[11px] text-muted-foreground">
              Enter to send · Shift+Enter for a new line
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
