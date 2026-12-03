# App shell navigation and dark theme Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pinned, task-named, collapsible left navigation with an account menu, merged admin pages, and a real dark theme that follows the OS with a Light / Dark / System override.

**Architecture:** Navigation data and matching rules move into a pure module (`nav-config.ts`) that the new `RoleNav` renders as top-level entries plus collapsible groups ("tuck-ins") and an icon rail. `AppShell` becomes a fixed-height frame whose content column is the scroll container, with an `AccountMenu` dropdown in the sidebar footer. `next-themes` sets a `.dark` class on `<html>`; every colour comes from CSS tokens in `globals.css`, with a contrast test guarding the token pairs.

**Tech Stack:** Next.js 16 (App Router, Turbopack), React 19, Tailwind 4 (CSS-first), shadcn/ui (`DropdownMenu`, `Tabs`, `Tooltip`), `next-themes` 0.4, lucide-react, React Flow v11, Vitest + Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-03-shell-navigation-and-dark-theme-design.md`

## Global Constraints

- Frontend only. No backend, API or Alembic change. Do not edit `pyproject.toml`, `uv.lock`, or anything under `src/`.
- `.github/workflows/ci.yml` may change in exactly one place: adding `e2e/shell.spec.ts` to the "Run smoke specs" command (Task 6).
- `localStorage` keys: `composer.nav.<group>` (values `"open"` / `"closed"`) and `composer.nav.collapsed` (values `"1"` / `"0"`). Every access is wrapped in try/catch.
- Theme: `next-themes` `ThemeProvider` with `attribute="class"`, `defaultTheme="system"`, `enableSystem`, `disableTransitionOnChange`; `suppressHydrationWarning` on `<html>`. The choice is per browser and never sent to the server.
- Keep `@custom-variant dark (&:where(.dark, .dark *));` in `globals.css`.
- WCAG AA: body text pairs ≥ 4.5:1; large text and UI components ≥ 3:1. This applies to light and dark.
- Print stays light: the sidebar and header are hidden in print, and print output keeps the light palette.
- Animations are disabled under `prefers-reduced-motion` (`motion-reduce:` utilities).
- The MCP OAuth callback (backend `src/api/mcp_servers.py:496`) returns to `/admin/mcp-servers?oauth=success|error&detail=...`. That URL must keep working: it redirects to `/admin/tools?tab=mcp&oauth=...&detail=...`.
- Frontend commands run in `frontend/`. Vitest needs the uppercase drive path, so run it from PowerShell: `Set-Location D:\GitHub\composer\.worktrees\shell\frontend; npx vitest --run <file>`. Typecheck: `npx tsc --noEmit`. Lint: `npx eslint .`. Format: `npx prettier --check .` (fix with `--write` on the files you changed).
- Commits: the author is Balaji Rajan <balajirajan@gmail.com> (already in the repo config), and every message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

---

## File structure

| File | Responsibility |
|---|---|
| `frontend/components/composer/nav/nav-config.ts` (new) | Nav entries and groups as data, `isActive` / `itemMatches` / `activeHref` pure helpers, `insightsHref(role)` |
| `frontend/components/composer/nav/use-persisted-flag.ts` (new) | `usePersistedFlag(key, default)` for `localStorage`, safe against throwing storage |
| `frontend/components/composer/role-nav.tsx` (rewrite) | Renders entries, tuck-ins, active states, the icon rail with tooltips and flyouts |
| `frontend/components/composer/account-menu.tsx` (new) | Sidebar footer dropdown: API keys, Change password, Theme radio, Sign out |
| `frontend/components/composer/app-shell.tsx` (modify) | Fixed-height frame, sticky header, collapse toggle, account menu |
| `frontend/app/providers.tsx`, `frontend/app/layout.tsx` (modify) | `ThemeProvider`, `suppressHydrationWarning` |
| `frontend/components/composer/admin/*-panel.tsx` (new, moved bodies) | `LlmKeysPanel`, `LlmModelsPanel`, `BuiltInToolsPanel`, `McpServersPanel` |
| `frontend/components/composer/admin/tabbed-page.tsx` (new) | URL-driven `?tab=` shadcn `Tabs` wrapper |
| `frontend/app/admin/models/page.tsx`, `frontend/app/admin/tools/page.tsx` | Merged pages |
| `frontend/app/admin/{llm-keys,llm-models,mcp-servers}/page.tsx` | Server-side redirects keeping the query |
| `frontend/app/globals.css` | Tokens, dark palette, React Flow variables, heading colour token |
| `frontend/lib/contrast.ts` (new) + `frontend/lib/theme-contrast.test.ts` (new) | WCAG contrast helper and the token-pair guard |
| `frontend/e2e/shell.spec.ts` (new) | Sticky sidebar, theme persistence without a flash |

---

### Task 1: Theme switching foundation

**Files:**
- Modify: `frontend/app/providers.tsx`, `frontend/app/layout.tsx`, `frontend/components/ui/sonner.tsx`, `frontend/components/composer/docs/code-block.tsx`, `frontend/components/composer/docs/mermaid-block.tsx`, `frontend/app/globals.css` (the comment above `@custom-variant` only), `frontend/lib/globals-css.test.ts`
- Create: `frontend/app/providers.test.tsx`

**Interfaces:**
- Produces: `useTheme()` from `next-themes` works everywhere under `Providers` (`theme`, `setTheme`, `resolvedTheme`). Later tasks rely on it.

- [ ] **Step 1: Write the failing test** (`frontend/app/providers.test.tsx`)

```tsx
import { cleanup, render, screen, act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useTheme } from "next-themes";
import { Providers } from "./providers";

vi.mock("next-auth/react", () => ({
  SessionProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

afterEach(() => {
  cleanup();
  document.documentElement.className = "";
  localStorage.clear();
});

function Probe() {
  const { theme, setTheme } = useTheme();
  return (
    <button type="button" onClick={() => setTheme("dark")}>
      theme:{theme ?? "none"}
    </button>
  );
}

describe("Providers theme", () => {
  it("defaults to the system theme", () => {
    render(<Providers><Probe /></Providers>);
    expect(screen.getByRole("button").textContent).toBe("theme:system");
  });

  it("puts the dark class on <html> when dark is chosen", () => {
    render(<Providers><Probe /></Providers>);
    act(() => screen.getByRole("button").click());
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(localStorage.getItem("theme")).toBe("dark");
  });
});
```

If jsdom lacks `window.matchMedia`, add to the top of the test file (not to the global setup):

```ts
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false, media: query, onchange: null,
    addListener: () => {}, removeListener: () => {},
    addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false,
  }),
});
```

- [ ] **Step 2: Run it and watch it fail.** `npx vitest --run app/providers.test.tsx`. Expected: FAIL with `theme:none`.

- [ ] **Step 3: Implement.**

`frontend/app/providers.tsx`:

```tsx
"use client";

import { SessionProvider } from "next-auth/react";
import { ThemeProvider } from "next-themes";
import { QueryProvider } from "@/lib/query-client";
import { Toaster } from "@/components/ui/sonner";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <SessionProvider>
        <QueryProvider>
          {children}
          <Toaster
            richColors
            position="top-right"
            closeButton
            duration={4000}
            toastOptions={{ duration: 4000 }}
          />
        </QueryProvider>
      </SessionProvider>
    </ThemeProvider>
  );
}
```

`frontend/app/layout.tsx`: change `<html lang="en">` to `<html lang="en" suppressHydrationWarning>`.

`frontend/components/ui/sonner.tsx`: replace the comment and default with

```tsx
  // Follows the app theme from next-themes ("system" until the user picks one).
  const { theme = "system" } = useTheme()
```

`code-block.tsx` and `mermaid-block.tsx`: delete the line `// No ThemeProvider yet (the app is light-only), so resolvedTheme is always undefined here.`

`globals.css`: replace the four-line comment above `@custom-variant dark` with

```css
/* Dark mode is class-based: next-themes (app/providers.tsx) puts `.dark` on <html>
   from the user's choice, or from the OS when the choice is "System". */
