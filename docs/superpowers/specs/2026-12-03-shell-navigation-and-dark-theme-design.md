# App shell: navigation redesign and dark theme — design

**Date:** 2026-12-03. **Status:** Approved design, not yet built. **Branch:** `feat/shell-nav-dark-theme`.

## Goal

Make the left navigation calm, task-oriented and always reachable, and give Composer a real dark theme that follows the user's operating-system setting with a per-user override. Both reshape the app shell, so they ship together and are visually reviewed together in light and dark.

## Decisions (owner, 2026-12-03)

| Question | Decision |
|---|---|
| Scope of the navigation work | Everything: pinned sidebar, task-named items with icons, Documents and Admin tuck-ins, one Insights entry, merged admin pages with redirects, an account menu, and a collapsible icon rail |
| Light or dark | Follow the operating system by default; Light / Dark / System override per user, remembered per browser |
| Theme switch location | In the new account menu at the bottom of the sidebar (originally proposed for the header; moved because the header loses its account controls) |
| Delivery | Navigation and dark theme in one branch and one PR |

## Problems this fixes

1. The sidebar scrolls away with long pages: `AppShell` puts it in the same scrolling document as the content.
2. An admin sees four headings and twenty links, with duplicates: Insights twice, a six-entry Documents list repeated by the in-page docs tree, account actions in both the sidebar footer and the header, and one-time settings (API keys) mixed with daily work.
3. Documents cannot be folded away.
4. The app is light-only: there is no `ThemeProvider`, so the existing `.dark` tokens never apply (ADR-0042 note; deferred-backlog entry "Dark theme").

## 1. Shell layout

- `AppShell` becomes a fixed-height frame: the sidebar is `sticky top-0 h-screen` (or the frame is `h-screen` with the content column as the scroll container). Only the content scrolls. The sidebar scrolls internally only when its own menu is taller than the window.
- The header stays at the top of the content column (`sticky top-0`) and shows the page title. Its duplicate email and Sign out are removed.
- Pages that already use `sticky` inside the content (Documents tree and table of contents, Designer canvas panels) keep working because the content column is the scroll container; verify each.
- Print styles keep hiding the sidebar and header.

## 2. Navigation structure

Items are named by task, each with a lucide icon. Members see five entries, admins six.

| Entry | Route | Notes |
|---|---|---|
| Workflows | `/designer` | Active on `/designer` and `/designer/[id]` |
| Run | `/runs` | Active on `/runs` and `/runs/[workflowId]` |
| History | `/runs/history` | |
| Insights | `/designer/insights` for members, `/admin/insights` for admins | One entry; the admin page keeps its "All workflows" toggle, defaulting as today |
| Documents ▸ | `/docs` | Tuck-in: Overview, User manuals, Flow definitions, Architecture, Operations, API reference |
| Admin ▸ (admins only) | `/admin` | Tuck-in: Dashboard, Users, Models & keys, Tools & MCP, All workflows |

### Tuck-ins (collapsible groups)

- A group header is a button with a chevron (`aria-expanded`, `aria-controls`). Clicking the label navigates to the group's landing page; clicking the chevron only toggles.
- A group opens automatically when the current route is inside it.
- The user's choice is remembered per group in `localStorage` (`composer.nav.<group>`), wrapped in try/catch; the auto-open on an inside route wins over a remembered "closed".
- Collapse and expand are animated with height/opacity, disabled under `prefers-reduced-motion`.

### Active state

- Keep the existing "longer matching sibling wins" rule, extended to the new entries.
- The active item shows the current pink indicator; a collapsed group whose child is active shows the indicator on the group header.

### Collapsible icon rail

- A collapse button at the bottom of the sidebar shrinks it to an icon rail (about `w-14`). Icons show tooltips with their labels; tuck-ins show their children in a flyout menu on hover or focus.
- Remembered in `localStorage` (`composer.nav.collapsed`); default expanded.
- Keyboard: every rail icon is focusable; the flyout opens on Enter/Space and closes on Escape.

## 3. Merged admin pages

| New page | Combines | Old URLs |
|---|---|---|
| `/admin/models` "Models & keys" | `/admin/llm-keys` (tab "API keys") and `/admin/llm-models` (tab "Models") | Old routes redirect to the new page with the matching `?tab=` |
| `/admin/tools` "Tools & MCP" | `/admin/tools` (tab "Built-in tools") and `/admin/mcp-servers` (tab "MCP servers") | `/admin/mcp-servers` redirects to `/admin/tools?tab=mcp`, **preserving its query string**, because the MCP OAuth callback returns to `/admin/mcp-servers` with a status flag (`frontend/components/composer/mcp-authorize-button.tsx`, `app/admin/mcp-servers/page.tsx`) |

