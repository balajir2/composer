import type { LucideIcon } from "lucide-react";
import {
  BarChart3,
  BookMarked,
  BookOpen,
  Building2,
  Code2,
  FileText,
  GitBranch,
  History,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  Play,
  Server,
  Shield,
  Users,
  Workflow,
  Wrench,
} from "lucide-react";

export type NavLink = {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Path prefix that also lights this link, so every page in a section highlights it. */
  match?: string;
  /** Active only on `href` itself (and `match`), never on deeper paths. */
  exact?: boolean;
};

export type NavGroup = {
  id: "docs" | "admin";
  label: string;
  /** The group's landing page; the header itself is a link. */
  href: string;
  icon: LucideIcon;
  items: NavLink[];
  /** Role gate: only admins see the group. */
  adminOnly?: boolean;
};

const DOCS: NavGroup = {
  id: "docs",
  label: "Documents",
  href: "/docs",
  icon: BookOpen,
  items: [
    { href: "/docs", label: "Overview", icon: FileText, match: "/docs/overview", exact: true },
    {
      href: "/docs/manuals/getting-started",
      label: "User manuals",
      icon: BookMarked,
      match: "/docs/manuals",
    },
    { href: "/docs/flows/steps", label: "Flow definitions", icon: GitBranch, match: "/docs/flows" },
    {
      href: "/docs/architecture/architecture",
      label: "Architecture",
      icon: Building2,
      match: "/docs/architecture",
    },
    {
      href: "/docs/operations/overview",
      label: "Operations",
      icon: Server,
      match: "/docs/operations",
    },
    { href: "/docs/api/reference", label: "API reference", icon: Code2, match: "/docs/api" },
  ],
};

const ADMIN: NavGroup = {
  id: "admin",
  label: "Admin",
  href: "/admin",
  icon: Shield,
  adminOnly: true,
  items: [
    { href: "/admin", label: "Dashboard", icon: LayoutDashboard, exact: true },
    { href: "/admin/users", label: "Users", icon: Users },
    { href: "/admin/models", label: "Models & keys", icon: KeyRound },
    { href: "/admin/tools", label: "Tools & MCP", icon: Wrench },
    { href: "/admin/workflows", label: "All workflows", icon: ListChecks },
  ],
};

export function insightsHref(role: "admin" | "member"): string {
  return role === "admin" ? "/admin/insights" : "/designer/insights";
}

export function navFor(role: "admin" | "member"): { entries: NavLink[]; groups: NavGroup[] } {
  return {
    entries: [
      { href: "/designer", label: "Workflows", icon: Workflow },
      { href: "/runs", label: "Run", icon: Play },
      { href: "/runs/history", label: "History", icon: History },
      // Both Insights pages light this one entry.
      {
        href: insightsHref(role),
        label: "Insights",
        icon: BarChart3,
        match: role === "admin" ? "/designer/insights" : undefined,
      },
    ],
    groups: [DOCS, ...(role === "admin" ? [ADMIN] : [])],
  };
}

export function isActive(pathname: string, href: string): boolean {
  if (pathname === href) return true;
  // Only match when the next character is "/" so "/runs" doesn't claim "/runs-archive".
  return pathname.startsWith(href + "/");
}

export function itemMatches(pathname: string, it: NavLink): boolean {
  if (pathname === it.href || (it.match !== undefined && isActive(pathname, it.match))) return true;
  return !it.exact && isActive(pathname, it.href);
}

/** The href of the longest matching link, so exactly one link is active. */
export function activeHref(pathname: string, links: NavLink[]): string | null {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  let best: NavLink | null = null;
  for (const l of links) {
    if (itemMatches(path, l) && (!best || l.href.length > best.href.length)) best = l;
  }
  return best?.href ?? null;
}