```

`lib/globals-css.test.ts`: rename the test to `"binds dark: utilities to the .dark class next-themes sets"` and change the file's top comment to say the rules restore Tailwind 3 defaults (remove "the app has no ThemeProvider").

- [ ] **Step 4: Run.** `npx vitest --run app/providers.test.tsx lib/globals-css.test.ts components/composer/docs` → PASS. `npx tsc --noEmit` → clean.

- [ ] **Step 5: Commit.**

```bash
git add frontend/app frontend/components/ui/sonner.tsx frontend/components/composer/docs/code-block.tsx frontend/components/composer/docs/mermaid-block.tsx frontend/lib/globals-css.test.ts
git commit -m "feat(theme): add the next-themes provider so the app follows the OS theme

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Navigation data, tuck-ins and the icon rail

**Files:**
- Create: `frontend/components/composer/nav/nav-config.ts`, `frontend/components/composer/nav/nav-config.test.ts`, `frontend/components/composer/nav/use-persisted-flag.ts`, `frontend/components/composer/nav/use-persisted-flag.test.tsx`
- Rewrite: `frontend/components/composer/role-nav.tsx`, `frontend/components/composer/role-nav.test.tsx`

**Interfaces:**
- Produces:
  - `type NavLink = { href: string; label: string; icon: LucideIcon; match?: string; exact?: boolean }`
  - `type NavGroup = { id: "docs" | "admin"; label: string; href: string; icon: LucideIcon; items: NavLink[]; adminOnly?: boolean }`
  - `navFor(role: "admin" | "member"): { entries: NavLink[]; groups: NavGroup[] }`
  - `isActive(pathname: string, href: string): boolean`, `itemMatches(pathname: string, it: NavLink): boolean`
  - `activeHref(pathname: string, links: NavLink[]): string | null` (the longest matching link wins)
  - `usePersistedFlag(key: string, fallback: boolean): [boolean, (v: boolean) => void]` (stores `"1"`/`"0"`)
  - `RoleNav({ userRole, collapsed }: { userRole: "admin" | "member"; collapsed: boolean })`
- Consumed by Task 3 (`RoleNav` with `collapsed`, `usePersistedFlag("composer.nav.collapsed", false)`).

The data (`nav-config.ts`), with icons from `lucide-react`:

```ts
import type { LucideIcon } from "lucide-react";
import {
  BarChart3, BookOpen, History, LayoutDashboard, Play, Shield, Users, Workflow,
  KeyRound, Wrench, ListChecks, FileText, BookMarked, GitBranch, Building2, Server, Code2,
} from "lucide-react";

export type NavLink = { href: string; label: string; icon: LucideIcon; match?: string; exact?: boolean };
export type NavGroup = {
  id: "docs" | "admin"; label: string; href: string; icon: LucideIcon; items: NavLink[]; adminOnly?: boolean;
};

const DOCS: NavGroup = {
  id: "docs", label: "Documents", href: "/docs", icon: BookOpen,
  items: [
    { href: "/docs", label: "Overview", icon: FileText, match: "/docs/overview", exact: true },
    { href: "/docs/manuals/getting-started", label: "User manuals", icon: BookMarked, match: "/docs/manuals" },
    { href: "/docs/flows/steps", label: "Flow definitions", icon: GitBranch, match: "/docs/flows" },
    { href: "/docs/architecture/architecture", label: "Architecture", icon: Building2, match: "/docs/architecture" },
    { href: "/docs/operations/overview", label: "Operations", icon: Server, match: "/docs/operations" },
    { href: "/docs/api/reference", label: "API reference", icon: Code2, match: "/docs/api" },
  ],
};

const ADMIN: NavGroup = {
  id: "admin", label: "Admin", href: "/admin", icon: Shield, adminOnly: true,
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
      { href: insightsHref(role), label: "Insights", icon: BarChart3, match: role === "admin" ? "/designer/insights" : undefined },
    ],
    groups: [DOCS, ...(role === "admin" ? [ADMIN] : [])],
  };
}
```

Rules kept from today's `role-nav.tsx`: `isActive` matches the href or `href + "/"` prefix; `itemMatches` honours `match` and `exact`. `activeHref` returns the href of the longest matching link, so `/designer/insights` lights Insights and not Workflows, and `/runs/history` lights History and not Run. Compute it across **all** entries plus all group items together, so exactly one link is active.

Old admin URLs (`/admin/llm-keys`, `/admin/llm-models`, `/admin/mcp-servers`) are redirects (Task 4), so they never render the nav.

Rendering rules for `RoleNav`:

