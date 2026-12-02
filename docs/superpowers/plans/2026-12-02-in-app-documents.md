# In-app Documents Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Documents section, available to every signed-in user, that presents the repo's documentation in the app. It includes search, a table of contents, highlighted code, diagrams, a generated step reference and generated per-workflow pages.

**Architecture:**
- **Backend:** a new `src/documents/` package loads a curated `docs/manifest.json` and the files it lists once at startup. It also builds the step reference and per-workflow pages on request. `src/api/documents.py` exposes all of it behind sign-in.
- **Frontend:** a new `/docs` area in Next.js renders Markdown with `react-markdown`, highlights code with `shiki`, draws diagrams with `mermaid`, searches with `minisearch` inside a `cmdk` dialog, and draws workflow graphs with the existing `reactflow`.

**Tech stack:**
- **Backend:** FastAPI, Pydantic v2, pytest. No new Python dependencies.
- **Frontend:** Next.js 15 / React 19, TanStack Query, Tailwind with `@tailwindcss/typography`, Vitest + Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-02-in-app-documents-design.md`. Read it before starting any task. This plan argues from it.

## Global Constraints

- Work in the worktree `D:/GitHub/composer/.worktrees/documents`, on branch `feat/in-app-documents`, which is cut from `feat/platform-batch-2026-12`. Never edit `D:/GitHub/composer` itself or any other worktree.
- Never touch `D:/GitHub/open-agent-builder` in any way.
- **Commits:** author `Balaji Rajan <balajirajan@gmail.com>`. Use `git -c user.name="Balaji Rajan" -c user.email=balajirajan@gmail.com commit`. Each message explains *why* and ends with a blank line, then `Co-Authored-By: Claude <model actually used> <noreply@anthropic.com>`. Don't push.
- **Python:** 3.11. Pyright strict must report 0 errors. Run ruff check and `ruff format --check`. `uv` path: `"C:/Users/Balaji Rajan/AppData/Roaming/Python/Python313/Scripts/uv.exe"`. Run `uv sync --all-extras` first.
- **No new Python dependencies.** Edit `pyproject.toml` and `uv.lock` only if a task says so; none does.
- **Approved new frontend dependencies (exactly these):** `react-markdown`, `remark-gfm`, `rehype-slug`, `github-slugger`, `shiki`, `mermaid`, `minisearch`, `cmdk`, `@tailwindcss/typography`. Install them with `npm install` in `frontend/`, at the current stable versions.
- **`.github` edits:** allowed only in Task 3, and only to add the `docs/.dates.json` generation step.
- **Database for integration tests:** only a throwaway Docker Postgres, `docker run -d --name composer-docs-pg -e POSTGRES_USER=composer -e POSTGRES_PASSWORD=composer -e POSTGRES_DB=composer_test -p 55446:5432 postgres:16-alpine`. Use the URL scheme `postgresql://`, set both `DATABASE_URL` and `TEST_DATABASE_URL`, then run `alembic upgrade head`. Remove the container when done. Never use `.env`, Neon or production.
- **Processes:** never kill processes you didn't start. No `taskkill /IM`.
- **Markdown:** never allow raw HTML in rendered Markdown. Never build a file path from request input. Never return secret values.
- **Docs in lockstep:** update any doc the change affects.
- **Frontend format:** run `npx prettier --write` on the files you change. Line endings are CRLF on this Windows checkout, so use `npx prettier --check <files> --end-of-line auto`.

---

## File map

**Backend (new):**
- `docs/manifest.json`: sections and pages.
- `src/documents/__init__.py`
- `src/documents/manifest.py`: the `Manifest`, `ManifestSection` and `ManifestPage` models, and `load_manifest(docs_root)`.
- `src/documents/markdown.py`: `slugify_heading`, `Slugger`, `extract_headings`, `plain_text`, `first_heading`.
- `src/documents/links.py`: `rewrite_links(markdown, source_file, file_to_slug)`.
- `src/documents/content.py`: `DocumentStore`, `DocumentPage`, `build_store(docs_root)`, `get_store()`.
- `src/documents/steps.py`: `StepSummary`, `StepReference`, `list_steps()`, `get_step(type)`.
- `src/documents/workflow_doc.py`: `WorkflowDoc`, `build_workflow_doc(read)`.
- `src/documents/models.py`: the API response models.
- `src/api/documents.py`: the router.
- `tests/unit/documents/test_manifest.py`, `test_markdown.py`, `test_links.py`, `test_content.py`, `test_steps.py`, `test_workflow_doc.py`, `test_docs_secret_scan.py`
- `tests/unit/api/test_documents_routes.py`
- `tests/integration/documents/test_documents_access.py`

**Backend (modified):**
- `src/api/workflows.py`: extract `load_viewable_workflow(...)` and the public `list_viewable_workflows(...)`.
- `src/main.py`: register the router and preload the store in the lifespan.
- `src/config.py`: `rate_limit_documents_per_minute: int = 120`.
- `docs/operations/configuration-reference.md`
- `Dockerfile`: `COPY docs/ ./docs/`.
- `.github/workflows/ci.yml` and `.github/workflows/deploy-gcp.yml`: generate `docs/.dates.json`.
- `.gitignore`: `docs/.dates.json`.

**Frontend (new):**
- `frontend/lib/api/documents.ts`
- `frontend/app/docs/layout.tsx`, `page.tsx`, `[...slug]/page.tsx`, `not-found.tsx`
- `frontend/app/docs/flows/steps/page.tsx`, `steps/[type]/page.tsx`, `workflows/page.tsx`, `workflows/[id]/page.tsx`
- `frontend/components/composer/docs/`:
  - `docs-shell.tsx`: three columns plus mobile sheets
  - `docs-tree.tsx`
  - `docs-toc.tsx`: scroll-spy
  - `markdown-view.tsx`
  - `code-block.tsx`: shiki and the Copy button
  - `mermaid-block.tsx`
  - `doc-image.tsx`: authenticated fetch to a blob URL
  - `docs-search.tsx`: cmdk and minisearch
  - `doc-pager.tsx`: previous/next
  - `breadcrumbs.tsx`
  - `step-reference.tsx`
  - `workflow-doc-view.tsx`
  - `workflow-graph.tsx`: read-only React Flow
  - `use-docs-search-index.ts`
  - a test file for each component
