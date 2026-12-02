"use client";

import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { ComposerApiError } from "@/lib/api/client";
import { getDocumentPage } from "@/lib/api/documents";
import { formatDateDisplay, parseISODate } from "@/lib/date-format";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { DocPager } from "./doc-pager";
import { DocsNotFound } from "./docs-not-found";
import { DocsShell } from "./docs-shell";
import { MarkdownView } from "./markdown-view";

/** The page shows its title as the H1, so a leading `# Title` in the Markdown would repeat it. */
export function stripLeadingTitle(markdown: string): string {
  return markdown.replace(/^\s*#[ \t]+[^\n]*\n+/, "");
}

export function DocPageView({ slug }: { slug: string }) {
  const page = useQuery({
    queryKey: ["docs-page", slug],
    queryFn: () => getDocumentPage(slug),
    staleTime: 60_000,
  });
  const titleRef = useRef<HTMLHeadingElement>(null);
  const loadedSlug = page.data?.slug;

  // Move focus to the page heading after navigation, so screen readers announce the new page.
  useEffect(() => {
    if (loadedSlug) titleRef.current?.focus();
  }, [loadedSlug]);

  if (page.error instanceof ComposerApiError && page.error.status === 404) {
    return <DocsNotFound />;
  }

  if (page.isError) {
    return (
      <DocsShell breadcrumbs={[{ label: "Documents", href: "/docs" }]}>
        <Card className="not-prose">
          <CardContent className="flex flex-col items-start gap-2 p-4 text-sm">
            <p>This page could not be loaded.</p>
            <Button size="sm" variant="outline" onClick={() => page.refetch()}>
              Retry
            </Button>
          </CardContent>
        </Card>
      </DocsShell>
    );
  }

  if (!page.data) {
    return (
      <DocsShell breadcrumbs={[{ label: "Documents", href: "/docs" }]}>
        <div className="not-prose flex flex-col gap-3" aria-busy>
          <Skeleton className="h-9 w-2/3" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-5/6" />
          <Skeleton className="h-4 w-4/6" />
        </div>
      </DocsShell>
    );
  }

  const doc = page.data;
  const updated = doc.updated ? parseISODate(doc.updated) : undefined;

  return (
    <DocsShell
      toc={doc.headings}
      breadcrumbs={[
        { label: "Documents", href: "/docs" },
        { label: doc.sectionTitle },
        { label: doc.title },
      ]}
    >
      <h1 ref={titleRef} tabIndex={-1} className="outline-none">
        {doc.title}
      </h1>
      {updated && (
        <p className="not-prose -mt-2 mb-6 text-sm text-muted-foreground">
          Updated {formatDateDisplay(updated)}
        </p>
      )}
      <MarkdownView markdown={stripLeadingTitle(doc.markdown)} />
      <DocPager prev={doc.prev} next={doc.next} />
    </DocsShell>
  );
}
