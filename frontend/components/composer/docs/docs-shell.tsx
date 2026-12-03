"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ListIcon, MenuIcon } from "lucide-react";
import { getDocumentsNav, type DocHeading } from "@/lib/api/documents";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Breadcrumbs } from "./breadcrumbs";
import { DocsToc } from "./docs-toc";
import { DocsTree } from "./docs-tree";
import type { Crumb } from "./types";

/**
 * The reading layout for every /docs page: section tree on the left, the page in the middle,
 * "On this page" on the right. Below `lg` the tree moves into a sheet, and below `xl` so does
 * the table of contents (the app's own sidebar already takes a quarter of a laptop screen).
 */
export function DocsShell({
  breadcrumbs,
  toc,
  children,
}: {
  breadcrumbs: Crumb[];
  toc?: DocHeading[];
  children: React.ReactNode;
}) {
  const nav = useQuery({ queryKey: ["docs-nav"], queryFn: getDocumentsNav, staleTime: 60_000 });
  const [treeOpen, setTreeOpen] = useState(false);
  const [tocOpen, setTocOpen] = useState(false);
  const hasToc = (toc ?? []).some((h) => h.level === 2 || h.level === 3);

  const tree = nav.isError ? (
    <Card>
      <CardContent className="flex flex-col items-start gap-2 p-4 text-sm">
        <p>The document list could not be loaded.</p>
        <Button size="sm" variant="outline" onClick={() => nav.refetch()}>
          Retry
        </Button>
      </CardContent>
    </Card>
  ) : nav.data ? (
    <DocsTree sections={nav.data.sections} onNavigate={() => setTreeOpen(false)} />
  ) : (
    <div className="flex flex-col gap-2" aria-busy>
      <Skeleton className="h-6 w-full" />
      <Skeleton className="h-6 w-3/4" />
      <Skeleton className="h-6 w-5/6" />
    </div>
  );

  return (
    <div className="mx-auto flex max-w-352 gap-6">
      <aside className="sticky top-18 hidden max-h-[calc(100vh-6rem)] w-56 shrink-0 self-start overflow-y-auto xl:block print:hidden">
        {tree}
      </aside>

      <div className="min-w-0 flex-1">
        <div className="mb-4 flex gap-2 2xl:hidden print:hidden">
          <Button
            variant="outline"
            size="sm"
            className="xl:hidden"
            onClick={() => setTreeOpen(true)}
          >
            <MenuIcon aria-hidden className="size-4" />
            Browse documents
          </Button>
          {hasToc && (
            <Button variant="outline" size="sm" onClick={() => setTocOpen(true)}>
              <ListIcon aria-hidden className="size-4" />
              On this page
            </Button>
          )}
        </div>
        <Breadcrumbs items={breadcrumbs} />
        <article className="prose max-w-3xl dark:not-print:prose-invert print:max-w-none prose-code:rounded prose-code:bg-muted prose-code:px-1 prose-code:py-0.5 prose-code:font-normal prose-code:before:content-none prose-code:after:content-none">
          {children}
        </article>
      </div>

      {hasToc && (
        <aside className="sticky top-18 hidden max-h-[calc(100vh-6rem)] w-56 shrink-0 self-start overflow-y-auto 2xl:block print:hidden">
          <DocsToc headings={toc ?? []} />
        </aside>
      )}

      <Sheet open={treeOpen} onOpenChange={setTreeOpen}>
        <SheetContent side="left" className="overflow-y-auto">
          <SheetHeader>
            <SheetTitle>Documents</SheetTitle>
            <SheetDescription>Browse the documentation sections.</SheetDescription>
          </SheetHeader>
          <div className="px-4 pb-4">{tree}</div>
        </SheetContent>
      </Sheet>
      <Sheet open={tocOpen} onOpenChange={setTocOpen}>
        <SheetContent side="right" className="overflow-y-auto">
          <SheetHeader>
            <SheetTitle>On this page</SheetTitle>
            <SheetDescription>Jump to a heading on this page.</SheetDescription>
          </SheetHeader>
          <div className="px-4 pb-4">
            <DocsToc headings={toc ?? []} onNavigate={() => setTocOpen(false)} />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
