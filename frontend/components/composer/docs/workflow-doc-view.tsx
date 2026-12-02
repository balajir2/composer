"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { TriangleAlertIcon } from "lucide-react";
import { ComposerApiError } from "@/lib/api/client";
import { getWorkflowDoc, type WorkflowDoc } from "@/lib/api/documents";
import { formatDateDisplay, parseISODate } from "@/lib/date-format";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { NODE_VISUALS } from "@/components/composer/canvas/node-visuals";
import { blocksRun, type WorkflowWarning } from "@/lib/workflow-warnings";
import { cn } from "@/lib/utils";
import { DocsNotFound } from "./docs-not-found";
import { DocsShell } from "./docs-shell";
import { FocusHeading } from "./focus-heading";
import { useScrollToHash } from "./use-scroll-to-hash";
import { WorkflowGraph } from "./workflow-graph";
import { WorkflowStatusBadge } from "./workflow-status-badge";

const CRUMBS = [
  { label: "Documents", href: "/docs" },
  { label: "Flow definitions", href: "/docs/flows/steps" },
  { label: "Workflows", href: "/docs/flows/workflows" },
];

const TONE = {
  blocking:
    "border-destructive/40 bg-destructive/10 text-destructive dark:border-destructive/50 dark:bg-destructive/20",
  advice:
    "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100",
} as const;

