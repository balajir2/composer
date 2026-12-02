"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronRightIcon } from "lucide-react";
import type { NavSection } from "@/lib/api/documents";
import { cn } from "@/lib/utils";

type TreeLink = { href: string; title: string; active: (path: string) => boolean };
type TreeSection = { id: string; title: string; links: TreeLink[] };

const underPrefix = (prefix: string) => (path: string) =>
  path === prefix || path.startsWith(prefix + "/");

/** Pages generated from the step catalog and the user's workflows, not from Markdown files. */
const FLOW_SECTION: TreeSection = {
  id: "flows",
  title: "Flow definitions",
  links: [
    {
      href: "/docs/flows/steps",
      title: "Step reference",
      active: underPrefix("/docs/flows/steps"),
    },
    {
      href: "/docs/flows/workflows",
      title: "Workflows",
      active: underPrefix("/docs/flows/workflows"),
    },
  ],
};

function toTree(sections: NavSection[]): TreeSection[] {
  const tree: TreeSection[] = sections.map((s) => ({
    id: s.id,
    title: s.title,
    links: s.pages.map((p) => ({
      href: `/docs/${p.slug}`,
      title: p.title,
      active: (path: string) => path === `/docs/${p.slug}`,
    })),
  }));
  // Flow definitions sit after the manuals, matching the sidebar menu order.
  const at = tree.findIndex((s) => s.id === "manuals");
  tree.splice(at === -1 ? tree.length : at + 1, 0, FLOW_SECTION);
  return tree;
}

export function DocsTree({
  sections,
  onNavigate,
}: {
  sections: NavSection[];
  /** Called when a link is followed, so a surrounding sheet can close. */
  onNavigate?: () => void;
}) {
  const pathname = usePathname().replace(/\/+$/, "") || "/";
  const [toggled, setToggled] = useState<Record<string, boolean>>({});

  return (
    <nav aria-label="Documentation sections" className="flex flex-col gap-1 text-sm">
      {toTree(sections).map((section) => {
        const holdsActive = section.links.some((l) => l.active(pathname));
        const open = toggled[section.id] ?? holdsActive;
        const listId = `docs-tree-${section.id}`;
        return (
          <div key={section.id}>
            <button
              type="button"
              aria-expanded={open}
              aria-controls={open ? listId : undefined}
              onClick={() => setToggled((t) => ({ ...t, [section.id]: !open }))}
              className="flex w-full items-center gap-1 rounded-md px-2 py-1.5 text-left font-semibold hover:bg-muted"
            >
              <ChevronRightIcon
                aria-hidden
                className={cn("size-4 shrink-0 transition-transform", open && "rotate-90")}
              />
              {section.title}
            </button>
            {open ? (
              <ul id={listId} className="ml-3 border-l pl-2">
                {section.links.map((link) => {
                  const active = link.active(pathname);
                  return (
                    <li key={link.href}>
                      <Link
                        href={link.href}
                        aria-current={active ? "page" : undefined}
                        onClick={onNavigate}
                        className={cn(
                          "block rounded-md px-2 py-1 text-muted-foreground hover:text-foreground",
                          active && "bg-muted font-medium text-foreground"
                        )}
                      >
                        {link.title}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </div>
        );
      })}
    </nav>
  );
}
