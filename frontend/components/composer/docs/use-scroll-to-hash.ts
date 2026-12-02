"use client";

import { useEffect } from "react";

/**
 * Content arrives after a fetch, so the browser's own scroll to `#fragment` has already missed.
 * Once `ready` is set, scroll to and focus the named element, or else focus the page's H1.
 */
export function useScrollToHash(ready: string | undefined) {
  useEffect(() => {
    if (!ready) return;
    const raw = window.location.hash.slice(1);
    let id = raw;
    try {
      id = decodeURIComponent(raw);
    } catch {
      /* malformed escape such as "#%": use the text as typed */
    }
    const focus = (el: HTMLElement, options?: FocusOptions) => {
      if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
      el.focus(options);
    };
    const target = id ? document.getElementById(id) : null;
    if (target) {
      target.scrollIntoView();
      focus(target, { preventScroll: true });
      return;
    }
    const title = document.querySelector<HTMLElement>("article h1");
    if (title) focus(title);
  }, [ready]);
}
