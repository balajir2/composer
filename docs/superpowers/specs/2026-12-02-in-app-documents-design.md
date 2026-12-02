# In-app Documents — design

**Date:** 2026-12-02. **Status:** Shipped in PR #68 (merged `41a4d67`, deployed 2026-12-02). **Ships in:** PR #68 (branch `feat/in-app-documents`, merged into `feat/platform-batch-2026-12` before #68 merges).

## Goal

A **Documents** section in the left navigation, available to every signed-in user (designer, end user, admin), that presents Composer's documentation inside the app with a reading experience on par with good product documentation sites: a section tree, full-text search, an on-page table of contents, highlighted code, diagrams, and generated reference pages for steps and workflows.

## Decisions (made by the owner, 2026-12-02)

| Question | Decision |
|---|---|
| Who sees what | Every signed-in user sees every document in the manifest, including architecture and operations. |
| "Flow definitions" | Both: a step reference generated from the node catalog, and a generated page per workflow the user can see. |
| Content source | The repo's `docs/` Markdown, selected by a curated manifest. No in-app editing. |
| Features | Search, reading comfort, diagrams, navigation aids (all four). |
| Delivery | Added to PR #68. |
| Architecture | The backend serves documents (approach A); the frontend renders them. |
| New frontend dependencies | Approved: `react-markdown`, `remark-gfm`, `rehype-slug`, `github-slugger`, `shiki`, `mermaid`, `minisearch`, `cmdk`, `@tailwindcss/typography`. |
| New backend dependencies | None. |

## Why the backend serves documents

The frontend image is built from `frontend/` alone and cannot see `docs/`; the backend image is built from the repo root. Serving from the backend also keeps documents behind authentication rather than in public static assets, lets the step reference come straight from the Python node catalog, and lets per-workflow pages reuse the existing workflow visibility rule.

## 1. Structure and navigation

A **Documents** group is added to `frontend/components/composer/role-nav.tsx` with no role gate, placed between "Run workflows" and "Admin".

| Menu entry | Route | Content |
|---|---|---|
| Overview | `/docs` | Landing page: search, "start here" cards, and the README, overview and product-capabilities pages |
| User manuals | `/docs/manuals/...` | `getting-started.md`, `designer-guide.md`, `admin-guide.md`, `user-training-flow-setup.md` |
| Flow definitions | `/docs/flows` | Step reference (`/docs/flows/steps`, `/docs/flows/steps/[type]`) and workflow pages (`/docs/flows/workflows`, `/docs/flows/workflows/[id]`) |
| Architecture | `/docs/architecture/...` | `architecture.md`, `decisions.md`, `telemetry/signal-catalog.md`, `telemetry/privacy-and-cardinality.md` |
| Operations | `/docs/operations/...` | Every file in `docs/operations/` |
| API reference | `/docs/api/...` | `api-reference.md` |

Not included: audits, backlogs, `superpowers/` specs and plans, `archive/`, `saas/`. They are working records, not documentation. The manifest lists included files explicitly; anything not listed is never served.

Document pages use `/docs/[...slug]`; the slug comes from the manifest, never from a file path.

## 2. Backend

### Manifest

`docs/manifest.json` is the single place that decides what appears:

```json
{
  "sections": [
    {
      "id": "manuals",
      "title": "User manuals",
      "pages": [
        { "slug": "manuals/getting-started", "title": "Getting started", "file": "getting-started.md" }
      ]
    }
  ]
}
```

Order in the file is display order. Slugs are unique; files are relative to `docs/` and must exist (enforced by a test).

### Loading

`src/documents/` (new package):

