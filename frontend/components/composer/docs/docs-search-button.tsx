"use client";

import { SearchIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useDocsSearch } from "./docs-search-context";

/** Opens the search dialog (the same one Ctrl+K opens). */
export function DocsSearchButton({ className }: { className?: string }) {
  const { open } = useDocsSearch();
  return (
    <Button type="button" variant="outline" className={className} onClick={open}>
      <SearchIcon aria-hidden className="size-4" />
      Search documentation
      <kbd className="ml-auto rounded border px-1.5 text-xs text-muted-foreground">Ctrl K</kbd>
    </Button>
  );
}
