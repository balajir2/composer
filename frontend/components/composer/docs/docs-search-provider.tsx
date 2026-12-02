"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
  // The element that had focus when search opened. The dialog has no Radix trigger, so
  // Radix would drop focus on <body>; we put it back ourselves when the dialog is dismissed.
  const returnFocusTo = useRef<HTMLElement | null>(null);

  const openSearch = useCallback(() => {
    returnFocusTo.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setOpen(true);
  }, []);

  const handleOpenChange = useCallback(
    (next: boolean, restoreFocus = true) => {
      if (next) return openSearch();
      setOpen(false);
      const target = returnFocusTo.current;
      returnFocusTo.current = null;
      if (restoreFocus && target) setTimeout(() => target.focus(), 0);
    },
    [openSearch]
  );

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.defaultPrevented || e.isComposing) return;
      const isChord =
        (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k";
      const isSlash =
        e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !isTypingTarget(e.target);
      if (open) {
        // Ctrl/Cmd+K toggles the dialog closed; `/` is just a character in the search input.
        if (!isChord) return;
        e.preventDefault();
        handleOpenChange(false);
        return;
      }
      if (!isChord && !isSlash) return;
      e.preventDefault();
      openSearch();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, openSearch, handleOpenChange]);

  const api = useMemo(() => ({ open: openSearch }), [openSearch]);
  return (
    <DocsSearchContext.Provider value={api}>
      {children}
      <DocsSearch open={open} onOpenChange={handleOpenChange} />
    </DocsSearchContext.Provider>
  );
}
