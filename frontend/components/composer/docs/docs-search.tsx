"use client";

import { Fragment, useMemo, useState } from "react";
import { Command } from "cmdk";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { searchDocs, useDocsSearchIndex, type SearchHit } from "./use-docs-search-index";

export { useDocsSearch } from "./docs-search-context";

function hitUrl(hit: SearchHit) {
  return `/docs/${hit.slug}${hit.anchor ? `#${hit.anchor}` : ""}`;
}

function groupBySection(hits: SearchHit[]) {
  const groups = new Map<string, SearchHit[]>();
  for (const hit of hits) groups.set(hit.section, [...(groups.get(hit.section) ?? []), hit]);
  return [...groups.entries()];
}

function Snippet({ parts }: { parts: SearchHit["snippet"] }) {
  // Plain text nodes, with the match in <mark>; React escapes everything.
  return (
    <span className="line-clamp-2 text-xs text-muted-foreground">
      {parts.map((p, i) => (
        <Fragment key={i}>
          {p.match ? (
            <mark className="rounded bg-primary/20 px-0.5 text-foreground">{p.text}</mark>
          ) : (
            p.text
          )}
        </Fragment>
      ))}
    </span>
  );
}

function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="rounded border px-1.5 text-xs">{children}</kbd>;
}

/** The Ctrl+K command dialog. Open state lives in `DocsSearchProvider`. */
export function DocsSearch({
  open,
  onOpenChange,
}: {
  open: boolean;
  /** `restoreFocus` is false when closing to navigate, so the new page can place focus. */
  onOpenChange: (open: boolean, restoreFocus?: boolean) => void;
}) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const { index, isError, isLoading, retry } = useDocsSearchIndex(open);
  const trimmed = query.trim();
  const hits = useMemo(
    () => (index && trimmed ? searchDocs(index, query) : []),
    [index, query, trimmed]
  );
  const groups = useMemo(() => groupBySection(hits), [hits]);

  function handleOpenChange(next: boolean) {
    if (!next) setQuery("");
    onOpenChange(next);
  }

  function go(hit: SearchHit) {
    setQuery("");
    onOpenChange(false, false);
    router.push(hitUrl(hit));
  }

  return (
    <Command.Dialog
      open={open}
      onOpenChange={handleOpenChange}
      label="Search documentation"
      shouldFilter={false}
      overlayClassName="fixed inset-0 z-50 bg-black/40 print:hidden"
      contentClassName="fixed left-1/2 top-[15vh] z-50 w-[min(42rem,calc(100vw-2rem))] -translate-x-1/2 overflow-hidden rounded-xl border bg-popover text-popover-foreground shadow-lg print:hidden"
    >
      <Command.Input
        aria-label="Search documentation"
        placeholder="Search documentation…"
        value={query}
        onValueChange={setQuery}
        className="w-full border-b bg-transparent px-4 py-3 text-sm outline-hidden"
      />
      <div role="status" aria-live="polite" className="sr-only">
        {index && trimmed ? `${hits.length} ${hits.length === 1 ? "result" : "results"}` : ""}
      </div>
      <Command.List className="max-h-[60vh] overflow-y-auto p-2">
        {isError ? (
          <div className="flex flex-col items-center gap-3 p-6 text-sm">
            <p>Search is unavailable right now.</p>
            <Button type="button" variant="outline" size="sm" onClick={retry}>
              Retry
            </Button>
          </div>
        ) : isLoading ? (
          <p className="p-6 text-center text-sm text-muted-foreground">Loading search index…</p>
        ) : !trimmed ? (
          <p className="p-6 text-center text-sm text-muted-foreground">
            Press <Kbd>Ctrl K</Kbd> or <Kbd>/</Kbd> to open search anywhere in the documentation.{" "}
            <Kbd>↑</Kbd> <Kbd>↓</Kbd> to move, <Kbd>Enter</Kbd> to open, <Kbd>Esc</Kbd> to close.
          </p>
        ) : hits.length === 0 ? (
          <p className="p-6 text-center text-sm text-muted-foreground">
            No results for “{trimmed}”
          </p>
        ) : (
          groups.map(([section, items]) => (
            <Command.Group
              key={section}
              heading={section}
              className="**:[[cmdk-group-heading]]:px-2 **:[[cmdk-group-heading]]:py-1.5 **:[[cmdk-group-heading]]:text-xs **:[[cmdk-group-heading]]:font-medium **:[[cmdk-group-heading]]:text-muted-foreground"
            >
              {items.map((hit) => (
                <Command.Item
                  key={`${hit.slug}#${hit.anchor ?? ""}`}
                  value={`${hit.slug}#${hit.anchor ?? ""}`}
                  onSelect={() => go(hit)}
                  className="flex cursor-pointer flex-col gap-0.5 rounded-md px-2 py-2 data-[selected=true]:bg-accent"
                >
                  <span className="text-sm font-medium">
                    {hit.title}
                    {hit.heading ? (
                      <span className="font-normal text-muted-foreground"> › {hit.heading}</span>
                    ) : null}
                  </span>
                  <Snippet parts={hit.snippet} />
                </Command.Item>
              ))}
            </Command.Group>
          ))
        )}
      </Command.List>
    </Command.Dialog>
  );
}
