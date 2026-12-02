"use client";

import { useQueryClient } from "@tanstack/react-query";
import { SearchIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useDocsSearch } from "./docs-search-context";
import { docsSearchIndexQuery } from "./use-docs-search-index";

/** Opens the search dialog (the same one Ctrl+K opens). */
export function DocsSearchButton({ className }: { className?: string }) {
  const { open } = useDocsSearch();
  const queryClient = useQueryClient();
  // Warm the index so the first open is usually instant.
  const prefetch = () => void queryClient.prefetchQuery(docsSearchIndexQuery);
  return (
    <Button
      type="button"
      variant="outline"
      className={className}
      onClick={open}
      onMouseEnter={prefetch}
      onFocus={prefetch}
    >
      <SearchIcon aria-hidden className="size-4" />
      Search documentation
      <kbd className="ml-auto rounded border px-1.5 text-xs text-muted-foreground">Ctrl K</kbd>
    </Button>
  );
}
