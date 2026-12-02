"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { listWorkflowDocs } from "@/lib/api/documents";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { DocsShell } from "./docs-shell";
import { FocusHeading } from "./focus-heading";
import { WorkflowStatusBadge } from "./workflow-status-badge";

const PAGE_SIZE = 50;
const CRUMBS = [
  { label: "Documents", href: "/docs" },
  { label: "Flow definitions", href: "/docs/flows/steps" },
  { label: "Workflows" },
];

export function WorkflowList() {
  const { data: session } = useSession();
  const role = (session as unknown as { role?: "admin" | "member" } | null)?.role ?? "member";
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const list = useQuery({
    queryKey: ["docs-workflows", offset],
    queryFn: () => listWorkflowDocs({ limit: PAGE_SIZE, offset }),
    staleTime: 60_000,
    placeholderData: (previous) => previous,
  });

  // The filter only covers the loaded page, so a new page starts unfiltered.
  const changePage = (next: number) => {
    setFilter("");
    setOffset(next);
  };

  const data = list.data;
  const needle = filter.trim().toLowerCase();
  const shown = (data?.items ?? []).filter((w) => w.name.toLowerCase().includes(needle));

  let body: React.ReactNode;
  if (list.isError && !data) {
    body = (
      <Card className="not-prose">
        <CardContent className="flex flex-col items-start gap-2 p-4 text-sm">
          <p>Check your connection and try again.</p>
          <Button size="sm" variant="outline" onClick={() => list.refetch()}>
            Retry
          </Button>
        </CardContent>
      </Card>
    );
  } else if (!data) {
    body = (
      <div className="not-prose flex flex-col gap-2" aria-busy>
        <Skeleton className="h-14 w-full" />
        <Skeleton className="h-14 w-full" />
        <Skeleton className="h-14 w-full" />
      </div>
    );
  } else if (data.total === 0) {
    body = (
      <Card className="not-prose">
        <CardContent className="flex flex-col items-start gap-3 p-4 text-sm">
          <p>
            {role === "admin"
              ? "No workflows yet."
              : "No workflows yet. Ask an admin to assign workflows to you."}
          </p>
          <Link href="/designer" className="font-medium underline">
            Open the Designer
          </Link>
        </CardContent>
      </Card>
    );
  } else {
    const first = offset + 1;
    const last = offset + data.items.length;
    body = (
      <>
        <div className="not-prose mb-4 flex flex-wrap items-center gap-3">
          <Input
            type="search"
            aria-label="Filter workflows"
            placeholder="Filter workflows by name"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="max-w-sm"
          />
          {data.total > PAGE_SIZE && (
            <span className="text-sm text-muted-foreground">
              Filters the workflows on this page
            </span>
          )}
        </div>
        {shown.length === 0 ? (
          <p>No workflows on this page match “{filter.trim()}”</p>
        ) : (
          <ul className="not-prose flex flex-col gap-2">
            {shown.map((w) => (
              <li key={w.id}>
                <Link
                  href={`/docs/flows/workflows/${w.id}`}
                  className="block rounded-lg focus-visible:outline-2"
                >
                  <Card className="transition-colors hover:bg-muted">
                    <CardContent className="flex items-start justify-between gap-3 p-4">
                      <span className="min-w-0">
                        <span className="block font-medium">{w.name}</span>
                        {w.description && (
                          <span className="block truncate text-sm text-muted-foreground">
                            {w.description}
                          </span>
                        )}
                      </span>
                      <WorkflowStatusBadge status={w.status} />
                    </CardContent>
                  </Card>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {data.total > PAGE_SIZE && (
          <nav
            aria-label="Pagination"
            className="not-prose mt-4 flex items-center justify-between text-sm"
          >
            <span>
              {needle
                ? `${shown.length} matching on this page`
                : `Showing ${first}–${last} of ${data.total}`}
            </span>
            <span className="flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={offset === 0}
                onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={offset + PAGE_SIZE >= data.total}
                onClick={() => changePage(offset + PAGE_SIZE)}
              >
                Next
              </Button>
            </span>
          </nav>
        )}
      </>
    );
  }

  return (
    <DocsShell breadcrumbs={CRUMBS}>
      <FocusHeading>Workflows</FocusHeading>
      <p>Generated pages for the workflows you can see. They always match the saved workflow.</p>
      {body}
    </DocsShell>
  );
}