- Top entries: a `Link` with icon and label. Active style: `border-r-2 border-(--brand-pink) bg-(--brand-pink-alpha) font-semibold text-white`, with `aria-current="page"`. Inactive style: `border-transparent text-white/70 hover:bg-white/8 hover:text-white`.
- A group header row has a `Link` (icon + label → `group.href`) and a separate chevron `button` with `aria-expanded`, `aria-controls={`nav-group-${id}`}` and `aria-label={`${open ? "Collapse" : "Expand"} ${label}`}`.
  - The chevron rotates 90° when open (`transition-transform motion-reduce:transition-none`).
  - Children render in `<div id="nav-group-${id}">` only when open. Animate them with `animate-in fade-in slide-in-from-top-1 motion-reduce:animate-none` (from `tw-animate-css`, already imported).
- Open state: `const inside = group.items.some(it => it.href === active)`, `const [stored, setStored] = usePersistedFlag(`composer.nav.${id}`, false)`, and `open = inside || stored`. Toggling sets `stored` to `!open`. Rule: an inside route always shows the group open, even if the user stored "closed".
- A **closed** group whose child is active shows the pink indicator on its header row.
- Rail mode (`collapsed === true`):
  - Labels are hidden. Each top entry is an icon link wrapped in shadcn `Tooltip` (`side="right"`) and given `aria-label={label}`.
  - Each group is a `DropdownMenu` whose trigger is the group icon button (`aria-label={label}`), with `DropdownMenuContent side="right" align="start"`.
  - The menu lists the group's links as `DropdownMenuItem asChild` + `Link`. The trigger gets the active indicator when a child is active.
  - shadcn's DropdownMenu already handles Enter/Space to open and Escape to close. "Hover or focus" in the spec is met by focus plus click. Do not add hover-open (it fights with pointer users moving to the menu).
  - Wrap the rail in one `TooltipProvider`. Check `components/ui/tooltip.tsx` for its export names.

`usePersistedFlag`: `useState(fallback)` plus `useEffect` that reads `localStorage.getItem(key)` after mount, inside try/catch. Reading after mount avoids a hydration mismatch. The setter writes `"1"`/`"0"` in try/catch and updates the state.

- [ ] **Step 1: Write failing tests.**

`nav/nav-config.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { activeHref, navFor } from "./nav-config";

const all = (role: "admin" | "member") => {
  const n = navFor(role);
  return [...n.entries, ...n.groups.flatMap((g) => g.items)];
};

describe("navFor", () => {
  it("gives members five entries and no Admin group", () => {
    const n = navFor("member");
    expect(n.entries.map((e) => e.label)).toEqual(["Workflows", "Run", "History", "Insights"]);
    expect(n.groups.map((g) => g.label)).toEqual(["Documents"]);
  });
  it("gives admins the Admin group and the admin Insights page", () => {
    const n = navFor("admin");
    expect(n.groups.map((g) => g.label)).toEqual(["Documents", "Admin"]);
    expect(n.entries.find((e) => e.label === "Insights")?.href).toBe("/admin/insights");
  });
  it("does not list API keys in the navigation", () => {
    expect(all("admin").some((l) => l.href === "/runs/api-keys")).toBe(false);
  });
});

describe("activeHref", () => {
  it.each([
    ["/designer", "member", "/designer"],
    ["/designer/abc", "member", "/designer"],
    ["/designer/insights", "member", "/designer/insights"],
    ["/designer/insights/", "member", "/designer/insights"],
    ["/designer/insights", "admin", "/admin/insights"],
    ["/runs", "member", "/runs"],
    ["/runs/wf-1", "member", "/runs"],
    ["/runs/history", "member", "/runs/history"],
    ["/runs/api-keys", "member", "/runs"],
    ["/admin", "admin", "/admin"],
    ["/admin/users", "admin", "/admin/users"],
    ["/admin/models", "admin", "/admin/models"],
    ["/admin/tools", "admin", "/admin/tools"],
    ["/admin/insights", "admin", "/admin/insights"],
    ["/docs", "member", "/docs"],
    ["/docs/overview/x", "member", "/docs"],
    ["/docs/manuals/designer-guide", "member", "/docs/manuals/getting-started"],
    ["/docs/workflows/abc", "member", null],
    ["/runs-archive", "member", null],
  ] as const)("on %s (%s) lights %s", (path, role, expected) => {
    expect(activeHref(path, all(role))).toBe(expected);
  });
});
```

(`/runs/api-keys` lights Run: it is under `/runs` and API keys is no longer a nav link. `/docs/workflows/abc` lights nothing among the links; the Documents group header still lights through `isActive(path, "/docs")`. Assert that in the RoleNav test.)

`nav/use-persisted-flag.test.tsx`:

```tsx
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { usePersistedFlag } from "./use-persisted-flag";

afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

function Probe({ k }: { k: string }) {
  const [v, set] = usePersistedFlag(k, false);
  return <button type="button" onClick={() => set(!v)}>{v ? "on" : "off"}</button>;
}

describe("usePersistedFlag", () => {
  it("reads a stored value after mount", () => {
    localStorage.setItem("k", "1");
    render(<Probe k="k" />);
    expect(screen.getByRole("button").textContent).toBe("on");
  });
  it("writes the new value", () => {
    render(<Probe k="k" />);
    act(() => screen.getByRole("button").click());
    expect(localStorage.getItem("k")).toBe("1");
  });
  it("survives a throwing localStorage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
    render(<Probe k="k" />);
    act(() => screen.getByRole("button").click());
    expect(screen.getByRole("button").textContent).toBe("on");
  });
});
```

`role-nav.test.tsx` (replace the file; keep the `next/navigation` mock pattern):

