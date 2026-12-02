"use client";

import { SearchIcon } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * PLACEHOLDER for Task 5. It does nothing yet; Task 5 replaces its onClick with the search
 * dialog's `open()` (from `useDocsSearch()`) and adds the Ctrl+K hint's behaviour.
 */
export function DocsSearchButton({ className }: { className?: string }) {
  return (
    <Button type="button" variant="outline" className={className}>
      <SearchIcon aria-hidden className="size-4" />
      Search documentation
      <kbd className="ml-auto rounded border px-1.5 text-xs text-muted-foreground">Ctrl K</kbd>
    </Button>
  );
}