- `frontend/e2e/docs.spec.ts`

**Frontend (modified):**
- `frontend/components/composer/role-nav.tsx` and its test
- `frontend/components/composer/app-shell.tsx`: role `"docs"`
- `frontend/tailwind.config.*`: the typography plugin
- `frontend/lib/api/generated/schema.ts`: regenerated
- `frontend/package.json` and `frontend/package-lock.json`

**Docs:**
- `docs/decisions.md`: ADR-0041
- `docs/README.md`
- `docs/getting-started.md`, `docs/designer-guide.md`, `docs/admin-guide.md`
- `docs/api-reference.md`
- `CHANGELOG.md`
- `docs/architecture.md`: mentions `src/documents/`

---

### Task 1: Manifest, Markdown helpers, link rewriting and the document store

**Files:**
- Create: `docs/manifest.json`, `src/documents/__init__.py`, `src/documents/manifest.py`, `src/documents/markdown.py`, `src/documents/links.py`, `src/documents/content.py`
- Test: `tests/unit/documents/test_manifest.py`, `test_markdown.py`, `test_links.py`, `test_content.py`, `test_docs_secret_scan.py` (plus `tests/unit/documents/__init__.py` if the tests tree uses package inits; check `tests/unit/insights/`)

**Interfaces:**
- Produces:
  - `load_manifest(docs_root: Path) -> Manifest`
  - `Manifest.sections: list[ManifestSection]`
  - `ManifestSection(id: str, title: str, pages: list[ManifestPage])`
  - `ManifestPage(slug: str, title: str, file: str)`
  - `slugify_heading(text: str) -> str`
  - `class Slugger: slug(text) -> str` (adds `-1`, `-2` to duplicates)
  - `Heading(level: int, text: str, id: str)` as a frozen dataclass
  - `extract_headings(markdown: str) -> list[Heading]`
  - `plain_text(markdown: str) -> str`
  - `rewrite_links(markdown: str, source_file: str, file_to_slug: Mapping[str, str]) -> str`
  - `DocumentPage(slug, title, section_id, section_title, file, markdown, headings, text, prev: PageRef | None, next: PageRef | None, updated: str | None)`
  - `PageRef(slug, title)`
  - `DocumentStore(sections, pages: dict[str, DocumentPage], assets: dict[str, Path])`
  - `build_store(docs_root: Path) -> DocumentStore`
  - `get_store() -> DocumentStore`: cached and process-wide; the root is `Path(__file__).resolve().parents[2] / "docs"`, overridable by the `COMPOSER_DOCS_ROOT` env var for tests.

- [ ] **Step 1: Write `docs/manifest.json`.** Use exactly these sections, in this order, with real files that exist (check with `ls`).

```json
{
  "sections": [
    {"id": "overview", "title": "Overview", "pages": [
      {"slug": "overview/readme", "title": "Composer", "file": "README.md"},
      {"slug": "overview/overview", "title": "Product overview", "file": "overview.md"},
      {"slug": "overview/capabilities", "title": "Product capabilities", "file": "product-capabilities.md"}
    ]},
    {"id": "manuals", "title": "User manuals", "pages": [
      {"slug": "manuals/getting-started", "title": "Getting started", "file": "getting-started.md"},
      {"slug": "manuals/designer-guide", "title": "Designer guide", "file": "designer-guide.md"},
      {"slug": "manuals/admin-guide", "title": "Admin guide", "file": "admin-guide.md"},
      {"slug": "manuals/user-training-flow", "title": "Setting up a user training flow", "file": "user-training-flow-setup.md"}
    ]},
    {"id": "architecture", "title": "Architecture", "pages": [
      {"slug": "architecture/architecture", "title": "Architecture", "file": "architecture.md"},
      {"slug": "architecture/decisions", "title": "Decision records", "file": "decisions.md"},
      {"slug": "architecture/signal-catalog", "title": "Log signals", "file": "telemetry/signal-catalog.md"},
      {"slug": "architecture/privacy", "title": "Privacy and cardinality", "file": "telemetry/privacy-and-cardinality.md"}
    ]},
    {"id": "operations", "title": "Operations", "pages": [
      {"slug": "operations/overview", "title": "Operations overview", "file": "operations.md"}
    ]},
    {"id": "api", "title": "API reference", "pages": [
      {"slug": "api/reference", "title": "API reference", "file": "api-reference.md"}
    ]}
  ]
}
```

Add every file in `docs/operations/` to the operations section, in alphabetical order. Use the slug `operations/<stem>` and take the title from the file's first `# ` heading. Note that `docs/README.md` is the docs index, while the repo-root README sits outside `docs/`. Use `docs/README.md`.

- [ ] **Step 2: Write the failing tests for `markdown.py`.**

```python
# tests/unit/documents/test_markdown.py
from src.documents.markdown import Slugger, extract_headings, plain_text, slugify_heading


def test_slugify_matches_github_slugger() -> None:
    # Expected values are what github-slugger 2.x produces (the frontend uses it).
    assert slugify_heading("Hello World") == "hello-world"
    assert slugify_heading("ADR-0040: Every step waits") == "adr-0040-every-step-waits"
    assert slugify_heading("Café déjà vu") == "café-déjà-vu"
    assert slugify_heading("🟢 P1-2 — Durable workers (RESOLVED)") == "-p1-2--durable-workers-resolved"
    assert slugify_heading("a_b  c") == "a_b--c"


def test_slugger_numbers_duplicates() -> None:
    s = Slugger()
    assert [s.slug("Usage"), s.slug("Usage"), s.slug("Usage")] == ["usage", "usage-1", "usage-2"]


def test_extract_headings_skips_code_fences_and_strips_inline_markup() -> None:
    md = "# Title\n\n```bash\n# not a heading\n```\n\n## The `while` [loop](x.md)\n### **Bold** step\n"
    hs = extract_headings(md)
    assert [(h.level, h.text, h.id) for h in hs] == [
        (1, "Title", "title"),
        (2, "The while loop", "the-while-loop"),
        (3, "Bold step", "bold-step"),
    ]


