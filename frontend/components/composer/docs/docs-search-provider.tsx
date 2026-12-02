"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { DocsSearch } from "./docs-search";
import { DocsSearchContext } from "./docs-search-context";

function isTypingTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return false;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return true;
  const editable = target.getAttribute("contenteditable");
  return target.isContentEditable || (editable !== null && editable !== "false");
}

/** Owns the search dialog's open state and the global shortcuts (Ctrl/Cmd+K, and `/`). */
export function DocsSearchProvider({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const openSearch = useCallback(() => setOpen(true), []);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (open || e.defaultPrevented) return;
      const isChord = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k";
      const isSlash =
        e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !isTypingTarget(e.target);
      if (!isChord && !isSlash) return;
      e.preventDefault();
      setOpen(true);
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const api = useMemo(() => ({ open: openSearch }), [openSearch]);
  return (
    <DocsSearchContext.Provider value={api}>
      {children}
      <DocsSearch open={open} onOpenChange={setOpen} />
    </DocsSearchContext.Provider>
  );
}