```tsx
import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RoleNav } from "./role-nav";

const nav = vi.hoisted(() => ({ path: "/" }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));

afterEach(() => { cleanup(); localStorage.clear(); });

function renderAt(path: string, role: "admin" | "member" = "admin", collapsed = false) {
  nav.path = path;
  render(<RoleNav userRole={role} collapsed={collapsed} />);
}
const current = () => screen.getAllByRole("link").filter((l) => l.getAttribute("aria-current") === "page");

describe("RoleNav", () => {
  it("shows members no Admin group and no API keys link", () => {
    renderAt("/runs", "member");
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
    expect(screen.queryByRole("link", { name: /api keys/i })).toBeNull();
  });

  it("marks exactly one link as the current page", () => {
    renderAt("/designer/insights", "member");
    expect(current().map((l) => l.textContent)).toEqual(["Insights"]);
  });

  it("keeps Documents closed by default outside /docs", () => {
    renderAt("/runs");
    expect(screen.getByRole("button", { name: "Expand Documents" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Architecture" })).toBeNull();
  });

  it("opens Documents on a docs route even if stored closed", () => {
    localStorage.setItem("composer.nav.docs", "0");
    renderAt("/docs/architecture/architecture");
    expect(screen.getByRole("link", { name: "Architecture" })).toHaveAttribute("aria-current", "page");
  });

  it("toggles a group with the chevron and remembers it", () => {
    renderAt("/runs");
    act(() => screen.getByRole("button", { name: "Expand Admin" }).click());
    expect(screen.getByRole("link", { name: "Models & keys" })).toBeInTheDocument();
    expect(localStorage.getItem("composer.nav.admin")).toBe("1");
  });

  it("shows the indicator on a group header for a docs page not in the list", () => {
    renderAt("/docs/workflows/abc");
    const header = screen.getByRole("link", { name: "Documents" });
    expect(header.closest("[data-active]")).toHaveAttribute("data-active", "true");
  });

  it("renders the rail with labelled icon links", () => {
    renderAt("/designer", "admin", true);
    const wf = screen.getByRole("link", { name: "Workflows" });
    expect(wf).toHaveAttribute("aria-current", "page");
    expect(within(wf).queryByText("Workflows", { selector: "span:not(.sr-only)" })).toBeNull();
    expect(screen.getByRole("button", { name: "Documents" })).toBeInTheDocument();
  });
});
```

Implementation note for the test above: give the group header row `data-active={String(groupActive)}`, where `groupActive = isActive(pathname, group.href) || group.items.some(it => it.href === active)`. In the rail, render the label as `<span className="sr-only">` so the accessible name holds.

- [ ] **Step 2: Run and watch them fail.** `npx vitest --run components/composer/nav components/composer/role-nav.test.tsx` → FAIL (modules missing).