def test_plain_text_drops_markup_keeps_words() -> None:
    md = "# T\n\nSee [the guide](a.md) and `code`.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    text = plain_text(md)
    assert "the guide" in text and "code" in text and "](" not in text and "|" not in text
```

- [ ] **Step 3: Run them and confirm they fail.** Run `uv run pytest tests/unit/documents/test_markdown.py -q`. Expected: an ImportError.

- [ ] **Step 4: Implement `src/documents/markdown.py`.**

```python
"""Small Markdown helpers: headings, anchors and plain text, with no Markdown library.

Anchor ids must equal what the frontend's rehype-slug (github-slugger) produces, so a
table-of-contents link built here lands on the rendered heading.
"""

import re
import unicodedata
from dataclasses import dataclass

_FENCE = re.compile(r"^\s*(```|~~~)")
_ATX = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_INLINE = re.compile(r"[`*_~]")
_HTML = re.compile(r"<[^>]+>")


def _inline_text(s: str) -> str:
    s = _LINK.sub(r"\1", s)
    s = _HTML.sub("", s)
    return _INLINE.sub("", s).strip()


def slugify_heading(text: str) -> str:
    """github-slugger: lowercase; keep letters, marks, numbers, connector punctuation,
    hyphens and spaces; every space becomes a hyphen."""
    out: list[str] = []
    for ch in text.lower():
        cat = unicodedata.category(ch)
        if ch == " ":
            out.append("-")
        elif ch == "-" or cat[0] in ("L", "M", "N") or cat == "Pc":
            out.append(ch)
    return "".join(out)


class Slugger:
    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def slug(self, text: str) -> str:
        base = slugify_heading(text)
        if base not in self._seen:
            self._seen[base] = 0
            return base
        self._seen[base] += 1
        candidate = f"{base}-{self._seen[base]}"
        while candidate in self._seen:
            self._seen[base] += 1
            candidate = f"{base}-{self._seen[base]}"
        self._seen[candidate] = 0
        return candidate


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    id: str


def _lines_outside_fences(markdown: str) -> list[str]:
    lines: list[str] = []
    in_fence = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return lines


def extract_headings(markdown: str) -> list[Heading]:
    slugger = Slugger()
    headings: list[Heading] = []
    for line in _lines_outside_fences(markdown):
        m = _ATX.match(line)
        if m:
            text = _inline_text(m.group(2))
            headings.append(Heading(len(m.group(1)), text, slugger.slug(text)))
    return headings


def first_heading(markdown: str) -> str | None:
    hs = extract_headings(markdown)
    return hs[0].text if hs else None


def plain_text(markdown: str) -> str:
    words: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if _FENCE.match(stripped) or re.fullmatch(r"\|?[\s:|-]+\|?", stripped or "x"):
            continue
        stripped = re.sub(r"^#{1,6}\s+|^[>*+-]\s+|^\d+\.\s+", "", stripped)
        stripped = _inline_text(stripped).replace("|", " ")
        if stripped:
            words.append(stripped)
    return re.sub(r"\s+", " ", " ".join(words)).strip()
```

If a slug assertion fails, fix `slugify_heading` until it matches github-slugger's documented behaviour. Don't change the test expectations: they are github-slugger's real output.

- [ ] **Step 5: Run the tests and confirm they pass.**

- [ ] **Step 6: Write the failing tests for `manifest.py`.**
  - A valid manifest loads.
  - A duplicate slug raises `ValueError`.
  - A missing file raises `ValueError` naming the file.
  - A file escaping the docs root (`"../pyproject.toml"`, or an absolute path) raises `ValueError`.
  - A slug that isn't lowercase `[a-z0-9-]+(/[a-z0-9-]+)*` raises.
  - The real `docs/manifest.json` loads without error.

  Use `tmp_path` for the bad cases.

- [ ] **Step 7: Implement `manifest.py`.**
  - Pydantic models: `ManifestPage` (slug with a pattern validator, title, file), `ManifestSection` (id, title, pages), and `Manifest` (sections).
  - `load_manifest(docs_root)`:
    - reads `docs_root / "manifest.json"` with `json.loads`;
    - validates it;
    - checks slugs are unique;
    - resolves each file with `(docs_root / file).resolve()`, requires `is_relative_to(docs_root.resolve())` and `is_file()`, and raises `ValueError` otherwise.

  Run the tests until they pass.

- [ ] **Step 8: Write the failing tests for `links.py`.**

```python
from src.documents.links import rewrite_links

MAP = {"architecture.md": "architecture/architecture", "operations/scaling.md": "operations/scaling"}


def test_internal_link_with_anchor_becomes_app_route() -> None:
    out = rewrite_links("See [arch](architecture.md#joins).", "designer-guide.md", MAP)
    assert out == "See [arch](/docs/architecture/architecture#joins)."


def test_relative_link_from_subfolder_resolves() -> None:
    out = rewrite_links("[a](../architecture.md)", "operations/scaling.md", MAP)
    assert out == "[a](/docs/architecture/architecture)"


def test_link_to_unlisted_file_becomes_plain_text() -> None:
    assert rewrite_links("[spec](superpowers/specs/x.md)", "README.md", MAP) == "spec"


def test_external_and_anchor_only_links_unchanged() -> None:
    md = "[g](https://example.com) and [here](#usage)"
    assert rewrite_links(md, "README.md", MAP) == md


def test_links_inside_code_are_untouched() -> None:
    md = "```\n[x](architecture.md)\n```\n`[y](architecture.md)`"
    assert rewrite_links(md, "README.md", MAP) == md


