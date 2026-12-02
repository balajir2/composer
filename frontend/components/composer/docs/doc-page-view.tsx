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
import { FocusHeading } from "./focus-heading";
import { MarkdownView } from "./markdown-view";

/** True when the Markdown opens with its own `# Title`, which then serves as the page's H1. */
export function hasLeadingTitle(markdown: string): boolean {
  return /^\s*#[ \t]+\S/.test(markdown);
}

export function DocPageView({ slug }: { slug: string }) {
  const page = useQuery({
    queryKey: ["docs-page", slug],
    queryFn: () => getDocumentPage(slug),
    staleTime: 60_000,
  });
  const contentRef = useRef<HTMLDivElement>(null);
  const loadedSlug = page.data?.slug;

  // The content arrives after the fetch, so the browser's own scroll to `#fragment` has already
  // missed. Once it is on screen, go to the named heading; otherwise focus the page title so
  // screen readers announce the new page.
  useEffect(() => {
    if (!loadedSlug) return;
    const raw = window.location.hash.slice(1);
    let id = raw;
    try {
      id = decodeURIComponent(raw);
    } catch {
      /* malformed escape such as "#%": use the text as typed */
    }
    const target = id ? document.getElementById(id) : null;
    const focus = (el: HTMLElement, options?: FocusOptions) => {
      if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
      el.focus(options);
    };
    if (target && contentRef.current?.contains(target)) {
      target.scrollIntoView();
      focus(target, { preventScroll: true });
      return;
    }
    const title = contentRef.current?.querySelector<HTMLElement>("h1");
    if (title) focus(title);
  }, [loadedSlug]);

  if (page.error instanceof ComposerApiError && page.error.status === 404) {
    return <DocsNotFound />;
  }

  if (page.isError) {
    return (
      <DocsShell breadcrumbs={[{ label: "Documents", href: "/docs" }]}>
        <FocusHeading>This page could not be loaded</FocusHeading>
        <Card className="not-prose">
          <CardContent className="flex flex-col items-start gap-2 p-4 text-sm">
            <p>Check your connection and try again.</p>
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
  const titled = hasLeadingTitle(doc.markdown);
  const dateLine = updated ? (
    <p className="not-prose mb-6 text-sm text-muted-foreground">
      Updated {formatDateDisplay(updated)}
    </p>
  ) : null;

  return (
    <DocsShell
      toc={doc.headings}
      breadcrumbs={[
        { label: "Documents", href: "/docs" },
        { label: doc.sectionTitle },
        { label: doc.title },
      ]}
    >
      <div ref={contentRef}>
        {/* The Markdown is rendered whole so heading ids match the server's. A page whose
            Markdown has no leading H1 gets the manifest title as its H1 instead. */}
        {!titled && <h1 className="outline-hidden">{doc.title}</h1>}
        {!titled && dateLine}
        <MarkdownView markdown={doc.markdown} afterTitle={dateLine} />
        <DocPager prev={doc.prev} next={doc.next} />
      </div>
    </DocsShell>
  );
}