- Tabs use the existing shadcn `Tabs`; the active tab is in the URL (`?tab=`), so links and the browser back button work.
- The existing page bodies move into tab panels unchanged (no behaviour change); in-page links between them (for example "LLM keys" from the models page, "MCP servers" from the tools page) switch tabs.
- No backend change: the API routes (`/admin/llm-keys`, `/admin/tools/...`) are untouched.

## 4. Account menu

- The sidebar footer becomes one button showing the user's email (avatar initial plus truncated email) that opens a menu upward:
  - **API keys** (`/runs/api-keys`, moved out of the main navigation);
  - **Change password**;
  - **Theme:** Light / Dark / System radio items, the current one checked;
  - **Sign out**.
- Uses the existing shadcn `DropdownMenu`; fully keyboard-operable.

## 5. Dark theme

### Switching

- `next-themes` `ThemeProvider` in `app/providers.tsx` with `attribute="class"`, `defaultTheme="system"`, `enableSystem`, `disableTransitionOnChange`; `suppressHydrationWarning` on `<html>`.
- Its inline script sets the class before first paint, so there is no light flash for dark users.
- `@custom-variant dark (&:where(.dark, .dark *))` stays; the temporary "light-only" comments in `globals.css`, `code-block.tsx` and `mermaid-block.tsx`, and the `sonner` default of `"light"`, are replaced now that a provider exists.

### Palette

- Review the `.dark` token block against the light tokens: background, foreground, card, popover, muted, accent, border, input, ring, primary, destructive, chart colours. Every text/background pair used for body text meets WCAG AA (4.5:1), large text and UI components 3:1.
- The sidebar keeps its purple identity in dark mode, deepened so it does not glow against a dark page.
- The violet AI panel, status colours (amber warnings, red errors, emerald success) and badges get dark variants that keep their meaning and contrast.

### Areas needing specific work

- The 7 hard-coded `bg-white` uses become tokens.
- The workflow canvas (React Flow v11 has no dark mode): background, dot grid, edges, edge labels, minimap, controls and node cards styled through CSS variables on React Flow classes; the read-only workflow diagram in Documents uses the same styling.
- Insights charts (SVG bar chart) use theme-aware colours.
- Documents: `prose-invert` text, Shiki (`github-dark`) and Mermaid (`dark`) follow `resolvedTheme`.
- Login, register, password pages and dialogs, sheets, dropdowns and toasts.
- Print stays light.

## 6. Testing and verification

- **Vitest:**
  - nav: entries per role, active states (including the new Insights and merged admin pages), tuck-in toggle, auto-open on an inside route, remembered state, a throwing `localStorage` not breaking render, icon-rail collapse and tooltips;
  - account menu: items, theme radio calls `setTheme`;
  - merged admin pages: the tab follows `?tab=`, old routes redirect with the query preserved.
- **Playwright** (added to the CI smoke set if it needs only a fresh user):
  - the sidebar stays in view after scrolling a long page;
  - choosing Dark sets the `dark` class and survives a reload, with no light flash (check the `class` on `<html>` at `domcontentloaded`);
  - `/admin/mcp-servers?status=ok` lands on the MCP tab with the status kept.
- **Visual review:** screenshots of every major page in light and dark at 1440×900 and 1280×800, before and after: sign-in, Workflows, the canvas with the AI panel open and collapsed, Run, History, a run detail, Insights, each admin page and tab, each kind of Documents page, an open dialog, menu and toast, and the sidebar collapsed to the icon rail. Reviewed by eye and checked for contrast on the key pairs.

## 7. Documentation

- ADR-0043 in `docs/decisions.md`: navigation information architecture and the theme model.
- `docs/getting-started.md`, `docs/designer-guide.md`, `docs/admin-guide.md`: the new navigation, the account menu, the theme switch and the merged admin pages.
- `docs/deferred-backlog.md`: resolve the "Dark theme" entry.
- CHANGELOG under Unreleased.
- `CLAUDE.md` platform table row.

## Out of scope

- Per-user theme stored server-side (the choice is per browser).
- A mobile hamburger redesign beyond keeping the existing small-screen behaviour working.
- Any backend or API change.