- [ ] **Step 3: Implement** `nav-config.ts` (data above, plus `isActive`, `itemMatches` moved from today's `role-nav.tsx` and `activeHref`), `use-persisted-flag.ts`, and the new `role-nav.tsx` per the rendering rules.

```ts
export function activeHref(pathname: string, links: NavLink[]): string | null {
  let best: NavLink | null = null;
  for (const l of links) {
    if (itemMatches(pathname, l) && (!best || l.href.length > best.href.length)) best = l;
  }
  return best?.href ?? null;
}
```

- [ ] **Step 4: Run.** Same command → PASS. `npx tsc --noEmit`, `npx eslint components/composer` → clean.

- [ ] **Step 5: Commit** with the message `feat(nav): task-named navigation with Documents and Admin tuck-ins and an icon rail`, plus the co-author line.

---

### Task 3: Pinned shell and account menu

**Files:**
- Modify: `frontend/components/composer/app-shell.tsx`
- Create: `frontend/components/composer/account-menu.tsx`, `frontend/components/composer/account-menu.test.tsx`, `frontend/components/composer/app-shell.test.tsx`
- Modify: `frontend/e2e/auth.spec.ts` (the logout test)

**Interfaces:**
- Consumes: `RoleNav({ userRole, collapsed })`, `usePersistedFlag` (Task 2), `useTheme` (Task 1).
- Produces: `AccountMenu({ email, collapsed }: { email: string | null | undefined; collapsed: boolean })`. The trigger's accessible name is `Account menu`.

Layout (`app-shell.tsx`):

```tsx
<div className="flex h-screen overflow-hidden print:block print:h-auto print:overflow-visible">
  <aside className={cn("bg-brand-gradient flex shrink-0 flex-col transition-[width] motion-reduce:transition-none print:hidden", collapsed ? "w-14" : "w-64")}>
    {/* logo link: full wordmark when expanded, logo only when collapsed */}
    <div className="flex-1 overflow-y-auto py-4"><RoleNav userRole={userRole} collapsed={collapsed} /></div>
    <div className="border-t border-white/10 p-2">
      <AccountMenu email={session?.user?.email} collapsed={collapsed} />
      <button type="button" onClick={() => setCollapsed(!collapsed)}
        aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-pressed={collapsed}
        className="mt-1 flex w-full items-center gap-2 rounded px-2 py-1.5 text-xs text-white/60 hover:bg-white/8 hover:text-white">
        {collapsed ? <PanelLeftOpen className="size-4" /> : <><PanelLeftClose className="size-4" /> Collapse</>}
      </button>
    </div>
  </aside>
  <div id="app-content" className="flex min-w-0 flex-1 flex-col overflow-y-auto print:overflow-visible">
    <header className="sticky top-0 z-20 flex items-center border-b bg-background/95 px-6 py-3 backdrop-blur print:hidden">
      <h1 className="text-sm font-semibold">{ROLE_LABELS[role]}</h1>
    </header>
    <main className="flex-1 p-6">{children}</main>
  </div>
</div>
```

`const [collapsed, setCollapsed] = usePersistedFlag("composer.nav.collapsed", false);`

The header no longer shows the email or a Sign out button. Use `cn` from `@/lib/utils`.

Account menu (`account-menu.tsx`), built on `components/ui/dropdown-menu.tsx` (check its exports for `DropdownMenuRadioGroup`, `DropdownMenuRadioItem`, `DropdownMenuLabel`, `DropdownMenuSeparator`):

- Trigger: a button with `aria-label="Account menu"`. It shows a circle holding the email's first letter (uppercase), plus the truncated email when not collapsed.
- `DropdownMenuContent side="top" align="start"` (`side="right"` when collapsed) contains:
  - a label with the full email;
  - `API keys` → `/runs/api-keys`;
  - `Change password` → `/change-password`;
  - a separator, then the label "Theme";
  - `DropdownMenuRadioGroup value={theme ?? "system"} onValueChange={setTheme}`, with items `light` "Light" (Sun icon), `dark` "Dark" (Moon icon) and `system` "System" (Monitor icon);
  - a separator, then `Sign out` → `signOut({ callbackUrl: "/login" })`.

- [ ] **Step 1: Write failing tests.**

`account-menu.test.tsx`:

```tsx
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccountMenu } from "./account-menu";

const theme = vi.hoisted(() => ({ value: "system", set: vi.fn() }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: theme.value, setTheme: theme.set }) }));
const auth = vi.hoisted(() => ({ signOut: vi.fn() }));
vi.mock("next-auth/react", () => ({ signOut: auth.signOut }));

afterEach(() => { cleanup(); vi.clearAllMocks(); });

async function open() {
  render(<AccountMenu email="ada@example.com" collapsed={false} />);
  await userEvent.click(screen.getByRole("button", { name: "Account menu" }));
}

describe("AccountMenu", () => {
  it("lists API keys, Change password, the theme choices and Sign out", async () => {
    await open();
    expect(screen.getByRole("menuitem", { name: /api keys/i })).toHaveAttribute("href", "/runs/api-keys");
    expect(screen.getByRole("menuitem", { name: /change password/i })).toHaveAttribute("href", "/change-password");
    expect(screen.getByRole("menuitemradio", { name: /system/i })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("menuitem", { name: /sign out/i })).toBeInTheDocument();
  });

  it("sets the theme when a choice is picked", async () => {
    await open();
    await userEvent.click(screen.getByRole("menuitemradio", { name: /dark/i }));
    expect(theme.set).toHaveBeenCalledWith("dark");
  });

  it("signs out to /login", async () => {
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: /sign out/i }));
    expect(auth.signOut).toHaveBeenCalledWith({ callbackUrl: "/login" });
  });
});
```

If `@testing-library/user-event` is not installed (check `frontend/package.json`), do **not** add it. Open Radix menus with `fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false })` followed by `fireEvent.click`, or with `fireEvent.keyDown(trigger, { key: "Enter" })`, and select with `fireEvent.click(item)`. Check how existing tests open shadcn dropdowns (`grep -rn "menuitem" frontend/components --include=*.test.tsx`) and follow the same approach.

`app-shell.test.tsx`:

```tsx
import { cleanup, render, screen, act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "./app-shell";

vi.mock("next/navigation", () => ({ usePathname: () => "/designer" }));
vi.mock("next-auth/react", () => ({
  useSession: () => ({ data: { user: { email: "ada@example.com" }, role: "member" } }),
  signOut: vi.fn(),
}));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "system", setTheme: vi.fn() }) }));

afterEach(() => { cleanup(); localStorage.clear(); });

describe("AppShell", () => {
  it("has no Sign out or email in the header", () => {
    render(<AppShell role="designer"><p>body</p></AppShell>);
    const header = screen.getByRole("banner");
    expect(header.textContent).not.toMatch(/sign out|ada@example.com/i);
  });

  it("makes the content column the scroll container", () => {
    render(<AppShell role="designer"><p>body</p></AppShell>);
    expect(document.getElementById("app-content")?.className).toContain("overflow-y-auto");
  });

  it("collapses to the rail and remembers it", () => {
    render(<AppShell role="designer"><p>body</p></AppShell>);
    act(() => screen.getByRole("button", { name: "Collapse sidebar" }).click());
    expect(localStorage.getItem("composer.nav.collapsed")).toBe("1");
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run and watch them fail.** `npx vitest --run components/composer/account-menu.test.tsx components/composer/app-shell.test.tsx`.

- [ ] **Step 3: Implement** `account-menu.tsx` and the new `app-shell.tsx`.

- [ ] **Step 4: Check the pages that rely on the window scrolling.** Search for `window.scrollTo`, `window.scrollY`, `scrollIntoView` and `sticky` under `frontend/components` and `frontend/app`:
  - `docs/use-scroll-to-hash.ts` and `docs-toc.tsx` (IntersectionObserver): `scrollIntoView` works in any scroll container. An IntersectionObserver with `root: null` still works, because the content column's children intersect the viewport.
  - `window.scrollTo` / `window.scrollY` / `window` scroll listeners: change them to use `document.getElementById("app-content")` with a `window` fallback. Add a test for each change.
  - `sticky top-0` elements inside the content column now sit under the sticky header. Give them `top-14` (the header is about 49px plus a border) where they were `top-0`/`top-4`. Check with the Task 6 screenshots.

- [ ] **Step 5: Update the e2e logout test** (`frontend/e2e/auth.spec.ts`):

```ts
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: /sign out/i }).click();
```

Replace the two comment lines and the `signOutBtn` lines with these.

- [ ] **Step 6: Run** `npx vitest --run`, `npx tsc --noEmit`, `npx eslint .` → all clean.

- [ ] **Step 7: Commit** with the message `feat(shell): pin the sidebar, move account actions into one menu with a theme switch`, plus the co-author line.

---

### Task 4: Merged admin pages with redirects

**Files:**
- Create: `frontend/components/composer/admin/llm-keys-panel.tsx` (body of today's `app/admin/llm-keys/page.tsx`), `llm-models-panel.tsx` (from `app/admin/llm-models/page.tsx`), `built-in-tools-panel.tsx` (from `app/admin/tools/page.tsx`), `mcp-servers-panel.tsx` (from `app/admin/mcp-servers/page.tsx`)
- Create: `frontend/components/composer/admin/tabbed-page.tsx`, `tabbed-page.test.tsx`
- Create: `frontend/app/admin/models/page.tsx`
- Rewrite: `frontend/app/admin/tools/page.tsx`, `frontend/app/admin/llm-keys/page.tsx`, `frontend/app/admin/llm-models/page.tsx`, `frontend/app/admin/mcp-servers/page.tsx`
- Create: `frontend/app/admin/redirects.test.ts`
- Modify: `frontend/e2e/admin.spec.ts` (URLs only), `frontend/components/composer/mcp-authorize-button.tsx` (comments only)

**Interfaces:**
- Produces:
  - `TabbedPage({ title, description, tabs, defaultTab }: { title: string; description?: string; tabs: { id: string; label: string; content: React.ReactNode }[]; defaultTab: string })`
  - `adminRedirect(target: string, tab: string, searchParams: Record<string, string | string[] | undefined>): string` in `frontend/components/composer/admin/redirect-target.ts`

Moving rules:
- Each panel is the old page component renamed (`export function LlmKeysPanel()` and so on), with `"use client"` and the same body. The only changes:
  - Each panel's own `<h2>` title becomes an `<h3 className="text-lg font-semibold">`, because the merged page has one `h2`.
  - `llm-models-panel.tsx` links to `/admin/models?tab=keys` (was `/admin/llm-keys`), using `next/link`.
  - `built-in-tools-panel.tsx` links to `/admin/tools?tab=mcp` (was `/admin/mcp-servers`), using `next/link`. Its copy "Admin → LLM keys" becomes "Admin → Models & keys".
  - `mcp-servers-panel.tsx`'s scrub becomes `router.replace("/admin/tools?tab=mcp")`.
- `TabbedPage` is a client component. It reads `useSearchParams().get("tab")`, falls back to `defaultTab` when the value is missing or unknown, and on change calls `router.replace(`${pathname}?tab=${id}`, { scroll: false })`. It renders the shadcn `Tabs` with `value` controlled from the URL, so the back button and shared links work.
- `/admin/models/page.tsx`: `TabbedPage` with title "Models & keys", tabs `models` "Models" → `<LlmModelsPanel/>` and `keys` "API keys" → `<LlmKeysPanel/>`, default `models`. Wrap it in `<Suspense>`, because `useSearchParams` needs it in Next 16.
- `/admin/tools/page.tsx`: title "Tools & MCP", tabs `builtin` "Built-in tools" and `mcp` "MCP servers", default `builtin`, wrapped in `<Suspense>`.
- Redirect pages are server components:

```tsx
import { redirect } from "next/navigation";
import { adminRedirect } from "@/components/composer/admin/redirect-target";

