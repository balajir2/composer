"use client";

import { useEffect, useMemo, useState } from "react";
import type { DocHeading } from "@/lib/api/documents";
import { cn } from "@/lib/utils";

/** "On this page": H2 and H3 headings, with the one being read highlighted as you scroll. */
export function DocsToc({
  headings,
  onNavigate,
}: {
  headings: DocHeading[];
  onNavigate?: () => void;
}) {
  const items = useMemo(() => headings.filter((h) => h.level === 2 || h.level === 3), [headings]);
  const [active, setActive] = useState<string | null>(null);

  useEffect(() => {
    if (items.length === 0 || typeof IntersectionObserver === "undefined") return;
    const visible = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visible.add(entry.target.id);
          else visible.delete(entry.target.id);
        }
        const first = items.find((h) => visible.has(h.id));
        if (first) setActive(first.id);
      },
      // A heading counts as "being read" while it is in the top 30% of the viewport.
      { rootMargin: "0px 0px -70% 0px" }
    );
    for (const h of items) {
      const el = document.getElementById(h.id);
      if (el) observer.observe(el);
    }
    return () => observer.disconnect();
  }, [items]);

  if (items.length === 0) return null;

  return (
    <nav aria-label="On this page" className="text-sm">
      <p className="mb-2 font-semibold">On this page</p>
      <ul className="flex flex-col gap-1 border-l">
        {items.map((h) => (
          <li key={h.id}>
            <a
              href={`#${h.id}`}
              onClick={onNavigate}
              aria-current={active === h.id ? "location" : undefined}
              className={cn(
                "-ml-px block border-l py-0.5 text-muted-foreground hover:text-foreground",
                h.level === 3 ? "pl-6" : "pl-3",
                active === h.id
                  ? "border-primary font-medium text-foreground"
                  : "border-transparent"
              )}
            >
              {h.text}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