function WarningGroup({
  title,
  items,
  tone,
}: {
  title: string;
  items: WorkflowDoc["warnings"];
  tone: keyof typeof TONE;
}) {
  return (
    <>
      <h3>{title}</h3>
      <ul className="not-prose flex list-none flex-col gap-2 p-0">
        {items.map((x, k) => (
          <li
            key={`${x.code}-${x.nodeId}-${k}`}
            className={cn("flex items-start gap-2 rounded-lg border p-3 text-sm", TONE[tone])}
          >
            <TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>{x.message}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

export function WorkflowDocView({ id }: { id: string }) {
  const { data: session } = useSession();
  const doc = useQuery({
    queryKey: ["docs-workflow", id],
    queryFn: () => getWorkflowDoc(id),
    staleTime: 60_000,
  });
  useScrollToHash(doc.data?.id);

  if (doc.error instanceof ComposerApiError && doc.error.status === 404) {
    return <DocsNotFound message="This workflow doesn't exist or you don't have access to it." />;
  }
  if (doc.isError) {
    return (
      <DocsShell breadcrumbs={CRUMBS}>
        <FocusHeading>This workflow could not be loaded</FocusHeading>
        <Card className="not-prose">
          <CardContent className="flex flex-col items-start gap-2 p-4 text-sm">
            <p>Check your connection and try again.</p>
            <Button size="sm" variant="outline" onClick={() => doc.refetch()}>
              Retry
            </Button>
          </CardContent>
        </Card>
      </DocsShell>
    );
  }
  if (!doc.data) {
    return (
      <DocsShell breadcrumbs={CRUMBS}>
        <div className="not-prose flex flex-col gap-3" aria-busy>
          <Skeleton className="h-9 w-2/3" />
          <Skeleton className="h-80 w-full" />
        </div>
      </DocsShell>
    );
  }

  const w = doc.data;
  const s = session as unknown as { role?: "admin" | "member"; user?: { id?: string } } | null;
  const userId = s?.user?.id;
  // The session carries the Composer user id (NextAuth `sub`), the same id as `ownerId`.
  const canEdit = s?.role === "admin" || (!!userId && !!w.ownerId && userId === w.ownerId);
  const updated = w.updatedAt ? parseISODate(w.updatedAt.slice(0, 10)) : undefined;
  const blocking = w.warnings.filter((x) => blocksRun(x as WorkflowWarning));
  const advisory = w.warnings.filter((x) => !blocksRun(x as WorkflowWarning));
  const blocked = blocking.length > 0;
  const labelOf = new Map(w.steps.map((st) => [st.id, st.label]));
  const toc = [
    { level: 2, text: "Overview", id: "overview" },
    { level: 2, text: "Diagram", id: "diagram" },
    { level: 2, text: "Inputs", id: "inputs" },
    { level: 2, text: "Steps", id: "steps" },
    ...(w.warnings.length > 0 ? [{ level: 2, text: "Warnings", id: "warnings" }] : []),
    { level: 2, text: "Outputs", id: "outputs" },
  ];

  return (
    <DocsShell toc={toc} breadcrumbs={[...CRUMBS, { label: w.name }]}>
      <h1 className="outline-hidden">{w.name}</h1>
      <div className="not-prose mb-6 flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
        <WorkflowStatusBadge status={w.status} />
        {updated && <span>Updated {formatDateDisplay(updated)}</span>}
        <span className="ml-auto flex gap-2">
          {canEdit && (
            <Link
              href={`/designer/${w.id}`}
              className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
            >
              Open in Designer
            </Link>
          )}
          {blocked ? (
            <Button size="sm" aria-disabled="true" tabIndex={-1} className="opacity-50">
              Run
            </Button>
          ) : (
            <Link href={`/runs/${w.id}`} className={cn(buttonVariants({ size: "sm" }))}>
              Run
            </Link>
          )}
        </span>
        {blocked && <span className="w-full text-right">Fix the issues below before running</span>}
      </div>

      <h2 id="overview">Overview</h2>
      <p>{w.description || "This workflow has no description."}</p>

      <h2 id="diagram">Diagram</h2>
      <WorkflowGraph nodes={w.nodes} edges={w.edges} />

      <h2 id="inputs">Inputs</h2>
      {w.inputs.length === 0 ? (
        <p>This workflow takes no inputs.</p>
      ) : (
        <div className="not-prose">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Required</TableHead>
                <TableHead>Default</TableHead>
                <TableHead>Description</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {w.inputs.map((i) => (
                <TableRow key={i.name}>
                  <TableCell className="font-mono text-xs">{i.name}</TableCell>
                  <TableCell>{i.type}</TableCell>
                  <TableCell>{i.required ? "Yes" : "No"}</TableCell>
                  <TableCell className="font-mono text-xs">{i.defaultValue ?? ""}</TableCell>
                  <TableCell className="whitespace-normal">{i.description}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      <h2 id="steps">Steps</h2>
      <ol className="not-prose flex list-none flex-col gap-3 p-0">
        {w.steps.map((st, n) => (
          <li key={st.id} data-testid="step">
            <Card>
              <CardContent className="flex flex-col gap-2 p-4 text-sm">
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground">{n + 1}.</span>
                  <h3 className="font-semibold">{st.label}</h3>
                  <Link
                    href={`/docs/flows/steps/${st.type}`}
                    aria-label={`Step reference: ${NODE_VISUALS[st.type]?.label ?? st.type}`}
                  >
                    <Badge variant="secondary">{st.type}</Badge>
                  </Link>
                </div>
                {st.settings.length > 0 && (
                  <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
                    {st.settings.map(([name, value]) => (
                      <div key={name} className="contents">
                        <dt className="font-mono text-xs text-muted-foreground">{name}</dt>
                        <dd className="font-mono text-xs wrap-break-word">{value}</dd>
                      </div>
                    ))}
                  </dl>
                )}
                {st.next.length > 0 && (
                  <ul className="flex flex-col gap-0.5 text-muted-foreground">
                    {st.next.map((e, k) => (
                      <li key={`${e.target}-${k}`}>
                        {e.branch ? `${e.branch} → ` : "→ "}
                        {labelOf.get(e.target) ?? e.target}
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </li>
        ))}
      </ol>

      {w.warnings.length > 0 && (
        <>
          <h2 id="warnings">Warnings</h2>
          {blocking.length > 0 && (
            <WarningGroup title="Can't run yet" items={blocking} tone="blocking" />
          )}
          {advisory.length > 0 && <WarningGroup title="Advice" items={advisory} tone="advice" />}
        </>
      )}

      <h2 id="outputs">Outputs</h2>
      {w.outputs.length === 0 ? (
        <p>This workflow declares no outputs.</p>
      ) : (
        <ul>
          {w.outputs.map((o) => (
            <li key={o}>
              <code>{o}</code>
            </li>
          ))}
        </ul>
      )}
    </DocsShell>
  );
}