export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  redirect(adminRedirect("/admin/tools", "mcp", await searchParams));
}
```

The targets: `llm-keys` → (`/admin/models`, `keys`); `llm-models` → (`/admin/models`, `models`); `mcp-servers` → (`/admin/tools`, `mcp`).

`adminRedirect` builds `URLSearchParams` with `tab` first, then every incoming key except `tab` (array values appended in order), and returns `${target}?${params}`.

- [ ] **Step 1: Write failing tests.**

`admin/redirect-target.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { adminRedirect } from "./redirect-target";

describe("adminRedirect", () => {
  it("keeps the MCP OAuth query", () => {
    expect(adminRedirect("/admin/tools", "mcp", { oauth: "error", detail: "resource mismatch" }))
      .toBe("/admin/tools?tab=mcp&oauth=error&detail=resource+mismatch");
  });
  it("adds only the tab when there is no query", () => {
    expect(adminRedirect("/admin/models", "keys", {})).toBe("/admin/models?tab=keys");
  });
  it("ignores an incoming tab and keeps repeated keys", () => {
    expect(adminRedirect("/admin/models", "models", { tab: "x", a: ["1", "2"] }))
      .toBe("/admin/models?tab=models&a=1&a=2");
  });
});
```

`admin/tabbed-page.test.tsx`:

```tsx
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TabbedPage } from "./tabbed-page";

const nav = vi.hoisted(() => ({ tab: null as string | null, replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.tab ? `tab=${nav.tab}` : ""),
  usePathname: () => "/admin/tools",
  useRouter: () => ({ replace: nav.replace }),
}));
afterEach(() => { cleanup(); vi.clearAllMocks(); nav.tab = null; });

const tabs = [
  { id: "builtin", label: "Built-in tools", content: <p>builtin body</p> },
  { id: "mcp", label: "MCP servers", content: <p>mcp body</p> },
];

