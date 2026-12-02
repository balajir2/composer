"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { getDocumentPage } from "@/lib/api/documents";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { DocsSearchButton } from "./docs-search-button";
import { DocsShell } from "./docs-shell";
import { MarkdownView } from "./markdown-view";
import { stripLeadingTitle } from "./doc-page-view";

const START_HERE = [
  {
    title: "Getting started",
    href: "/docs/manuals/getting-started",
    blurb: "Sign in and run your first workflow.",
  },
  {
    title: "Designer guide",
    href: "/docs/manuals/designer-guide",
    blurb: "Build, test and publish workflows.",
  },
  {
    title: "Step reference",
    href: "/docs/flows/steps",
    blurb: "Every step type and its settings.",
  },
  {
    title: "Architecture",
    href: "/docs/architecture/architecture",
    blurb: "How Composer is put together.",
  },
];

export function DocsLanding() {
  const overview = useQuery({
    queryKey: ["docs-page", "overview/readme"],
    queryFn: () => getDocumentPage("overview/readme"),
    staleTime: 60_000,
  });

  return (
    <DocsShell breadcrumbs={[{ label: "Documents" }]}>
      <div className="not-prose mb-10">
        <h1 className="text-3xl font-bold tracking-tight">Composer documentation</h1>
        <p className="mt-2 text-muted-foreground">
          Guides, references and operations notes for everyone who builds or runs workflows.
        </p>
        <DocsSearchButton className="mt-5 h-11 w-full max-w-xl justify-start px-4 text-muted-foreground" />
      </div>

      <section aria-labelledby="start-here" className="not-prose mb-10">
        <h2 id="start-here" className="mb-3 text-lg font-semibold">
          Start here
        </h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {START_HERE.map((c) => (
            <Link key={c.href} href={c.href} className="rounded-lg focus-visible:outline-2">
              <Card className="h-full transition-colors hover:bg-muted">
                <CardHeader>
                  <CardTitle>{c.title}</CardTitle>
                  <CardDescription>{c.blurb}</CardDescription>
                </CardHeader>
              </Card>
            </Link>
          ))}
        </div>
      </section>

      {overview.data ? (
        <MarkdownView markdown={stripLeadingTitle(overview.data.markdown)} />
      ) : overview.isLoading ? (
        <Skeleton className="not-prose h-32 w-full" />
      ) : null}
    </DocsShell>
  );
}