def test_image_under_docs_points_at_asset_route() -> None:
    out = rewrite_links("![logo](FlowComposerLogo.png)", "README.md", MAP)
    assert out == "![logo](/documents/assets/FlowComposerLogo.png)"
```

- [ ] **Step 9: Implement `links.py`.**
  - Walk the lines, tracking fences. Inside a line, skip spans between backticks.
  - Match `(!?)\[([^\]]*)\]\(([^)\s]+)(\s+"[^"]*")?\)`.
  - **Unchanged:** targets starting with `http:`, `https:`, `mailto:` or `#`.
  - **Images:** `!` plus a relative path ending in `.png`, `.jpg`, `.jpeg`, `.svg` or `.webp` that resolves inside `docs/` becomes `/documents/assets/<posix path relative to docs>`. Otherwise use the alt text.
  - **Other links:** split the target at `#`, resolve it with `posixpath.normpath(posixpath.join(posixpath.dirname(source_file), path))`, then:
    - if it's in the map, return `[text](/docs/<slug>#anchor)`;
    - else if it ends in `.md` or points into the repo, return just `text`.

  Run the tests until they pass.

- [ ] **Step 10: Write the failing tests for `content.py`.** Use a `tmp_path` docs root with a manifest of 2 sections and 3 pages (one links to another; one has duplicate headings; plus a `.dates.json`). Assert:
  - the page order across sections gives correct `prev`/`next` (the first page's `prev` is `None`);
  - `title` comes from the manifest;
  - `headings` comes from `extract_headings` applied to the **rewritten** Markdown;
  - `updated` is read from `.dates.json` keyed by file, and is `None` when the file or key is absent;
  - `text` is `plain_text`;
  - `assets` contains `.png`/`.jpg`/`.jpeg`/`.svg`/`.webp` files under the root, keyed by their posix relative path;
  - `build_store` on the real `docs/` succeeds and every page has at least one heading.

- [ ] **Step 11: Implement `content.py`.**
  - Frozen dataclasses `PageRef`, `DocumentPage` and `DocumentStore`.
  - `build_store(docs_root)`: load the manifest, build `file_to_slug`, read each file as UTF-8, `rewrite_links`, and compute headings, text and dates. `prev`/`next` follow the flattened manifest order.
  - `get_store()`: `functools.cache`, with the root from `os.environ.get("COMPOSER_DOCS_ROOT")` or the repo `docs/`.

  Run the tests until they pass.

- [ ] **Step 12: The secret-scan test.**

```python
# tests/unit/documents/test_docs_secret_scan.py
import re

from src.documents.content import get_store

_PATTERNS = {
    "anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "openai key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "google api key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "aws key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "db url with password": re.compile(r"postgres(?:ql)?://[^:\s/]+:(?!\*|<|\$\{|password@)[^@\s]{6,}@[^\s]*neon\.tech"),
}


def test_no_listed_document_contains_a_secret() -> None:
    hits = [
        f"{p.file}: {name}"
        for p in get_store().pages.values()
        for name, rx in _PATTERNS.items()
        if rx.search(p.markdown)
    ]
    assert hits == []
```

Run it. If it finds something real, stop and report; don't edit the pattern to pass.

- [ ] **Step 13: Run the checks.** ruff check, `ruff format --check`, `pyright src tests` and `pytest tests/unit/documents -q`. All must pass.

- [ ] **Step 14: Commit.** `feat(documents): manifest, Markdown helpers and the in-memory document store`.

---

### Task 2: Step reference and workflow pages (backend builders)

**Files:**
- Create: `src/documents/steps.py`, `src/documents/workflow_doc.py`
- Modify: `src/api/workflows.py` (extract the reusable visibility helpers, no behaviour change)
- Test: `tests/unit/documents/test_steps.py`, `test_workflow_doc.py`, plus the existing workflow route tests, which must stay green

**Interfaces:**
- Consumes:
  - `NODE_PURPOSES` and `NODE_CREDENTIALS` from `src/builder/node_catalog.py`;
  - `is_hidden_from_builder` and the `_SECRET_FIELD` pattern; make it public as `SECRET_FIELD` and keep the old name as an alias;
  - `NODE_CLASSES` from `src/builder/builder_tools.py` (node type → Node model; the settings model is `Node.model_fields["data"].annotation`);
  - `WorkflowRead` and `_to_workflow_read(row, with_warnings=True)` from `src/api/workflows.py`.
- Produces:
  - `StepField(name: str, type: str, required: bool, default: str | None, description: str | None, secret: bool)`
  - `StepSummary(type, label, category, purpose)`
  - `StepReference(type, label, category, purpose, credentials: list[str], fields: list[StepField], notes: list[str])`
  - `list_steps() -> list[StepSummary]` and `get_step(node_type) -> StepReference | None`
  - `CATEGORIES: dict[str, list[str]]`:
    - Flow: start, end, join, note, if-else, decision, while
    - AI: agent, extract, guardrails, mcp
    - Data: transform, data-transform, set-state, join-chunks, vector-db
    - Integrations: http, email, jira, confluence, arcade, gamma-ai
    - Files: file-trigger, file-write, download-pdf
    - People: user-approval

    Every key of `NODE_PURPOSES` must appear exactly once; a test enforces this.
  - `WorkflowDoc` (Pydantic, camelCase aliases): `id, name, description, ownerId, status, isPublic, updatedAt, nodes: list[DocNode], edges: list[DocEdge], inputs: list[DocInput], steps: list[DocStep], warnings: list[DocWarning], outputs: list[str]`
  - `DocNode(id, type, label, position: {x, y}, waits: bool, branch: bool, loop: bool)`
  - `DocEdge(source, target, branch: str | None)`
  - `DocStep(id, type, label, settings: list[tuple[str, str]], next: list[DocEdge])`
  - `build_workflow_doc(read: WorkflowRead) -> WorkflowDoc`
  - In `src/api/workflows.py`:
    - `async def load_viewable_workflow(session, workflow_id, user_id, role) -> WorkflowRead`: the body of `get_workflow`, moved. It raises the same 404. `get_workflow` calls it.
    - `async def list_viewable_workflows(session, user_id, role, limit, offset) -> tuple[list[WorkflowRead], int]`: admin gets `mine=False`, others get `mine=True`, via `workflows_repo.list_page`.

- [ ] **Step 1: Write the failing tests for `steps.py`.**
  - `list_steps()` covers every `NODE_PURPOSES` key exactly once, and each summary's category is one of the 6.
  - `get_step("http")` has a `url` field (or whatever HttpNodeData's URL field is called; read `src/engine/workflow.py`) with the right type string and `required`.
  - `get_step("jira")` marks `apiToken` as `secret=True` with `default=None`.
  - `get_step("join")` notes include a sentence about waiting for parallel paths.
  - `get_step("while")` notes mention the iteration limit.
  - `get_step("nope") is None`.
  - Fields in the builder's skip set (`label`, `nodeName`, `nodeType`) are excluded.

- [ ] **Step 2: Implement `steps.py`.**
  - Fields come from `data_model.model_fields`. Type strings come from the existing `_describe_type`, made public as `describe_type` with an alias. Required is `field.is_required()`. The default is `repr(field.default)` unless it is required, a secret, or the default is `PydanticUndefined`. The description is `field.description`.
  - Labels: a dict of display names, e.g. `"if-else": "If / Else"`, `"user-approval": "Approval"`, `"gamma-ai": "Gamma"`, `"vector-db": "Vector database"`, `"mcp": "MCP tool"`, `"http": "HTTP request"`, `"file-trigger": "File trigger"`. Any other type falls back to a title-cased type.
  - `NOTES: dict[str, list[str]]` holds hand-written behaviour notes:
    - **join:** waits for every parallel path, and any step does the same (ADR-0040).
    - **if-else / decision:** both branches must be connected (the required-branch rule); alternatives are not waited for.
    - **while:** body/exit branches, the cap of 100 iterations, and the `loop_repeats` warning.
    - **user-approval:** pauses the run; resume via the approval link or Runs.
    - **end:** captures the output; with several Ends, the one that finishes provides it.
    - **note:** never runs.
  - Every step also gets the generic note: "If two or more parallel paths lead into this step, it waits for all of them and runs once."

  Run the tests until they pass.

- [ ] **Step 3: Refactor `src/api/workflows.py`.** Extract `load_viewable_workflow` and `list_viewable_workflows`. Run `uv run pytest tests/unit/api -q -k workflow` and the workflow route tests. They must pass unchanged. This is a pure refactor.

- [ ] **Step 4: Write the failing tests for `workflow_doc.py`.** Build a `WorkflowRead` fixture with start → if-else → (true: jira with `apiToken`, false: http) → join → end, plus a parallel fan-out to show `waits`. Assert:
  - `steps` are in run order: a topological order from start, with ties broken by the canvas order;
  - the jira step's settings show `apiToken` as the redaction marker produced by `_redact_jira_tokens` (pass the fixture through `_to_workflow_read` first, as the route will), never a plaintext token;
  - `DocNode.branch` is true for if-else, decision and while; `loop` is true for while and for nodes inside a while body; `waits` is true for nodes that the engine's `analyze_barriers` plans as barriers (find the public name in `src/engine/graph_builder.py`, e.g. `analyze_barriers`);
  - `inputs` come from the start node's declared input variables;
  - `outputs` lists End labels;
  - `warnings` mirror `read.warnings`;
  - settings exclude `label`/`nodeName`/`nodeType` and empty values, and truncate long values to 200 characters with "…".

- [ ] **Step 5: Implement `workflow_doc.py`.** Run the tests until they pass, then run ruff, pyright and `pytest tests/unit/documents tests/unit/api -q`.

- [ ] **Step 6: Commit.** `feat(documents): step reference from the node catalog and generated workflow pages`, plus a separate commit for the workflows refactor: `refactor(api): share the workflow visibility rule`.

---

### Task 3: The Documents API, startup, Docker and dates

**Files:**
- Create: `src/documents/models.py`, `src/api/documents.py`, `tests/unit/api/test_documents_routes.py`, `tests/integration/documents/test_documents_access.py` (plus `__init__.py` if the pattern needs one)
- Modify: `src/main.py`, `src/config.py`, `docs/operations/configuration-reference.md`, `Dockerfile`, `.gitignore`, `.github/workflows/ci.yml`, `.github/workflows/deploy-gcp.yml`

**Interfaces:**
- Consumes everything from Tasks 1 and 2.
- Produces these routes; every response model is camelCase via `alias_generator` like the insights models, with `response_model_by_alias=True`:
  - `GET /documents` → `DocumentsNav{sections: [NavSection{id, title, pages: [NavPage{slug, title, updated}]}]}`
  - `GET /documents/page/{slug:path}` → `DocumentPageResponse{slug, title, sectionId, sectionTitle, markdown, headings: [{level, text, id}], prev, next, updated}`
  - `GET /documents/search-index` → `list[SearchEntry{slug, title, section, headings: list[str], text}]`. It includes step-reference entries with slug `flows/steps/<type>` and section "Flow definitions". It sets an `ETag` (sha256 of the JSON) and `Cache-Control: private, max-age=300`, and returns 304 on a matching `If-None-Match`.
  - `GET /documents/assets/{path:path}` → `FileResponse` for keys in `store.assets` only; otherwise 404.
  - `GET /documents/steps` → `list[StepSummary]`; `GET /documents/steps/{type}` → `StepReference` or 404
  - `GET /documents/workflows?limit&offset` → `{total, items: [{id, name, description, status, updatedAt}]}`
  - `GET /documents/workflows/{id}` → `WorkflowDoc`, or 404 via `load_viewable_workflow`
  - Every route depends on `get_current_role` and the rate limiter with `per_minute_config(get_settings().rate_limit_documents_per_minute)`; copy the pattern from `src/api/insights.py`.

- [ ] **Step 1: Write the failing route unit tests**, using the app's test client fixtures. Find how `tests/unit/api/test_insights*.py` authenticates.
  - Unauthenticated → 401 for every route.
  - Signed in as a member: `GET /documents` lists the 5 sections.
  - `GET /documents/page/manuals/getting-started` → 200 with headings.
  - `GET /documents/page/../../pyproject.toml` → 404.
  - The unknown slug `x/y` → 404.
  - The search index → 200 with an ETag; repeating it with `If-None-Match` → 304.
  - `GET /documents/assets/../../.env` → 404.
  - `GET /documents/steps/http` → 200; `GET /documents/steps/nope` → 404.

- [ ] **Step 2: Implement `models.py` and `documents.py`.**
  - Register the router in `src/main.py` next to `insights_router`.
  - Call `get_store()` once in the app lifespan so an invalid manifest fails startup. Look at how the lifespan is built, and add it so it runs in both the test app and production.
  - Add `rate_limit_documents_per_minute: int = 120` to `Settings`, and add the matching row to `docs/operations/configuration-reference.md` (`tests/unit/test_configuration_reference.py` checks it).

  Run the tests until they pass.

- [ ] **Step 3: Write the integration tests** (`@pytest.mark.integration`, on the throwaway DB; copy the user and workflow seeding from `tests/integration/insights/`):
  - designer A's private workflow → B's `GET /documents/workflows/{id}` is 404, and A's is 200;
  - an end user assigned to the workflow → 200;
  - an end user not assigned → 404;
  - an admin → 200 for all;
  - `GET /documents/workflows` for B excludes A's private workflow, and for an admin includes it;
  - the returned jira `apiToken` is never the stored plaintext.

  Run them on the throwaway DB until they pass.

- [ ] **Step 4: Docker and dates.**
  - `Dockerfile`: add `COPY docs/ ./docs/` next to `COPY src/ ./src/` in the stage that builds `/app`, and make sure the runtime stage gets it (it copies `/app`).
  - `.gitignore`: add `docs/.dates.json`.
  - In `.github/workflows/deploy-gcp.yml`, before the backend `docker/build-push-action` step, add:

```yaml
      - name: Record document dates
        run: |
          python3 - <<'PY'
          import json, subprocess, pathlib
          root = pathlib.Path("docs")
          manifest = json.loads((root / "manifest.json").read_text())
          dates = {}
          for section in manifest["sections"]:
              for page in section["pages"]:
                  out = subprocess.run(["git", "log", "-1", "--format=%cI", "--", f"docs/{page['file']}"], capture_output=True, text=True, check=True).stdout.strip()
                  if out:
                      dates[page["file"]] = out
          (root / ".dates.json").write_text(json.dumps(dates, indent=0))
          PY
```

  - The checkout step must fetch enough history for `git log` on files: set `fetch-depth: 0` on that job's `actions/checkout` if it is shallow. Check first, and keep the change minimal.
  - Add the same step to the CI job that builds the backend image for the scan (`ci.yml`, the `scan-backend` build). Build-time only; no test depends on it.

- [ ] **Step 5: Regenerate the frontend schema.** Start the backend (`uv run uvicorn src.main:app --port 8000`; Windows needs the selector loop, so use `--reload` per CLAUDE.md gotcha 6), then run `npm run generate-client` in `frontend/`. If the generator can't run, hand-edit `frontend/lib/api/generated/schema.ts`, then verify that the `paths` and `components` for `/documents` match `create_app().openapi()` exactly with a one-off Python comparison script. Stop the server you started.

- [ ] **Step 6: Run the full backend checks.** ruff, `ruff format --check`, pyright, `pytest -m "not integration"`, the new integration tests, `tests/unit/test_configuration_reference.py` and `scripts/check_doc_links.py`.

- [ ] **Step 7: Commit, in three commits:**
  - `feat(api): /documents routes behind sign-in`;
  - `build: ship docs/ in the backend image and record page dates at build`;
  - `chore(frontend): regenerate the API schema for /documents`.

---

### Task 4: Frontend foundation: dependencies, navigation, layout, document pages

**Files:**
- Modify: `frontend/package.json` and the lockfile, the tailwind config, `role-nav.tsx` and `role-nav.test.tsx`, `app-shell.tsx`
- Create: `frontend/lib/api/documents.ts`, `frontend/app/docs/layout.tsx`, `page.tsx`, `[...slug]/page.tsx`, `not-found.tsx`, and in `frontend/components/composer/docs/`: `docs-shell.tsx`, `docs-tree.tsx`, `docs-toc.tsx`, `markdown-view.tsx`, `code-block.tsx`, `mermaid-block.tsx`, `doc-image.tsx`, `doc-pager.tsx`, `breadcrumbs.tsx`, plus tests

**Interfaces:**
- Consumes: the `/documents` routes and the generated types.
- Produces:
  - `documents.ts`: `getDocumentsNav()`, `getDocumentPage(slug)`, `getSearchIndex()`, `getSteps()`, `getStep(type)`, `listWorkflowDocs(params)`, `getWorkflowDoc(id)`, all via `apiFetch`, with types taken from `components["schemas"]`.
  - `<MarkdownView markdown={string} />`: renders with `remarkGfm` and `rehypeSlug`; never `rehype-raw`.
  - `<DocsShell nav toc? breadcrumbs>`, used by every `/docs` page.

- [ ] **Step 1: Install the dependencies.** In `frontend/`, run `npm install react-markdown remark-gfm rehype-slug github-slugger shiki mermaid minisearch cmdk` and `npm install -D @tailwindcss/typography`. Add the typography plugin to the tailwind config. Run `npm run build` to confirm nothing breaks.

- [ ] **Step 2: Navigation, test first.**
  - In `role-nav.test.tsx`, assert that a "Documents" group with items "Overview" (`/docs`), "User manuals" (`/docs/manuals/getting-started`), "Flow definitions" (`/docs/flows/steps`), "Architecture" (`/docs/architecture/architecture`), "Operations" (`/docs/operations/overview`) and "API reference" (`/docs/api/reference`) renders for both `member` and `admin`, and that it sits before "Admin" for admins.
  - The active-item rule must hold: on `/docs/manuals/designer-guide`, "User manuals" is active. Do this by matching the section prefix: give each item an optional `match` prefix (`/docs/manuals`) used by `isActive`.
  - Implement it and run `npm test -- role-nav`.

- [ ] **Step 3: AppShell role.**
  - Extend the `role` prop type with `"docs"`, and make the header label read "Documents".
  - Create `app/docs/layout.tsx` following `app/runs/layout.tsx`: `requireSession()`, `<AppShell role="docs">`, `<ErrorBoundary>`.

- [ ] **Step 4: `MarkdownView` and the blocks, with tests first** (`markdown-view.test.tsx`):
  - Headings get `id`s equal to github-slugger's output, plus a hover anchor `<a href="#id" aria-label="Link to section">`.
  - GFM tables are wrapped in `<div className="overflow-x-auto">`.
  - Raw HTML in Markdown (`<script>alert(1)</script>`, `<img onerror>`) is rendered as text or dropped, never as elements.
  - A fenced `mermaid` block renders `<MermaidBlock>`; other fences render `<CodeBlock language>`.
  - Internal links (`/docs/...`) render as Next `<Link>`; external links open with `rel="noopener noreferrer" target="_blank"`.
  - Images whose `src` starts with `/documents/assets/` render `<DocImage>`.

  **`CodeBlock`:**
  - Shows the plain `<pre><code>` immediately, then lazy-imports `shiki` (`codeToHtml` with themes `github-light`/`github-dark`, chosen through `useTheme()` from next-themes).
  - The highlighted output is injected only from shiki's own output for that code.
  - A Copy button uses `navigator.clipboard.writeText` and announces "Copied" through `aria-live`.
  - Tests: Copy calls the clipboard; the language label shows.

  **`MermaidBlock`:**
  - Lazy-imports `mermaid`, calls `initialize({ startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default" })`, then `render(id, code)`.
  - On error, shows `<pre>` with the source and the notice "Diagram could not be drawn".
  - Test: mock mermaid to throw, and assert the fallback shows.

  **`DocImage`:** fetches through the same token mechanism as `apiFetch` (add an `apiFetchBlob(path)` to `client.ts` that returns a `Blob`), then `URL.createObjectURL`. On failure it shows the alt text, and it revokes the URL on unmount.

- [ ] **Step 5: The shell, tree, table of contents, pager and breadcrumbs, with tests first.**
  - **`DocsShell`:** three columns at `lg` (tree `w-64`, content `max-w-3xl` with `prose dark:prose-invert`, table of contents `w-56`). Below `lg`, two buttons open the existing shadcn `Sheet` for the tree and the table of contents.
  - **`DocsTree`:** sections are collapsible (expanded when they contain the active page); `aria-current="page"` marks the active link; it includes the generated "Flow definitions" entries (Step reference, Workflows).
  - **`DocsToc`:** H2 and H3 entries; an `IntersectionObserver` highlights the heading in view; test it by mocking IntersectionObserver.
  - **`DocPager`:** previous and next cards.
  - **`Breadcrumbs`:** Documents › Section › Page.

- [ ] **Step 6: The pages.**
  - **`/docs` (landing):** a hero ("Composer documentation"), a large search button that opens search (wired in Task 5; until then it can be a placeholder that Task 5 replaces), and "Start here" cards (Getting started, Designer guide, Step reference, Architecture), followed by the overview README rendered with `MarkdownView`.
  - **`/docs/[...slug]`:** joins the slug, calls `getDocumentPage`, and renders `DocsShell` with breadcrumbs, the H1 title, the "Updated <date>" line when present, the Markdown, and the pager. On a 404 it calls `notFound()`. Focus moves to the H1 on navigation (`useEffect` on the slug, `tabIndex={-1}`).
  - **`not-found.tsx`:** a friendly message, the search button and section links.
  - **Errors:** a retry card using `Button`, through TanStack Query's error state.
  - **Print:** a `print:hidden` class on the tree, the table of contents and the app chrome.

- [ ] **Step 7: Run the frontend checks.** `npm run lint`, `npm run type-check`, `npm test`, `npm run build`, and prettier on the changed files. All must pass.

- [ ] **Step 8: Commit, in two or three commits:**
  - `feat(frontend): Documents navigation and reading layout`;
  - `feat(frontend): Markdown rendering with highlighted code and diagrams`.

---

### Task 5: Search

**Files:**
- Create: `frontend/components/composer/docs/docs-search.tsx`, `use-docs-search-index.ts` and tests
- Modify: `docs-shell.tsx`, `app/docs/page.tsx` (wire the button), `not-found.tsx`

**Interfaces:**
- Consumes: `getSearchIndex()`.
- Produces:
  - `<DocsSearch />`, mounted once in `app/docs/layout.tsx`. It owns the open state and listens for Ctrl+K, Cmd+K and `/`, except when focus is in an input, textarea or contenteditable.
  - `useDocsSearch()`: `{ open(): void }` through a small context so buttons can open it.
  - `searchDocs(index: MiniSearch, query: string)`: returns up to 20 `{slug, title, section, heading?, snippet}` results.

- [ ] **Step 1: Write the failing tests:**
  - **Ranking:** a title match ranks above a body match; a heading match returns that heading's anchor.
  - **Typos:** fuzzy matching finds "aproval" → Approval.
  - **Prefixes:** prefix matching finds "insi" → Insights.
  - **Snippets:** the snippet shows about 80 characters around the first match, with the match wrapped in `<mark>`. Build it from the text with string slicing, no HTML parsing, and escape the text.
  - **Keyboard:** Ctrl+K opens; Esc closes; ↓/↑ moves; Enter navigates (assert that `router.push` is called with `/docs/<slug>#<anchor>`).
  - **Focus:** `/` doesn't open while typing in an input.
  - **Empty results:** shows "No results for …".

- [ ] **Step 2: Implement.**
  - `useDocsSearchIndex` uses `useQuery({ queryKey: ["docs-search-index"], queryFn: getSearchIndex, staleTime: Infinity, gcTime: Infinity })` and builds a MiniSearch with `fields: ["title", "headings", "text"]`, `storeFields: ["slug", "title", "section", "headings", "text"]` and `searchOptions: { boost: { title: 3, headings: 2 }, prefix: true, fuzzy: 0.2 }`.
  - Matched heading: after a hit, find the first heading containing a query term (case-insensitive) and get its id with github-slugger's `slug()`, using a fresh `GithubSlugger` over the page's headings in order so duplicate numbering matches.
  - The UI uses `cmdk`'s `Command.Dialog`, with results grouped by section and a visible label on the input.

- [ ] **Step 3: Run the frontend checks and commit.** `feat(frontend): Ctrl+K search across all documents`.

---

### Task 6: Flow definitions pages

**Files:**
- Create: `frontend/app/docs/flows/steps/page.tsx`, `steps/[type]/page.tsx`, `workflows/page.tsx`, `workflows/[id]/page.tsx`, and in `frontend/components/composer/docs/`: `step-reference.tsx`, `workflow-doc-view.tsx`, `workflow-graph.tsx`, plus tests

**Interfaces:**
- Consumes: `getSteps`, `getStep`, `listWorkflowDocs`, `getWorkflowDoc`; the existing node icon mapping, if there is one (grep `frontend/components/composer/canvas` for an icon-by-type map and reuse it); `reactflow`.
- Produces: the pages.

- [ ] **Step 1: Write the failing tests:**
  - **Step index:** groups cards by the 6 categories.
  - **Step page:**
    - the settings table has Name, Type, Required and Default columns;
    - secret fields show a lock icon and "Stored encrypted";
    - notes render as a list;
    - unknown types → not-found.
  - **Workflow list:** filters by name as you type; status badges; the empty state for a member says "ask an admin to assign workflows to you" and for a designer links to `/designer`.
  - **Workflow page:**
    - the header shows the name and status;
    - "Open in Designer" appears only when `session.user.id === doc.ownerId` or the user is an admin;
    - "Run" links to `/runs/<id>`;
    - steps render in order, linking `/docs/flows/steps/<type>`;
    - warnings render with their messages;
    - the inputs table shows.
  - **`WorkflowGraph`:**
    - renders with `nodesDraggable={false}`, `nodesConnectable={false}`, `elementsSelectable={false}`, `fitView`, `proOptions={{ hideAttribution: true }}`;
    - waiting nodes get a "waits for all paths" badge (`aria-label`);
    - branch nodes get a fork icon; loop nodes a loop icon;
    - mock `reactflow` in tests the same way existing canvas tests do (grep for `vi.mock("reactflow"`).

- [ ] **Step 2: Implement the pages and components.** Use the existing `Card`, `Badge` and `Table` components. The graph sits in a fixed-height (`h-80`) bordered panel.

- [ ] **Step 3: Run the frontend checks and commit.** `feat(frontend): step reference and generated workflow pages`.

---

### Task 7: End-to-end test, documentation and final verification

**Files:**
- Create: `frontend/e2e/docs.spec.ts`
- Modify: `docs/decisions.md` (ADR-0041), `docs/README.md`, `docs/getting-started.md`, `docs/designer-guide.md`, `docs/admin-guide.md`, `docs/api-reference.md`, `docs/architecture.md`, `CHANGELOG.md`; and `.github/workflows/ci.yml` only if the spec qualifies for the smoke set (see Step 1)

- [ ] **Step 1: Write the Playwright spec.**
  - Sign in with `loginAs` from `frontend/e2e/fixtures/login.ts`, as an existing CI-seeded user if the smoke set has one. Check how `e2e/auth.spec.ts` signs in under CI.
  - Open `/docs`, press Ctrl+K, type "designer", press Enter, and expect the URL to contain `/docs/manuals/designer-guide`, with a visible H1.
  - Then open `/docs/flows/steps/http` and expect the "Settings" table.
  - Check that an anonymous visit to `/docs` redirects to `/login`.
  - If the spec only needs the user the smoke set already creates, add `e2e/docs.spec.ts` to the smoke list in `ci.yml` (approved `.github` scope for this feature). Otherwise, leave it out of CI and say so in the report.

- [ ] **Step 2: Docs.**
  - **ADR-0041:** in-app Documents served from `docs/` via a manifest, behind sign-in, visible to every user; why the backend serves them; the step reference generated from the catalog; per-workflow pages reuse the visibility rule; no in-app editing.
  - **`docs/README.md`:** a section explaining that a page appears in the app only when listed in `docs/manifest.json`, with the format.
  - **Guides:** a short "Documents" subsection in each of the three guides.
  - **`api-reference.md`:** the `/documents` routes.
  - **`architecture.md`:** `src/documents/` in the tree and one paragraph.
  - **CHANGELOG:** an `### Added — in-app Documents (2026-12-02)` entry under Unreleased.
  - Run `scripts/check_doc_links.py` and the manifest tests: every listed file still exists, and new docs pages added to the manifest have headings.

- [ ] **Step 3: Final verification.**
  - **Backend:** ruff, `ruff format --check`, pyright, `pytest -m "not integration"`, the coverage floors (`python -m tests.coverage_floors coverage.xml --floors coverage-floors.json`), and the documents integration tests plus `tests/integration/api` on the throwaway DB.
  - **Frontend:** lint, type-check, test, build, and prettier on the changed files.
  - Remove the Docker container.

- [ ] **Step 4: Commit.**
  - `test(e2e): Documents search reaches a guide`;
  - `docs: ADR-0041 and the in-app Documents guide sections`.