describe("TabbedPage", () => {
  it("shows the tab named in ?tab=", () => {
    nav.tab = "mcp";
    render(<TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />);
    expect(screen.getByRole("tab", { name: "MCP servers" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("mcp body")).toBeInTheDocument();
  });
  it("falls back to the default for an unknown tab", () => {
    nav.tab = "nope";
    render(<TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />);
    expect(screen.getByText("builtin body")).toBeInTheDocument();
  });
  it("writes the chosen tab to the URL", () => {
    render(<TabbedPage title="Tools & MCP" tabs={tabs} defaultTab="builtin" />);
    fireEvent.mouseDown(screen.getByRole("tab", { name: "MCP servers" }));
    fireEvent.click(screen.getByRole("tab", { name: "MCP servers" }));
    expect(nav.replace).toHaveBeenCalledWith("/admin/tools?tab=mcp", { scroll: false });
  });
});
```

(Check how `components/ui/tabs.tsx` activates tabs: Radix tabs activate on `mouseDown`, base-ui on `click`. Keep whichever event works and delete the other line.)

- [ ] **Step 2: Run and watch them fail.**
- [ ] **Step 3: Implement**: move the bodies with `git mv` so history follows (`git mv frontend/app/admin/llm-keys/page.tsx frontend/components/composer/admin/llm-keys-panel.tsx`, and the same for the others), then edit them, then write the new pages and redirects.
- [ ] **Step 4: Update `e2e/admin.spec.ts`:** visit `/admin/tools?tab=mcp` where it visited `/admin/mcp-servers`, and update its header comment. Update the comments in `mcp-authorize-button.tsx` to say the callback lands on `/admin/mcp-servers`, which redirects to the MCP tab of `/admin/tools`.
- [ ] **Step 5: Run** `npx vitest --run`, `npx tsc --noEmit`, `npx eslint .`, `npx next build` (the build checks the route typing of the redirect pages) → clean.
- [ ] **Step 6: Commit** with the message `feat(admin): merge keys+models and tools+MCP into tabbed pages; old URLs redirect`, plus the co-author line.

---

### Task 5: Dark palette, contrast guard and surfaces

**Files:**
- Create: `frontend/lib/contrast.ts`, `frontend/lib/theme-contrast.test.ts`
- Modify: `frontend/app/globals.css`, `frontend/components/composer/canvas/workflow-canvas.tsx`, `frontend/components/composer/docs/workflow-graph.tsx`, `frontend/components/composer/builder-chat/builder-panel.tsx`, `frontend/components/composer/canvas/node-panels/guardrails.tsx`, `frontend/components/composer/published-endpoint.tsx`, `frontend/components/composer/bar-chart.tsx` callers, and every file the colour sweep (Step 5) finds.

**Interfaces:**
- Produces:
  - `contrastRatio(fg: string, bg: string): number` (hex `#rrggbb` only)
  - `parseTokens(css: string, selector: ":root" | ".dark"): Record<string, string>` (in the test file)
  - new CSS tokens `--heading`, `--canvas-bg`, `--canvas-dot`, `--canvas-edge`, `--canvas-edge-active`, `--success`, `--success-foreground`, `--success-muted`, `--warning`, `--warning-foreground`, `--warning-muted`, each in both `:root` and `.dark`, exposed as Tailwind colours `--color-success` and so on in `@theme`.

Token changes:
- **Light** (`:root`):
  - `--muted-foreground` becomes `#6b6a7b` (was `#9ca3bf`, 2.3:1 on `#f3f3f5`; the new value must reach ≥ 4.5:1 on `--background`, `--card` and `--muted`, and the test proves it);
  - `--heading: #2e1869`.
- **Dark** (`.dark`):
  - `--background: #120c1f`, `--foreground: #ecebf2`;
  - `--card: #1c1430`, `--popover: #1f1736`;
  - `--muted: #251c3d`, `--muted-foreground: #a9a6bd`;
  - `--accent: #2c2150`, `--accent-foreground: #ecebf2`;
  - `--secondary: #2c2150`;
  - `--primary: #c04fb5` (white text on it must reach ≥ 4.5:1; adjust darker until the test passes);
  - `--border: #34294f`, `--input: #3d3159`;
  - `--ring: #d36bc8`;
  - `--heading: #e4dcff`;
  - charts: `--chart-1: #c4b5fd`, `--chart-2: #f0abfc`, `--chart-3: #67e8f9`, `--chart-4: #fcd34d`, `--chart-5: #86efac`;
  - sidebar tokens: `--sidebar: #1a0f3d`.
- The deeper dark-mode sidebar gradient:

```css
.dark .bg-brand-gradient { background: linear-gradient(180deg, #1a0f3d, #221a52); }
```

- The heading rule `h1, h2, h3, h4 { color: var(--brand-deep) }` becomes `color: var(--heading)`. In dark mode the old rule gives dark purple on a dark page.
- Status tokens:
  - light: `--success: #047857`, `--success-muted: #ecfdf5`, `--warning: #b45309`, `--warning-muted: #fffbeb`;
  - dark: `--success: #6ee7b7`, `--success-muted: #0b2a22`, `--warning: #fcd34d`, `--warning-muted: #2d2209`.
- React Flow:
  - light: `--canvas-bg: var(--background)`, `--canvas-dot: #d7d6de`, `--canvas-edge: var(--brand-purple)`, `--canvas-edge-active: var(--brand-magenta)`;
  - dark: `--canvas-dot: #3a3054`, `--canvas-edge: #a78bfa`, `--canvas-edge-active: #f0abfc`.
  - Change `.react-flow__edge-path` and related rules to use these variables.
  - Add `.dark .react-flow__controls-button { background: var(--card); color: var(--foreground); border-bottom-color: var(--border); } .dark .react-flow__controls-button svg { fill: currentColor; }`, `.dark .react-flow__minimap { background: var(--card); }`, and `.react-flow__edge-textbg { fill: var(--card); } .react-flow__edge-text { fill: var(--foreground); }`.
  - `<Background color="#d7d6de">` becomes `color="var(--canvas-dot)"` in `workflow-canvas.tsx`, and the same in `workflow-graph.tsx` (add the prop there).
- Print: add

```css
@media print {
  .dark { color-scheme: light; }
  .dark, .dark body { --background: #ffffff; --foreground: #3f3e46; --card: #ffffff; --muted-foreground: #6b6a7b; --heading: #2e1869; --border: #d7d6de; }
}
```

Also add `color-scheme: light` to `:root` and `color-scheme: dark` to `.dark`, so native form controls and scrollbars follow the theme.

- [ ] **Step 1: Write the failing contrast test** (`frontend/lib/theme-contrast.test.ts`):

```ts
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";

const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");

function parseTokens(selector: ":root" | ".dark"): Record<string, string> {
  const out: Record<string, string> = {};
  const re = selector === ":root" ? /(?:^|\n)\s*:root\s*\{([^}]*)\}/g : /(?:^|\n)\s*\.dark\s*\{([^}]*)\}/g;
  for (const block of css.matchAll(re)) {
    for (const m of block[1].matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) out[m[1]] = m[2];
  }
  return out;
}

const BODY: [string, string][] = [
  ["foreground", "background"], ["foreground", "card"], ["card-foreground", "card"],
  ["popover-foreground", "popover"], ["muted-foreground", "background"], ["muted-foreground", "card"],
  ["muted-foreground", "muted"], ["accent-foreground", "accent"], ["secondary-foreground", "secondary"],
  ["primary-foreground", "primary"], ["heading", "background"], ["heading", "card"],
  ["success", "success-muted"], ["warning", "warning-muted"], ["success", "card"], ["warning", "card"],
];
const UI: [string, string][] = [["ring", "background"], ["canvas-edge", "background"]];

describe.each([":root", ".dark"] as const)("%s token contrast", (sel) => {
  const t = { ...parseTokens(":root"), ...(sel === ".dark" ? parseTokens(".dark") : {}) };
  it.each(BODY)("%s on %s is at least 4.5:1", (fg, bg) => {
    expect(t[fg], `--${fg} must be a hex token`).toMatch(/^#/);
    expect(t[bg], `--${bg} must be a hex token`).toMatch(/^#/);
    expect(contrastRatio(t[fg], t[bg])).toBeGreaterThanOrEqual(4.5);
  });
  it.each(UI)("%s on %s is at least 3:1", (fg, bg) => {
    expect(contrastRatio(t[fg], t[bg])).toBeGreaterThanOrEqual(3);
  });
});
```

This test needs every token in these pairs written as a literal `#rrggbb` hex in `:root` / `.dark`. Where today's value is `var(...)`, `rgba` or `oklch` (for example `--canvas-bg: var(--background)` or `--canvas-edge: var(--brand-purple)`), write the hex literal instead (`#35297f` and so on) for the tokens listed in `BODY`/`UI`.

`frontend/lib/contrast.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";
describe("contrastRatio", () => {
  it("is 21 for black on white", () => expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 1));
  it("is 1 for equal colours", () => expect(contrastRatio("#777777", "#777777")).toBe(1));
  it("matches a known pair", () => expect(contrastRatio("#767676", "#ffffff")).toBeCloseTo(4.54, 1));
});
```

- [ ] **Step 2: Run** `npx vitest --run lib/contrast.test.ts lib/theme-contrast.test.ts` → FAIL.

- [ ] **Step 3: Implement** `contrast.ts`:

```ts
function channel(c: number): number {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}
function luminance(hex: string): number {
  const n = parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
}
export function contrastRatio(fg: string, bg: string): number {
  const [a, b] = [luminance(fg), luminance(bg)].sort((x, y) => y - x);
  return (a + 0.05) / (b + 0.05);
}
```

Then make the token changes listed above. Adjust any value the test rejects until every pair passes. Keep each value's hue and nudge only its lightness.

- [ ] **Step 4: Replace the `bg-white` uses:**
  - `builder-panel.tsx:348` → `bg-background text-foreground`;
  - `guardrails.tsx:194,205` → `bg-card`;
  - `workflow-canvas.tsx:228` → `bg-card/95`;
  - `published-endpoint.tsx:90` → `bg-card text-success`.

  Leave `hover:bg-white/20` (a translucent overlay on the violet header) and the sidebar's `bg-white/8` alone.

- [ ] **Step 5: Sweep the fixed palette colours.** Run

```bash
grep -rnE "\b(bg|text|border|fill|stroke)-(slate|gray|zinc|neutral|stone|red|amber|yellow|emerald|green|violet|purple|blue|sky|indigo|rose|pink|orange)-[0-9]{2,3}" frontend/app frontend/components --include=*.tsx | grep -v "\.test\."
```

For each hit that has no `dark:` partner:
- emerald/green status colours → `text-success`, `bg-success-muted` and `border-success/30`;
- amber/yellow → the `warning` equivalents;
- red/rose → `text-destructive` and `bg-destructive/10`;
- decorative violet (the AI builder panel) → add a `dark:` partner one step deeper (for example `bg-violet-50 dark:bg-violet-950/40`, `text-violet-950 dark:text-violet-100`, `border-violet-200 dark:border-violet-800`);
- `text-blue-500` / `text-purple-500` icons → add `dark:text-blue-400` / `dark:text-purple-400`.

Also run `grep -rn "#[0-9a-fA-F]\{6\}" frontend/components frontend/app --include=*.tsx | grep -v test` and replace inline hex colours with tokens where they paint UI. The brand logo SVG may keep its colours. For the Insights charts, give the `BarSeries.className` values in callers (`grep -rn "BarSeries\|series=" frontend/components`) `fill-` classes backed by `--chart-*` tokens (`fill-(--chart-1)` and so on), so both themes read.

- [ ] **Step 6: Run** `npx vitest --run`, `npx tsc --noEmit`, `npx eslint .`, `npx prettier --check .` → clean.

- [ ] **Step 7: Commit** with the message `feat(theme): accessible light and dark palettes with a contrast guard; theme-aware canvas, charts and status colours`, plus the co-author line.

---

### Task 6: End-to-end checks, visual review and docs

**Files:**
- Create: `frontend/e2e/shell.spec.ts`
- Modify: `.github/workflows/ci.yml` (append `e2e/shell.spec.ts` to the "Run smoke specs" command), `docs/decisions.md` (ADR-0043), `docs/getting-started.md`, `docs/designer-guide.md`, `docs/admin-guide.md`, `docs/deferred-backlog.md`, `CHANGELOG.md`, `CLAUDE.md`

- [ ] **Step 1: Write `e2e/shell.spec.ts`** (needs only a fresh member, so it fits the smoke set):

```ts
import { expect, test } from "@playwright/test";
import { cleanupTestUsers, createTestUser } from "./fixtures/test-user";
import { loginAs } from "./fixtures/login";

test.afterEach(async () => { await cleanupTestUsers(); });

test("the sidebar stays in view when the content scrolls", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await page.goto("/docs/architecture/architecture");
  const sidebar = page.locator("aside").first();
  await page.locator("#app-content").evaluate((el) => el.scrollTo(0, el.scrollHeight));
  const box = await sidebar.boundingBox();
  expect(box?.y).toBe(0);
  await expect(page.getByRole("button", { name: "Account menu" })).toBeInViewport();
});

test("Dark survives a reload with no light first paint", async ({ page }) => {
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitemradio", { name: /dark/i }).click();
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);
  await page.reload({ waitUntil: "domcontentloaded" });
  expect(await page.locator("html").getAttribute("class")).toMatch(/\bdark\b/);
});

test("System follows the OS colour scheme", async ({ browser }) => {
  const ctx = await browser.newContext({ colorScheme: "dark" });
  const page = await ctx.newPage();
  const user = await createTestUser();
  await loginAs(page, user.email, user.password);
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);
  await ctx.close();
});
```

Check `loginAs` and `createTestUser` for their exact signatures in `e2e/fixtures` and match them. If the docs page is not long enough to scroll at 1280×720, use `page.setViewportSize({ width: 1280, height: 400 })` first.

- [ ] **Step 2: Run it locally** against the local stack (throwaway Docker Postgres, never `.env`/Neon/production), the same way the CI `e2e-smoke` job does. Then append `e2e/shell.spec.ts` to the smoke command in `.github/workflows/ci.yml`.

- [ ] **Step 3: Visual review.** With the stack running, capture screenshots in light and dark at 1440×900 and 1280×800 of the pages listed in spec §6 "Visual review". Save them to the session scratchpad, not the repo. Look at each screenshot. Fix any unreadable text, white panels in dark mode, sticky offsets, or controls that disappear. Record what was fixed in the commit message.

- [ ] **Step 4: Docs** (in lockstep):
  - ADR-0043 in `docs/decisions.md`: the navigation information architecture (task-named entries, tuck-ins, one Insights, merged admin pages with redirects, the account menu) and the theme model (class-based `next-themes`, system default, per browser, the token contrast guard, print stays light).
  - `docs/getting-started.md`, `docs/designer-guide.md` and `docs/admin-guide.md`: new menu names, the account menu (API keys and Change password moved there), the theme switch, Models & keys and Tools & MCP. Replace every mention of "Admin → LLM keys", "LLM models", "MCP servers" page and "Built-in tools" page (`grep -rn "LLM keys\|LLM models\|MCP servers\|Built-in tools\|API keys" docs/*.md`).
  - `docs/deferred-backlog.md`: mark the "Dark theme" entry resolved.
  - `CHANGELOG.md` under Unreleased.
  - `CLAUDE.md`: a row in "Platform work since the original plan".
  - Edit with the Edit tool only, never a script (encoding).

- [ ] **Step 5: Run everything CI runs for the frontend:** `npx prettier --check .`, `npx eslint .`, `npx tsc --noEmit`, `npx vitest --run`, `npx next build`. The backend is untouched, but run `uv run pytest tests/test_documents*.py -q` with the CI env values, because Documents serves the changed docs.

- [ ] **Step 6: Commit** with the message `test(e2e): sticky sidebar and theme persistence; docs: ADR-0043, guides, changelog`, plus the co-author line.
