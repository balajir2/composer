"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { LockIcon } from "lucide-react";
import { ComposerApiError } from "@/lib/api/client";
import { getStep, getSteps, type StepSummary } from "@/lib/api/documents";
import { visualFor } from "@/components/composer/canvas/node-visuals";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { DocsNotFound } from "./docs-not-found";
import { DocsShell } from "./docs-shell";
import { FocusHeading } from "./focus-heading";
import { useScrollToHash } from "./use-scroll-to-hash";

const FLOW_CRUMBS = [
  { label: "Documents", href: "/docs" },
  { label: "Flow definitions", href: "/docs/flows/steps" },
];

function LoadError({ onRetry, title }: { onRetry: () => void; title: string }) {
  return (
    <>
      <FocusHeading>{title}</FocusHeading>
      <Card className="not-prose">
        <CardContent className="flex flex-col items-start gap-2 p-4 text-sm">
          <p>Check your connection and try again.</p>
          <Button size="sm" variant="outline" onClick={onRetry}>
            Retry
          </Button>
        </CardContent>
      </Card>
    </>
  );
}

function Loading() {
  return (
    <div className="not-prose flex flex-col gap-3" aria-busy>
      <Skeleton className="h-9 w-2/3" />
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-4 w-5/6" />
    </div>
  );
}

/** Groups in first-seen order, which is the backend's category order. */
function groupByCategory(steps: StepSummary[]): [string, StepSummary[]][] {
  const groups = new Map<string, StepSummary[]>();
  for (const s of steps) groups.set(s.category, [...(groups.get(s.category) ?? []), s]);
  return [...groups];
}

export function StepIndex() {
  const steps = useQuery({ queryKey: ["docs-steps"], queryFn: getSteps, staleTime: 60_000 });
  const crumbs = [...FLOW_CRUMBS, { label: "Step reference" }];

  return (
    <DocsShell breadcrumbs={crumbs}>
      {steps.isError ? (
        <LoadError title="The step reference could not be loaded" onRetry={() => steps.refetch()} />
      ) : !steps.data ? (
        <Loading />
      ) : (
        <>
          <h1 className="outline-hidden">Step reference</h1>
          <p>Every step type you can place on the Designer canvas, and the settings each takes.</p>
          {groupByCategory(steps.data).map(([category, items]) => (
            <section key={category} aria-labelledby={`cat-${category}`} className="not-prose mb-8">
              <h2 id={`cat-${category}`} className="mb-3 text-lg font-semibold">
                {category}
              </h2>
              <div className="grid gap-3 sm:grid-cols-2">
                {items.map((s) => {
                  const Icon = visualFor(s.type).icon;
                  return (
                    <Link
                      key={s.type}
                      href={`/docs/flows/steps/${s.type}`}
                      className="rounded-lg focus-visible:outline-2"
                    >
                      <Card className="h-full transition-colors hover:bg-muted">
                        <CardHeader>
                          <CardTitle className="flex items-center gap-2">
                            <Icon aria-hidden className="size-4" />
                            {s.label}
                          </CardTitle>
                          <CardDescription>{s.purpose}</CardDescription>
                        </CardHeader>
                      </Card>
                    </Link>
                  );
                })}
              </div>
            </section>
          ))}
        </>
      )}
    </DocsShell>
  );
}

export function StepPage({ type }: { type: string }) {
  const step = useQuery({
    queryKey: ["docs-step", type],
    queryFn: () => getStep(type),
    staleTime: 60_000,
  });
  useScrollToHash(step.data?.type);

  if (step.error instanceof ComposerApiError && step.error.status === 404) {
    return <DocsNotFound />;
  }
  if (step.isError) {
    return (
      <DocsShell breadcrumbs={FLOW_CRUMBS}>
        <LoadError title="This step could not be loaded" onRetry={() => step.refetch()} />
      </DocsShell>
    );
  }
  if (!step.data) {
    return (
      <DocsShell breadcrumbs={FLOW_CRUMBS}>
        <Loading />
      </DocsShell>
    );
  }

  const s = step.data;
  const toc = [
    { level: 2, text: "Purpose", id: "purpose" },
    { level: 2, text: "Settings", id: "settings" },
    ...(s.notes.length > 0 ? [{ level: 2, text: "Behaviour", id: "behaviour" }] : []),
    ...(s.credentials.length > 0 ? [{ level: 2, text: "Credentials", id: "credentials" }] : []),
  ];
  const Icon = visualFor(s.type).icon;

  return (
    <DocsShell
      toc={toc}
      breadcrumbs={[
        ...FLOW_CRUMBS,
        { label: "Step reference", href: "/docs/flows/steps" },
        { label: s.label },
      ]}
    >
      <h1 className="flex items-center gap-2 outline-hidden">
        <Icon aria-hidden className="size-6" />
        {s.label}
      </h1>
      <h2 id="purpose">Purpose</h2>
      <p>{s.purpose}</p>

      <h2 id="settings">Settings</h2>
      {s.fields.length === 0 ? (
        <p>This step has no settings.</p>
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
              {s.fields.map((f) => (
                <TableRow key={f.name}>
                  <TableCell className="font-mono text-xs">{f.name}</TableCell>
                  <TableCell>{f.type}</TableCell>
                  <TableCell>{f.required ? "Yes" : "No"}</TableCell>
                  <TableCell className="font-mono text-xs">
                    {f.secret ? "" : (f.default ?? "")}
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    {f.secret && (
                      <span className="mr-2 inline-flex items-center gap-1 text-muted-foreground">
                        <LockIcon aria-label="Secret" role="img" className="size-3" />
                        Stored encrypted
                      </span>
                    )}
                    {f.description}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {s.notes.length > 0 && (
        <>
          <h2 id="behaviour">Behaviour</h2>
          <ul>
            {s.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </>
      )}

      {s.credentials.length > 0 && (
        <>
          <h2 id="credentials">Credentials</h2>
          <ul>
            {s.credentials.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </>
      )}
    </DocsShell>
  );
}