- `manifest.py`: parse and validate the manifest (Pydantic), resolve each file under `docs/`, refuse any path that leaves `docs/`.
- `content.py`: load every listed file once at startup into an immutable in-memory store: raw Markdown, title, headings (level, text, anchor id computed with the same algorithm as `github-slugger`), plain text for search, previous/next page, last-updated date.
- `links.py`: rewrite relative links between documents (`../architecture.md#joins`) to in-app routes (`/docs/architecture/architecture#joins`); links to files outside the manifest become plain text; external links are left unchanged; images under `docs/` are rewritten to the image endpoint.
- `steps.py`: build the step reference from `src/builder/node_catalog.py` (purpose text) and each node type's Pydantic settings model (field name, type, required, default, description). Fields matched by the catalog's secret pattern are listed as "stored encrypted" with no default shown.
- `workflow_doc.py`: build a workflow page from a stored workflow: header, graph (nodes and edges for a read-only React Flow diagram, with barrier/branch/loop markers from the engine's analysis), inputs, steps in run order with key settings (secrets redacted using the existing workflow redaction), branch targets, validation warnings (`collect_workflow_warnings` / the same warnings the Designer shows), outputs.

The Dockerfile gains `COPY docs/ ./docs/`. Startup fails loudly if the manifest is invalid or a listed file is missing.

### Last-updated dates

Git is not in the image. A CI and deploy step writes `docs/.dates.json` (`{"<file>": "<ISO date of last commit>"}`) from `git log -1 --format=%cI -- <file>` before the backend image is built. When the file is absent (local runs), pages show no date. This is a small edit to `.github/workflows/ci.yml` and `.github/workflows/deploy-gcp.yml`, approved for this feature.

### API (`src/api/documents.py`)

All routes require an authenticated user of any role and are rate limited per user.

| Route | Response |
|---|---|
| `GET /documents` | Navigation tree: sections, pages (slug, title, updated), plus the two generated Flow definitions entries |
| `GET /documents/page/{slug:path}` | `{slug, title, section, markdown, headings, prev, next, updated}`; 404 for unknown slugs |
| `GET /documents/search-index` | `[{slug, title, section, headings, text}]` for every page and step reference entry; `ETag` and `Cache-Control: private, max-age=300` |
| `GET /documents/assets/{name}` | An image listed under `docs/` (allow-listed by extension: png, jpg, svg, webp); 404 otherwise |
| `GET /documents/steps` | Step types grouped by category, each with label and one-line purpose |
| `GET /documents/steps/{type}` | One step's reference: purpose, settings table, inputs/outputs, behaviour notes |
| `GET /documents/workflows` | Workflows this user can see, with the same scope as `GET /workflows?mine=true` for designers and end users (own + assigned) and all workflows for admins |
| `GET /documents/workflows/{id}` | The generated workflow page; 404 when the user cannot see the workflow, matching `GET /workflows/{id}` |

### Safety

- Slugs are looked up in the manifest; no path is ever built from request input.
- Markdown is rendered on the client with raw HTML disabled.
- A unit test scans every manifest file for secret-like strings (API key prefixes, private keys, connection strings with passwords) and fails if any is found.
- Generated workflow pages never include secret values; the redaction used when returning workflows is reused, and a test asserts known secret fields are redacted.

## 3. Frontend

### Routes and layout

`frontend/app/docs/layout.tsx` with three columns on desktop:

- **Left:** section tree (collapsible sections, active page highlighted, `aria-current`).
- **Centre:** breadcrumbs, the page (max width about 72 characters), previous/next cards, last-updated date.
- **Right:** "On this page" table of contents with scroll-spy.

On narrow screens the tree and table of contents move into sheets (the existing shadcn `Sheet`).

`/docs` is covered by the existing sign-in proxy (`frontend/proxy.ts`, called `middleware.ts` before Next.js 16); a test asserts an anonymous visitor is redirected to sign-in.

Pages: `app/docs/page.tsx` (landing), `app/docs/[...slug]/page.tsx` (documents), `app/docs/flows/steps/page.tsx`, `app/docs/flows/steps/[type]/page.tsx`, `app/docs/flows/workflows/page.tsx`, `app/docs/flows/workflows/[id]/page.tsx`.

Data is fetched with TanStack Query, `staleTime` 60 s, through a new `frontend/lib/api/documents.ts` using the generated OpenAPI types.

### Rendering

- `react-markdown` + `remark-gfm`, raw HTML not allowed.
- `rehype-slug` with `github-slugger` so heading ids match the backend's table of contents.
- Each heading gets a hover link anchor that copies the URL.
- Code blocks: `shiki` with light and dark themes following `next-themes`, a language label and a Copy button. Shiki is lazy-loaded.
- Mermaid code blocks render as diagrams; `mermaid` is loaded only on pages that contain one, initialised with `securityLevel: "strict"`. A diagram that fails to render shows its source with a small notice.
- Tables scroll horizontally on small screens.
- `@tailwindcss/typography` (`prose`, `dark:prose-invert`).
- Print stylesheet hides navigation and table of contents.

### Search

- `cmdk` command dialog, opened with Ctrl+K / Cmd+K or `/` anywhere under `/docs`, and from a search box on the landing page.
- `minisearch` index built in the browser from `GET /documents/search-index`, loaded once per session.
- Fields: title (boost 3), headings (boost 2), text; prefix and fuzzy matching (fuzzy 0.2).
- Results show section, title and the matching heading with the match highlighted; Enter navigates to the page and anchor.
- Fully keyboard-operable and labelled for screen readers.

### Flow definitions pages

- **Step index:** cards grouped by category with icon, label and purpose.
- **Step page:** purpose, settings table, inputs/outputs, behaviour notes.
- **Workflow list:** searchable list with status badges.
- **Workflow page:** header with role-appropriate actions (Open in Designer for owners/admins, Run for users who can run it), read-only React Flow diagram (existing `reactflow` dependency, no editing, fit to view, markers for waiting steps, branches and loops), inputs table, steps in run order linking to their step pages, warnings, outputs.

### Errors and empty states

- Unknown page: a not-found view with search and section links.
- Backend unavailable: a retry card; the search index fails independently.
- No visible workflows: explanation, with a link to the Designer for designers or "ask an admin" for end users.

### Accessibility and performance

- Keyboard navigation for tree, table of contents and search; focus moves to the page heading on navigation; WCAG AA contrast in both themes; reduced-motion respected.
- Pages cached for 60 s; the search index uses ETag revalidation; `shiki` and `mermaid` are split into lazy chunks.

## 4. Testing

| Layer | Tests |
|---|---|
| Backend unit | Manifest validation (missing file, duplicate slug, path escape refused); every listed file exists; link rewriting (internal, anchors, unlisted file, external, images); heading and anchor extraction matches `github-slugger` for a fixture set; secret scan over all listed files; step reference fields match each settings model and secret fields are marked; workflow page redacts secrets and orders steps. |
| Backend integration | Every route requires authentication; designer cannot see another designer's private workflow page (404); end user sees only own and assigned workflows; admin sees all; unknown slug and asset return 404. |
| Frontend Vitest | Documents appears in the nav for every role; tree active state; table of contents scroll-spy; code copy; search ranking and keyboard navigation; Mermaid fallback; not-found view; workflow page renders steps and warnings. |
| Playwright | Open Documents, search with Ctrl+K, land on a heading. Added to the CI smoke set if it needs no seeded data beyond a signed-in user. |

## 5. Documentation

- ADR-0041 in `docs/decisions.md`.
- `docs/README.md`: how the in-app Documents section works and that adding a page means adding it to `docs/manifest.json`.
- Guides: a short "Documents" section in `getting-started.md`, `designer-guide.md` and `admin-guide.md`.
- `docs/api-reference.md`: the `/documents` routes.
- CHANGELOG entry under Unreleased.

## Out of scope

- Editing documents in the app.
- Per-role filtering of documents (owner chose everything for everyone).
- Versioned documentation for older releases.
- Server-side search.
