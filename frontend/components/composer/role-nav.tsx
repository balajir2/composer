"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

type NavItem = {
  href: string;
  label: string;
  /** Path prefix that also lights this item, so every page in a section highlights it. */
  match?: string;
  /** Active only on `href` itself (and `match`), never on deeper paths. */
  exact?: boolean;
};
type NavGroup = {
  label: string;
  /** The group's "landing" page — the section header itself is clickable. */
  href: string;
  items: NavItem[];
  /** Role gate.  When set, only users with the matching role see the group. */
  adminOnly?: boolean;
};

// Top-level groups, displayed top-to-bottom.  Each renders as a section
// header (uppercase label) with its sub-items indented underneath, so the
// hierarchy reads like a proper menu rather than the previous flat list.
const NAV_GROUPS: NavGroup[] = [
  {
    label: "Designer",
    href: "/designer",
    items: [
      { href: "/designer", label: "Workflows" },
      { href: "/designer/insights", label: "Insights" },
    ],
  },
  {
    label: "Run workflows",
    href: "/runs",
    items: [
      { href: "/runs", label: "Run a workflow" },
      { href: "/runs/history", label: "History" },
      { href: "/runs/api-keys", label: "API keys" },
    ],
  },
  {
    label: "Documents",
    href: "/docs",
    items: [
      { href: "/docs", label: "Overview", match: "/docs/overview", exact: true },
      { href: "/docs/manuals/getting-started", label: "User manuals", match: "/docs/manuals" },
      { href: "/docs/flows/steps", label: "Flow definitions", match: "/docs/flows" },
      {
        href: "/docs/architecture/architecture",
        label: "Architecture",
        match: "/docs/architecture",
      },
      { href: "/docs/operations/overview", label: "Operations", match: "/docs/operations" },
      { href: "/docs/api/reference", label: "API reference", match: "/docs/api" },
    ],
  },
  {
    label: "Admin",
    href: "/admin",
    adminOnly: true,
    items: [
      { href: "/admin", label: "Dashboard" },
      { href: "/admin/insights", label: "Insights" },
      { href: "/admin/users", label: "Users" },
      { href: "/admin/mcp-servers", label: "MCP servers" },
      { href: "/admin/tools", label: "Built-in tools" },
      { href: "/admin/llm-keys", label: "LLM keys" },
      { href: "/admin/llm-models", label: "LLM models" },
      { href: "/admin/workflows", label: "Workflows" },
    ],
  },
];

function isActive(pathname: string, href: string): boolean {
  if (pathname === href) return true;
  // Stricter prefix-match: only matches when the next character is "/" so
  // "/runs" doesn't claim "/runs-archive" as active.
  return pathname.startsWith(href + "/");
}

function itemMatches(pathname: string, it: NavItem): boolean {
  if (pathname === it.href || (it.match !== undefined && isActive(pathname, it.match))) return true;
  return !it.exact && isActive(pathname, it.href);
}

export function RoleNav({
  userRole,
}: {
  /** Renders all groups the user has access to.  Members see Designer +
   *  Run workflows; admins additionally see the Admin group. */
  userRole: "admin" | "member";
}) {
  const pathname = usePathname();
  const visible = NAV_GROUPS.filter((g) => !g.adminOnly || userRole === "admin");

  return (
    <nav className="flex flex-col gap-4">
      {visible.map((group) => {
        // The group is "active" if any of its items (or the group's own
        // href) matches the current path.  We use this to highlight the
        // section header so users always know where they are at a glance.
        const groupActive =
          isActive(pathname, group.href) || group.items.some((it) => itemMatches(pathname, it));
        return (
          <div key={group.href} className="flex flex-col">
            <Link
              href={group.href}
              className={
                "px-4 pb-1 pt-0.5 text-[0.65rem] font-bold uppercase tracking-[1.5px] transition-colors " +
                (groupActive ? "text-white" : "text-white/40 hover:text-white/70")
              }
            >
              {group.label}
            </Link>
            <div className="flex flex-col">
              {group.items.map((it) => {
                // A sibling with a longer matching href wins, so "/designer/insights"
                // does not also light up "Workflows" ("/designer").
                const active =
                  itemMatches(pathname, it) &&
                  !group.items.some(
                    (o) => o.href.length > it.href.length && itemMatches(pathname, o)
                  );
                return (
                  <Link
                    key={it.href}
                    href={it.href}
                    className={
                      "flex items-center border-r-2 py-1.5 pl-7 pr-4 text-[0.82rem] transition-colors " +
                      (active
                        ? "border-[var(--brand-pink)] bg-[var(--brand-pink-alpha)] font-semibold text-white"
                        : "hover:bg-white/8 border-transparent text-white/65 hover:text-white")
                    }
                  >
                    {it.label}
                  </Link>
                );
              })}
            </div>
          </div>
        );
      })}
    </nav>
  );
}
