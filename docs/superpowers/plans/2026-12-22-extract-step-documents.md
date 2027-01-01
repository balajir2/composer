# Extract Step for Documents Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Extract step a complete, generic "pull structured data out of a document" step: instructions, example, standard JSON Schema with checking, and page-by-page reading with assembly for long documents.

**Architecture:** A new `src/extraction/` package holds the pure logic (schema copy and checking, page splitting, prompts, model calls, the run orchestration). The Extract executor gains a `v2` path that calls it; steps without `outputShape: "v2"` keep their old behaviour byte-for-byte. A new `node_progress` execution event carries "Reading pages 31–33 of 107". Invalid Extract settings become a save warning and a run refusal through the existing `_runnable` gate.

**Tech Stack:** Python 3.12, FastAPI, LangChain (`langchain-anthropic` 1.7), `jsonschema` (new, approved 2026-12-22), pytest; Next.js 16, React, vitest.

**Spec:** `docs/superpowers/specs/2026-12-22-extract-step-documents-design.md`

**Branch:** `feat/extract-step-documents` (already checked out; carries uncommitted work committed in Task 0).

---

## Ground rules for every task

- Commands run from the repo root `d:\GitHub\composer`. The shell has no `uv` on PATH: use `"C:/Users/Balaji Rajan/AppData/Roaming/Python/Python313/Scripts/uv.exe"` (written `UV` below) or `.venv/Scripts/python -m pytest`.
- Do **not** edit `pyproject.toml`, CI files or Alembic revisions except where a step says so (Task 2 adds the dependency). No schema/database changes are needed anywhere in this plan.
- Do **not** stage `docs/deferred-backlog.md` except in Task 14 (it carries an unrelated earlier edit of the user's; stage only your hunk with care, see Task 14).
- Commit author must be Balaji (`git log -1 --format='%an <%ae>'` shows `balajirajan@gmail.com`). End every commit message with:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (use the model actually doing the work).
- After each backend task: `UV run ruff check src tests && UV run ruff format --check src tests && UV run pyright src tests` must be clean for the files you touched.
- No course, semester, institute or other domain words in `src/` or `frontend/`. Test fixtures use neutral invoice-style data.

## File map

| File | Responsibility |
|---|---|
| `src/llm/messages.py` (new) | `unwrap_message_content`, moved from `src/executors/agent.py` (re-exported there) |
| `src/llm/structured_output.py` | JSON-mode reply-block fix; `include_raw` passthrough |
| `src/conversion/pdf_pages.py` | adds `PAGE_MARKER_PATTERN` |
| `src/extraction/__init__.py` (new) | package marker |
| `src/extraction/schema.py` (new) | model copy of a schema, checking data, checking a schema |
| `src/extraction/pages.py` (new) | split text into pages/sections; token estimate |
| `src/extraction/prompts.py` (new) | the four prompts (whole, read, assemble, repair) |
| `src/extraction/calls.py` (new) | strict call with fallback signal, JSON call, reply parsing, cut-off detection |
| `src/extraction/runner.py` (new) | `run_extraction`: modes, batches, concurrency, assembly, check and retry |
| `src/extraction/config_check.py` (new) | save/run problems for Extract settings |
| `src/engine/progress.py` (new) | `emit_node_progress(message)` |
| `src/engine/events.py` | `node_progress` event type |
| `src/engine/workflow.py` | new `ExtractNodeData` fields |
| `src/config.py` | `extract_max_pages`, `extract_read_concurrency` |
| `src/executors/extract.py` | `v2` path |
| `src/engine/graph_builder.py`, `src/api/_runnable.py`, `src/api/workflows.py` | wire Extract problems into warnings and the run gate |
| `src/builder/node_catalog.py`, `src/builder/builder_tools.py` | Builder knows the new Extract |
| `frontend/lib/ws.ts`, `frontend/components/composer/execution-progress.tsx` | show progress |
| `frontend/components/composer/canvas/node-panels/model-picker.tsx` (new) | provider + model dropdowns that write only `model` |
| `frontend/components/composer/canvas/node-panels/load-from-file.tsx` (new) | *Load from file* button |
| `frontend/components/composer/canvas/node-panels/extract.tsx` | the new panel |
| `frontend/components/composer/canvas/workflow-canvas.tsx` | new Extract steps get `outputShape: "v2"` |
| `frontend/lib/workflow-warnings.ts` | `extract_config` is blocking |

---

### Task 0: Commit the two finished changes already on the branch

**Files:** already modified in the working tree (see `git status`).

- [ ] **Step 1: Run the backend checks once so the commits are green**

Run: `UV run ruff check src tests && UV run ruff format --check src tests && UV run pyright src tests && UV run pytest -m "not integration" -q`
Expected: all clean; pytest ends with `passed` and no failures.

- [ ] **Step 2: Commit the AI Builder reply fix**

```bash
git add src/builder/builder_agent.py tests/unit/builder/test_builder_agent.py
git commit -m "Show only the text of Claude 5.x replies in the AI Builder chat

Claude 5.x replies arrive as content blocks (thinking, then text). The
Builder stringified the whole list, so the chat showed a Python repr with
signatures instead of the reply or plan card.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 3: Commit the PDF page markers**

```bash
git add CHANGELOG.md docs/designer-guide.md src/api/internal.py src/api/uploads.py src/cli/main.py src/cli/watch.py src/engine/workflow.py src/storage_providers/text_extraction.py src/conversion/pdf_pages.py tests/unit/api/test_internal_poll_file_triggers.py tests/unit/api/test_uploads.py tests/unit/cli/test_watch.py tests/unit/storage_providers/test_text_extraction.py tests/unit/conversion/test_pdf_pages.py frontend/components/composer/canvas/node-panels/file-trigger.tsx frontend/components/composer/canvas/node-panels/file-trigger.test.tsx frontend/components/composer/canvas/node-panels/start.tsx frontend/components/composer/canvas/node-panels/start.test.tsx frontend/components/composer/canvas/run-draft-dialog.tsx frontend/components/composer/document-field.tsx frontend/components/composer/document-field.test.tsx frontend/components/composer/workflow-input-form.tsx frontend/lib/api/generated/schema.ts frontend/lib/api/uploads.ts frontend/lib/api/uploads.test.ts frontend/lib/start-node-schema.ts frontend/lib/start-node-schema.test.ts
git commit -m "Let PDF uploads keep page numbers as page markers

An opt-in setting on Start document fields, the File Trigger and
composer watch --page-markers. Each page becomes '=== PAGE n OF m ===' plus
its text, so a later step can say where something was found.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 4: Commit the spec and this plan**

```bash
git add docs/superpowers/specs/2026-12-22-extract-step-documents-design.md docs/superpowers/plans/2026-12-22-extract-step-documents.md
git commit -m "Design and plan the Extract step for documents

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 5: Confirm only the user's backlog edit is left**

Run: `git status --short`
Expected: only ` M docs/deferred-backlog.md`.

---

### Task 1: Reply-block fix in `structured_invoke`

**Files:**
- Create: `src/llm/messages.py`
- Modify: `src/executors/agent.py` (move `unwrap_message_content` out, re-export)
- Modify: `src/llm/structured_output.py`
- Test: `tests/unit/llm/test_structured_output.py` (create if absent; check with `ls tests/unit/llm`)

- [ ] **Step 1: Write the failing tests**

```python
"""structured_invoke JSON mode returns parsed text, never raw content blocks."""

from typing import Any

from langchain_core.messages import AIMessage

from src.llm.structured_output import structured_invoke


class _BlocksModel:
    """A Claude 5.x-like model: JSON mode unsupported, reply is thinking + text blocks."""

    def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
        raise NotImplementedError

    async def ainvoke(self, *_a: Any, **_kw: Any) -> AIMessage:
        return AIMessage(
            content=[
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": '{"total": 120}'},
            ]
        )


async def test_json_mode_flattens_thinking_then_text_reply() -> None:
    result = await structured_invoke(_BlocksModel(), [], json_mode=True)  # pyright: ignore[reportArgumentType]
    assert result == {"total": 120}


async def test_json_mode_returns_text_when_reply_is_not_json() -> None:
    class _Prose(_BlocksModel):
        async def ainvoke(self, *_a: Any, **_kw: Any) -> AIMessage:
            return AIMessage(content=[{"type": "text", "text": "no json here"}])

    result = await structured_invoke(_Prose(), [], json_mode=True)  # pyright: ignore[reportArgumentType]
    assert result == "no json here"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/llm/test_structured_output.py -v`
Expected: first test FAILS (result is a list of blocks).

- [ ] **Step 3: Move `unwrap_message_content`**

Create `src/llm/messages.py` and move the whole `unwrap_message_content` function (docstring and body, currently `src/executors/agent.py` from `def unwrap_message_content` to the end of that function) into it, unchanged, with a module docstring:

```python
"""Flatten LangChain message content into plain text (shared by executors and LLM helpers)."""

from typing import Any

# def unwrap_message_content(content: Any) -> str:  ... moved verbatim ...

__all__ = ["unwrap_message_content"]
```

In `src/executors/agent.py`, delete the function and add near the other `src.llm` imports:

```python
from src.llm.messages import unwrap_message_content
```

Keep `"unwrap_message_content"` in `agent.py`'s `__all__` if it is listed there, so `from src.executors.agent import unwrap_message_content` (used by `src/builder/builder_agent.py`) keeps working.

- [ ] **Step 4: Fix the JSON-mode tail of `structured_invoke`**

In `src/llm/structured_output.py` add `from src.llm.messages import unwrap_message_content` and replace the block from `response = await chat_model.ainvoke(messages)` to the end of the function with:

```python
    response = await chat_model.ainvoke(messages)
    raw_content: Any = getattr(response, "content", None)
    text = unwrap_message_content(raw_content) if raw_content is not None else str(response)
    if json_mode:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return text
```

- [ ] **Step 5: Add `include_raw` to `build_structured_model`**

Change the signature and both `with_structured_output` calls:

```python
def build_structured_model(
    chat_model: BaseChatModel, schema: Any, *, include_raw: bool = False
) -> Any:
    ...
        if not _supports_forced_tool_choice(name):
            return chat_model.with_structured_output(
                schema, method="json_schema", include_raw=include_raw
            )
    return chat_model.with_structured_output(schema, include_raw=include_raw)
```

- [ ] **Step 6: Run the new and existing tests**

Run: `.venv/Scripts/python -m pytest tests/unit/llm tests/unit/executors/test_agent.py tests/unit/executors/test_extract_executor.py tests/unit/builder -q`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add src/llm/messages.py src/llm/structured_output.py src/executors/agent.py tests/unit/llm/test_structured_output.py
git commit -m "Flatten Claude 5.x reply blocks in structured_invoke's JSON mode

The JSON-mode fallback returned thinking+text blocks as a list, so callers
got no JSON. The Extract step's schema fallback depends on this path.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: `jsonschema` and schema handling

**Files:**
- Modify: `pyproject.toml`, `uv.lock` (via `uv add` only)
- Create: `src/extraction/__init__.py`, `src/extraction/schema.py`
- Test: `tests/unit/extraction/__init__.py`, `tests/unit/extraction/test_schema.py`

- [ ] **Step 1: Add the dependency**

Run: `UV add "jsonschema>=4.23,<5" "rfc3339-validator>=0.1.4"`
Expected: `pyproject.toml` gains the two lines; `uv.lock` updated. Do not change anything else in `pyproject.toml`. (Both approved by the user on 2026-12-22; `rfc3339-validator` is what makes `jsonschema` check `format: date-time`.)

- [ ] **Step 2: Write the failing tests**

```python
"""Schema copy for the model, checking data, checking a schema."""

from typing import Any

from src.extraction.schema import check, model_copy, schema_problem

INVOICE: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["number", "lines"],
    "properties": {
        "number": {"type": "string", "pattern": "^INV-[0-9]+$"},
        "issued": {"type": "string", "format": "date"},
        "note": {"type": ["string", "null"]},
        "lines": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/line"}},
    },
    "$defs": {
        "line": {
            "type": "object",
            "required": ["item", "amount"],
            "properties": {"item": {"type": "string"}, "amount": {"type": "number", "minimum": 0}},
        }
    },
}


def test_model_copy_inlines_refs_and_drops_unenforceable_keywords() -> None:
    copy = model_copy(INVOICE)
    assert "$defs" not in copy and "$schema" not in copy
    assert "pattern" not in copy["properties"]["number"]
    assert "format" not in copy["properties"]["issued"]
    line = copy["properties"]["lines"]["items"]
    assert line["properties"]["amount"] == {"type": "number"}
    assert line["additionalProperties"] is False
    assert copy["additionalProperties"] is False
    assert copy["properties"]["lines"]["minItems"] == 1  # 0 or 1 is kept


def test_model_copy_turns_type_lists_into_any_of() -> None:
    note = model_copy(INVOICE)["properties"]["note"]
    assert note == {"anyOf": [{"type": "string"}, {"type": "null"}]}


def test_model_copy_stops_recursive_refs() -> None:
    tree = {
        "type": "object",
        "properties": {"children": {"type": "array", "items": {"$ref": "#/$defs/node"}}},
        "$defs": {"node": {"type": "object", "properties": {"kids": {"$ref": "#/$defs/node"}}}},
    }
    kids = model_copy(tree)["properties"]["children"]["items"]["properties"]["kids"]
    assert kids == {"type": "object"}


def test_model_copy_leaves_the_original_untouched() -> None:
    before = repr(INVOICE)
    model_copy(INVOICE)
    assert repr(INVOICE) == before


def test_check_enforces_what_the_model_copy_dropped() -> None:
    data = {"number": "X-1", "issued": "not a date", "lines": [{"item": "a", "amount": -1}]}
    paths = {e["path"] for e in check(data, INVOICE)}
    assert paths == {"/number", "/issued", "/lines/0/amount"}


def test_check_passes_valid_data() -> None:
    data = {"number": "INV-7", "issued": "2026-12-22", "lines": [{"item": "a", "amount": 3}]}
    assert check(data, INVOICE) == []


def test_check_enforces_date_time() -> None:
    schema = {"type": "object", "properties": {"at": {"type": "string", "format": "date-time"}}}
    assert check({"at": "2026-12-22T10:00:00Z"}, schema) == []
    assert [e["path"] for e in check({"at": "yesterday"}, schema)] == ["/at"]


def test_check_caps_errors_at_fifty() -> None:
    schema = {"type": "array", "items": {"type": "string"}}
    assert len(check(list(range(80)), schema)) == 50


def test_schema_problem_reports_an_invalid_schema() -> None:
    assert schema_problem({"type": "strnig"}) is not None
    assert schema_problem(INVOICE) is None
```

- [ ] **Step 3: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_schema.py -v`
Expected: FAIL, `ModuleNotFoundError: src.extraction`.

- [ ] **Step 4: Implement**

`src/extraction/__init__.py`:

```python
"""Generic document extraction for the Extract step (ADR-0046)."""
```

`src/extraction/schema.py`:

```python
"""The user's JSON Schema: a simplified copy for the model, and checks against the original.

The model copy is what strict structured output can enforce. Everything it drops is
still enforced afterwards by `check`, which uses the user's original schema.
"""

from collections.abc import Iterable
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

MAX_ERRORS = 50

# Keywords strict structured output cannot enforce; `check` enforces them afterwards.
_DROPPED = frozenset(
    {
        "$schema", "$id", "$comment", "$anchor", "examples", "default", "format", "pattern",
        "patternProperties", "minLength", "maxLength", "minimum", "maximum",
        "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "maxItems", "uniqueItems",
        "minProperties", "maxProperties", "$defs", "definitions",
    }
)


def schema_problem(schema: dict[str, Any]) -> str | None:
    """Why `schema` is not a valid JSON Schema (2020-12), or None when it is."""
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        return exc.message
    return None


def check(data: Any, schema: dict[str, Any]) -> list[dict[str, str]]:
    """Errors in `data` against the user's original schema, at most MAX_ERRORS."""
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    errors = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    return [
        {"path": _pointer(e.absolute_path), "message": e.message} for e in errors[:MAX_ERRORS]
    ]


def model_copy(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of `schema` that strict structured output accepts."""
    defs: dict[str, Any] = {**schema.get("definitions", {}), **schema.get("$defs", {})}
    return cast("dict[str, Any]", _simplify(schema, defs, frozenset()))


def _pointer(path: Iterable[Any]) -> str:
    return "".join(f"/{part}" for part in path) or "/"


def _simplify(node: Any, defs: dict[str, Any], seen: frozenset[str]) -> Any:
    if isinstance(node, list):
        return [_simplify(item, defs, seen) for item in cast("list[Any]", node)]
    if not isinstance(node, dict):
        return node
    node = cast("dict[str, Any]", node)
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        name = ref.rsplit("/", 1)[-1]
        if name in seen or name not in defs:
            return {"type": "object"}
        return _simplify(defs[name], defs, seen | {name})
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROPPED or key == "$ref":
            continue
        if key == "minItems" and isinstance(value, int) and value > 1:
            continue
        if key == "properties" and isinstance(value, dict):
            props = cast("dict[str, Any]", value)
            out[key] = {name: _simplify(sub, defs, seen) for name, sub in props.items()}
        else:
            out[key] = _simplify(value, defs, seen)
    types = out.get("type")
    if isinstance(types, list):
        rest = {k: v for k, v in out.items() if k != "type"}
        return {
            "anyOf": [
                {"type": "null"} if t == "null" else _closed({**rest, "type": t})
                for t in cast("list[str]", types)
            ]
        }
    return _closed(out)


def _closed(node: dict[str, Any]) -> dict[str, Any]:
    if node.get("type") == "object" and "additionalProperties" not in node:
        return {**node, "additionalProperties": False}
    return node


__all__ = ["MAX_ERRORS", "check", "model_copy", "schema_problem"]
```

Note: `test_model_copy_turns_type_lists_into_any_of` expects `{"anyOf": [{"type": "string"}, {"type": "null"}]}`; `_closed` leaves non-object variants unchanged, so it holds. In `test_model_copy_stops_recursive_refs`, the inner `kids` resolves `node` a second time and gets `{"type": "object"}` — note the first `node` visit is under `items`, so `seen` contains `node` when `kids` is reached.

- [ ] **Step 5: Run tests**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_schema.py -v`
Expected: 8 PASS.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src/extraction/__init__.py src/extraction/schema.py tests/unit/extraction/__init__.py tests/unit/extraction/test_schema.py
git commit -m "Check extraction results against the user's own JSON Schema

Strict structured output only accepts part of JSON Schema. Give the model a
simplified copy and enforce the full original afterwards with jsonschema
(dependency approved 2026-12-22).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Pages and sections

**Files:**
- Modify: `src/conversion/pdf_pages.py` (add `PAGE_MARKER_PATTERN`)
- Create: `src/extraction/pages.py`
- Test: `tests/unit/extraction/test_pages.py`

- [ ] **Step 1: Write the failing tests**

```python
from src.conversion.pdf_pages import PAGE_MARKER
from src.extraction.pages import estimate_tokens, page_range_label, split_pages


def _marked(*texts: str) -> str:
    n = len(texts)
    return "\n\n".join(f"{PAGE_MARKER.format(page=i, count=n)}\n{t}" for i, t in enumerate(texts, 1))


def test_markers_make_numbered_pages() -> None:
    pages = split_pages(_marked("alpha", "", "gamma"))
    assert [(p.number, p.kind, p.text) for p in pages] == [
        (1, "page", "alpha"), (2, "page", ""), (3, "page", "gamma"),
    ]


def test_text_without_markers_is_cut_into_sections_at_blank_lines() -> None:
    para = "word " * 100  # 500 characters
    text = "\n\n".join([para.strip()] * 10)
    sections = split_pages(text, section_chars=1200)
    assert all(s.kind == "section" for s in sections)
    assert all(len(s.text) <= 1200 for s in sections)
    assert "".join(s.text for s in sections).replace("\n", "") == text.replace("\n", "")


def test_a_paragraph_longer_than_a_section_is_cut_exactly() -> None:
    sections = split_pages("x" * 2500, section_chars=1000)
    assert [len(s.text) for s in sections] == [1000, 1000, 500]


def test_empty_text_has_no_pages() -> None:
    assert split_pages("   ") == []


def test_estimate_tokens_rounds_up() -> None:
    assert estimate_tokens("abcde") == 2


def test_range_label() -> None:
    pages = split_pages(_marked("a", "b", "c"))
    assert page_range_label(pages[0:1]) == "page 1"
    assert page_range_label(pages[0:3]) == "pages 1–3"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_pages.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement**

In `src/conversion/pdf_pages.py`, below `PAGE_MARKER`, add (and add it to `__all__` if the module has one):

```python
# Matches one marker line written by PAGE_MARKER; group 1 is the page number.
PAGE_MARKER_PATTERN = re.compile(r"^=== PAGE (\d+) OF \d+ ===$", re.MULTILINE)
```

(add `import re` at the top if missing).

`src/extraction/pages.py`:

```python
"""Cut a document's text into pages (from page markers) or sections (fixed size)."""

import math
from dataclasses import dataclass
from typing import Literal

from src.conversion.pdf_pages import PAGE_MARKER_PATTERN

SECTION_CHARS = 3000


@dataclass(frozen=True)
class Page:
    number: int
    kind: Literal["page", "section"]
    text: str


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def split_pages(text: str, *, section_chars: int = SECTION_CHARS) -> list[Page]:
    """Pages from `=== PAGE n OF m ===` markers when present, else sections."""
    if not text.strip():
        return []
    marks = list(PAGE_MARKER_PATTERN.finditer(text))
    if marks:
        pages: list[Page] = []
        for i, mark in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            pages.append(Page(int(mark.group(1)), "page", text[mark.end() : end].strip()))
        return pages
    return [
        Page(i, "section", chunk)
        for i, chunk in enumerate(_sections(text, section_chars), start=1)
    ]


def page_range_label(pages: list[Page]) -> str:
    kind = pages[0].kind
    if len(pages) == 1:
        return f"{kind} {pages[0].number}"
    return f"{kind}s {pages[0].number}–{pages[-1].number}"


def _sections(text: str, limit: int) -> list[str]:
    out: list[str] = []
    rest = text
    while len(rest) > limit:
        window = rest[:limit]
        cut = window.rfind("\n\n")
        if cut <= 0:
            cut = window.rfind("\n")
        if cut <= 0:
            cut = limit
        out.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    if rest.strip():
        out.append(rest)
    return out


__all__ = ["SECTION_CHARS", "Page", "estimate_tokens", "page_range_label", "split_pages"]
```

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_pages.py tests/unit/conversion -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/conversion/pdf_pages.py src/extraction/pages.py tests/unit/extraction/test_pages.py
git commit -m "Split documents into pages or fixed-size sections for extraction

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Extract step settings and platform limits

**Files:**
- Modify: `src/engine/workflow.py` (`ExtractNodeData`)
- Modify: `src/config.py` (`Settings`)
- Test: `tests/unit/engine/test_workflow_extract_fields.py`

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from pydantic import ValidationError

from src.config import Settings
from src.engine.workflow import ExtractNodeData


def test_new_fields_parse_from_designer_aliases() -> None:
    data = ExtractNodeData.model_validate(
        {
            "label": "E",
            "instructions": "Skip header rows.",
            "exampleOutput": '{"number": "INV-1"}',
            "documentMode": "pages",
            "assemblyModel": "anthropic/claude-sonnet-5-5",
            "pagesPerBatch": 4,
            "outputShape": "v2",
        }
    )
    assert data.document_mode == "pages"
    assert data.pages_per_batch == 4
    assert data.output_shape == "v2"


def test_defaults_keep_old_steps_old() -> None:
    data = ExtractNodeData.model_validate({"label": "E"})
    assert data.output_shape is None
    assert data.document_mode == "auto"
    assert data.pages_per_batch == 3


@pytest.mark.parametrize("value", [0, 11])
def test_pages_per_batch_is_bounded(value: int) -> None:
    with pytest.raises(ValidationError):
        ExtractNodeData.model_validate({"label": "E", "pagesPerBatch": value})


def test_settings_defaults() -> None:
    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.extract_max_pages == 500
    assert settings.extract_read_concurrency == 4
```

(If `Settings()` needs env in tests, follow the pattern used in `tests/unit/test_config*.py`; check with `grep -rn "Settings(" tests/unit | head`.)

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/engine/test_workflow_extract_fields.py -v`
Expected: FAIL (`extra fields not permitted` / missing attributes).

- [ ] **Step 3: Implement**

In `ExtractNodeData` (after `model: str | None = None`):

```python
    # ADR-0046. None = the step predates the document Extract and keeps its old
    # prompt and output; "v2" = instructions, schema checking, long documents.
    output_shape: Literal["v2"] | None = Field(default=None, alias="outputShape")
    instructions: str | None = None
    # JSON text as typed or loaded in the panel; parsed when the step runs.
    example_output: str | None = Field(default=None, alias="exampleOutput")
    document_mode: Literal["auto", "whole", "pages"] = Field(default="auto", alias="documentMode")
    assembly_model: str | None = Field(default=None, alias="assemblyModel")
    pages_per_batch: int = Field(default=3, ge=1, le=10, alias="pagesPerBatch")
```

In `Settings`, next to `max_workflow_nodes`:

```python
    # ADR-0046: the Extract step's page cap is sized to the execution attempt
    # budget (EXECUTION_MAX_RUNTIME_SECONDS): 500 pages at 4 parallel reads is
    # about 15 minutes. Raise the two together.
    extract_max_pages: int = Field(default=500, ge=1, description="Max pages one Extract run reads.")
    extract_read_concurrency: int = Field(
        default=4, ge=1, le=16, description="Extract page batches read at the same time."
    )
```

- [ ] **Step 4: Run tests, then the whole engine and executor suites**

Run: `.venv/Scripts/python -m pytest tests/unit/engine tests/unit/executors -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/engine/workflow.py src/config.py tests/unit/engine/test_workflow_extract_fields.py
git commit -m "Add the document Extract settings, opt-in per step

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Model calls

**Files:**
- Create: `src/extraction/calls.py`
- Test: `tests/unit/extraction/test_calls.py`

- [ ] **Step 1: Write the failing tests**

```python
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from src.extraction import calls
from src.extraction.calls import (
    ReplyNotJsonError,
    SchemaRejectedError,
    ask_json,
    ask_strict,
    is_schema_rejection,
    parse_json_text,
)


class _Http400(Exception):
    status_code = 400


@pytest.mark.parametrize(
    ("text", "expected"),
    [('{"a": 1}', {"a": 1}), ('```json\n{"a": 1}\n```', {"a": 1}), ('Here:\n{"a": 1}\nDone.', {"a": 1})],
)
def test_parse_json_text(text: str, expected: Any) -> None:
    assert parse_json_text(text) == expected


def test_parse_json_text_rejects_prose() -> None:
    with pytest.raises(ReplyNotJsonError):
        parse_json_text("no json")


def test_schema_rejection_needs_a_400_that_names_the_schema() -> None:
    assert is_schema_rejection(_Http400("compiled grammar is too large"))
    assert not is_schema_rejection(_Http400("max_tokens too large"))
    assert not is_schema_rejection(RuntimeError("schema"))


class _TextModel:
    def __init__(self, content: Any, stop: str = "end_turn") -> None:
        self._reply = AIMessage(content=content, response_metadata={"stop_reason": stop})

    async def ainvoke(self, *_a: Any, **_kw: Any) -> AIMessage:
        return self._reply


async def test_ask_json_reads_text_blocks_and_reports_cut_off() -> None:
    reply = await ask_json(_TextModel([{"type": "text", "text": '{"a": 1}'}], "max_tokens"), "p")  # pyright: ignore[reportArgumentType]
    assert reply.data == {"a": 1}
    assert reply.truncated is True


async def test_ask_strict_raises_schema_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Rejecting:
        async def ainvoke(self, *_a: Any, **_kw: Any) -> Any:
            raise _Http400("compiled grammar is too large")

    monkeypatch.setattr(calls, "build_structured_model", lambda *_a, **_kw: _Rejecting())
    with pytest.raises(SchemaRejectedError):
        await ask_strict(object(), "p", {"type": "object"})  # pyright: ignore[reportArgumentType]


async def test_ask_strict_returns_parsed_and_raw_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Ok:
        async def ainvoke(self, *_a: Any, **_kw: Any) -> Any:
            raw = AIMessage(content="", response_metadata={"stop_reason": "end_turn"})
            return {"raw": raw, "parsed": {"a": 1}, "parsing_error": None}

    monkeypatch.setattr(calls, "build_structured_model", lambda *_a, **_kw: _Ok())
    reply = await ask_strict(object(), "p", {"type": "object"})  # pyright: ignore[reportArgumentType]
    assert (reply.data, reply.truncated) == ({"a": 1}, False)
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_calls.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement**

```python
"""One model call for extraction: strict structured output, or plain JSON text."""

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage

from src.llm.messages import unwrap_message_content
from src.llm.structured_output import build_structured_model

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_SCHEMA_WORDS = ("grammar", "schema", "output_format", "output_config")
_CUT_OFF = {"max_tokens", "length", "MAX_TOKENS"}


class ReplyNotJsonError(ValueError):
    """The model's reply holds no JSON value."""


class SchemaRejectedError(RuntimeError):
    """The provider refused the schema itself (for example, too large for strict mode)."""


@dataclass(frozen=True)
class Reply:
    data: Any
    truncated: bool


def is_schema_rejection(exc: BaseException) -> bool:
    if getattr(exc, "status_code", None) != 400:
        return False
    text = str(exc).lower()
    return any(word in text for word in _SCHEMA_WORDS)


def parse_json_text(text: str) -> Any:
    """The JSON in a reply: the whole text, a fenced block, or the outermost {...}/[...]."""
    candidates = [text.strip()]
    candidates += [m.strip() for m in _FENCE.findall(text)]
    for opener, closer in (("{", "}"), ("[", "]")):
        first, last = text.find(opener), text.rfind(closer)
        if 0 <= first < last:
            candidates.append(text[first : last + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ReplyNotJsonError("the reply holds no JSON")


async def ask_json(model: BaseChatModel, prompt: str) -> Reply:
    message = await model.ainvoke([HumanMessage(content=prompt)])
    text = unwrap_message_content(message.content)
    return Reply(parse_json_text(text), _cut_off(message))


async def ask_strict(model: BaseChatModel, prompt: str, schema: dict[str, Any]) -> Reply:
    runnable = build_structured_model(model, schema, include_raw=True)
    try:
        out: Any = await runnable.ainvoke([HumanMessage(content=prompt)])
    except Exception as exc:
        if is_schema_rejection(exc):
            raise SchemaRejectedError(str(exc)) from exc
        raise
    raw = out["raw"]
    truncated = _cut_off(raw)
    parsed = out.get("parsed")
    if parsed is None and not truncated:
        parsed = parse_json_text(unwrap_message_content(raw.content))
    return Reply(parsed, truncated)


def _cut_off(message: Any) -> bool:
    meta: dict[str, Any] = getattr(message, "response_metadata", None) or {}
    return meta.get("stop_reason") in _CUT_OFF or meta.get("finish_reason") in _CUT_OFF


__all__ = [
    "Reply",
    "ReplyNotJsonError",
    "SchemaRejectedError",
    "ask_json",
    "ask_strict",
    "is_schema_rejection",
    "parse_json_text",
]
```

Note `ask_strict` imports `build_structured_model` into this module's namespace on purpose, so tests patch `calls.build_structured_model`.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_calls.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/extraction/calls.py tests/unit/extraction/test_calls.py
git commit -m "Add the extraction model calls with a schema-rejection signal

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Prompts

**Files:**
- Create: `src/extraction/prompts.py`
- Test: `tests/unit/extraction/test_prompts.py`

- [ ] **Step 1: Write the failing tests**

```python
from src.extraction.pages import Page
from src.extraction.prompts import Guide, assemble_prompt, read_prompt, repair_prompt, whole_prompt

GUIDE = Guide(instructions="Skip totals.", schema={"type": "object"}, example={"number": "INV-1"})
P = [Page(4, "page", "four"), Page(5, "page", "five")]


def test_whole_prompt_carries_everything() -> None:
    text = whole_prompt(GUIDE, "DOC")
    for part in ("Skip totals.", '"type": "object"', "INV-1", "DOC"):
        assert part in text


def test_read_prompt_marks_the_context_page() -> None:
    text = read_prompt(GUIDE, Page(3, "page", "three"), P)
    assert "context only" in text.lower()
    assert text.index("three") < text.index("four")
    assert "pages 4–5" in text


def test_read_prompt_without_context_page() -> None:
    assert "context only" not in read_prompt(GUIDE, None, P).lower()


def test_assemble_prompt_lists_fragments_in_order() -> None:
    text = assemble_prompt(GUIDE, [("pages 1–3", {"a": 1}), ("pages 4–6", {"b": 2})])
    assert text.index("pages 1–3") < text.index("pages 4–6")


def test_repair_prompt_names_the_errors() -> None:
    text = repair_prompt(GUIDE, {"a": 1}, [{"path": "/number", "message": "'number' is required"}])
    assert "/number" in text and "'number' is required" in text


def test_no_instructions_no_example() -> None:
    text = whole_prompt(Guide(instructions="", schema=None, example=None), "DOC")
    assert "Example" not in text and "DOC" in text
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_prompts.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement**

```python
"""The prompts the Extract step sends. Domain-free: everything specific comes from the user."""

import json
from dataclasses import dataclass
from typing import Any

from src.extraction.pages import Page, page_range_label


@dataclass(frozen=True)
class Guide:
    instructions: str
    schema: dict[str, Any] | None
    example: Any | None


def _dump(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


def _guide(guide: Guide) -> str:
    parts: list[str] = []
    if guide.instructions.strip():
        parts.append(f"## Instructions\n{guide.instructions.strip()}")
    if guide.schema is not None:
        parts.append(f"## Output schema\n{_dump(guide.schema)}")
    if guide.example is not None:
        parts.append(f"## Example of a good result\n{_dump(guide.example)}")
    return "\n\n".join(parts)


def _pages(pages: list[Page]) -> str:
    return "\n\n".join(f"--- {p.kind} {p.number} ---\n{p.text}" for p in pages)


def whole_prompt(guide: Guide, document: str) -> str:
    return (
        "Extract structured data from the document below and answer with JSON only.\n\n"
        f"{_guide(guide)}\n\n## Document\n{document}"
    )


def read_prompt(guide: Guide, context: Page | None, pages: list[Page]) -> str:
    context_block = (
        f"## Context only, do not extract from this {context.kind}\n"
        f"--- {context.kind} {context.number} ---\n{context.text}\n\n"
        if context is not None
        else ""
    )
    return (
        f"You are reading {page_range_label(pages)} of a longer document. Extract only what "
        "appears on these pages, shaped like the output schema; leave out anything not on them. "
        "Where an item can carry a page number, give the page it is on. If a table or heading "
        "continues from the context page, say so in the item. Answer with JSON only.\n\n"
        f"{_guide(guide)}\n\n{context_block}## Pages to extract\n{_pages(pages)}"
    )


def assemble_prompt(guide: Guide, fragments: list[tuple[str, Any]]) -> str:
    listed = "\n\n".join(f"### From {label}\n{_dump(data)}" for label, data in fragments)
    return (
        "The fragments below were extracted from consecutive parts of one document, in order. "
        "Merge them into one result that follows the output schema: join items split across "
        "pages, apply headings that are in force from earlier pages, keep the document's order, "
        "and drop duplicates. Answer with JSON only.\n\n"
        f"{_guide(guide)}\n\n## Fragments\n{listed}"
    )


def repair_prompt(guide: Guide, previous: Any, errors: list[dict[str, str]]) -> str:
    listed = "\n".join(f"- {e['path']}: {e['message']}" for e in errors)
    return (
        "Your previous result does not match the output schema. Correct it and answer with the "
        "whole corrected result as JSON only.\n\n"
        f"{_guide(guide)}\n\n## Previous result\n{_dump(previous)}\n\n## Problems\n{listed}"
    )


__all__ = ["Guide", "assemble_prompt", "read_prompt", "repair_prompt", "whole_prompt"]
```

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_prompts.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/extraction/prompts.py tests/unit/extraction/test_prompts.py
git commit -m "Add the Extract step's prompts

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Runner — whole-document mode, checking and retry

**Files:**
- Create: `src/extraction/runner.py`
- Test: `tests/unit/extraction/test_runner_whole.py`, `tests/unit/extraction/conftest.py`

- [ ] **Step 1: Write the shared scripted model (conftest) and failing tests**

`tests/unit/extraction/conftest.py`:

```python
"""A scripted chat model for extraction tests: replies are queued per call."""

from typing import Any

from langchain_core.messages import AIMessage


class ScriptedModel:
    """Answers `ainvoke` from a queue of texts; records every prompt it saw."""

    def __init__(self, replies: list[str], *, stop: str = "end_turn") -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.stop = stop

    async def ainvoke(self, messages: Any, *_a: Any, **_kw: Any) -> AIMessage:
        self.prompts.append(messages[0].content)
        if not self.replies:
            raise AssertionError("ScriptedModel ran out of replies")
        text = self.replies.pop(0)
        if text == "RAISE":
            raise RuntimeError("provider error")
        return AIMessage(content=[{"type": "text", "text": text}], response_metadata={"stop_reason": self.stop})


async def no_progress(_message: str) -> None:
    return None
```

`tests/unit/extraction/test_runner_whole.py`:

```python
from typing import Any

import pytest

from src.extraction import runner
from src.extraction.calls import Reply, SchemaRejectedError
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
from tests.unit.extraction.conftest import ScriptedModel, no_progress

SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["number"],
    "properties": {"number": {"type": "string", "pattern": "^INV-"}},
}


def _config(**overrides: Any) -> ExtractionConfig:
    base: dict[str, Any] = {
        "instructions": "Find the invoice number.",
        "schema": SCHEMA,
        "example": None,
        "model": "m",
        "assembly_model": "m",
        "mode": "whole",
        "pages_per_batch": 3,
        "max_pages": 500,
        "concurrency": 4,
    }
    return ExtractionConfig(**{**base, **overrides})


@pytest.fixture
def json_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strict mode refused, so every call goes through the scripted model's text."""

    async def _refuse(*_a: Any, **_kw: Any) -> Reply:
        raise SchemaRejectedError("compiled grammar is too large")

    monkeypatch.setattr(runner, "ask_strict", _refuse)


async def test_whole_valid(json_only: None) -> None:
    model = ScriptedModel(['{"number": "INV-9"}'])
    result = await run_extraction("Invoice INV-9", _config(), build_model=lambda _n: model, progress=no_progress)  # pyright: ignore[reportArgumentType]
    assert result.as_output()["data"] == {"number": "INV-9"}
    assert result.valid is True and result.mode == "whole"
    assert "schema too large for strict mode; checked after generation instead" in result.warnings


async def test_whole_invalid_is_retried_once_then_passed_on(json_only: None) -> None:
    model = ScriptedModel(['{"number": "X"}', '{"number": "Y"}'])
    result = await run_extraction("doc", _config(), build_model=lambda _n: model, progress=no_progress)  # pyright: ignore[reportArgumentType]
    assert result.valid is False
    assert result.errors[0]["path"] == "/number"
    assert result.data == {"number": "Y"}
    assert "Problems" in model.prompts[1]


async def test_whole_retry_fixes_it(json_only: None) -> None:
    model = ScriptedModel(['{"number": "X"}', '{"number": "INV-1"}'])
    result = await run_extraction("doc", _config(), build_model=lambda _n: model, progress=no_progress)  # pyright: ignore[reportArgumentType]
    assert result.valid is True and result.errors == []


async def test_no_schema_returns_free_json_and_is_valid() -> None:
    model = ScriptedModel(['{"anything": 1}'])
    result = await run_extraction("doc", _config(schema=None), build_model=lambda _n: model, progress=no_progress)  # pyright: ignore[reportArgumentType]
    assert result.data == {"anything": 1} and result.valid is True


async def test_strict_mode_used_when_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def _strict(_model: Any, _prompt: str, schema: dict[str, Any]) -> Reply:
        seen.append(schema)
        return Reply({"number": "INV-3"}, False)

    monkeypatch.setattr(runner, "ask_strict", _strict)
    result = await run_extraction("doc", _config(), build_model=lambda _n: object(), progress=no_progress)  # pyright: ignore[reportArgumentType]
    assert result.valid is True
    assert "pattern" not in seen[0]["properties"]["number"]  # the model copy, not the original


async def test_cut_off_reply_fails(json_only: None) -> None:
    model = ScriptedModel(['{"number": "INV-1"'], stop="max_tokens")
    with pytest.raises(ExtractionFailed, match="too large"):
        await run_extraction("doc", _config(), build_model=lambda _n: model, progress=no_progress)  # pyright: ignore[reportArgumentType]


async def test_auto_picks_whole_below_the_cut_off(json_only: None) -> None:
    model = ScriptedModel(['{"number": "INV-1"}'])
    result = await run_extraction("short", _config(mode="auto"), build_model=lambda _n: model, progress=no_progress)  # pyright: ignore[reportArgumentType]
    assert result.mode == "whole"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_runner_whole.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement (whole mode; page mode added in Task 8)**

```python
"""Run one extraction: whole document, or page by page then assemble (ADR-0046)."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel

from src.extraction.calls import ReplyNotJsonError, SchemaRejectedError, ask_json, ask_strict
from src.extraction.pages import Page, estimate_tokens, page_range_label, split_pages
from src.extraction.prompts import (
    Guide,
    assemble_prompt,
    read_prompt,
    repair_prompt,
    whole_prompt,
)
from src.extraction.schema import check, model_copy

WHOLE_DOCUMENT_TOKENS = 50_000
STRICT_FALLBACK_WARNING = "schema too large for strict mode; checked after generation instead"

ModelFactory = Callable[[str], BaseChatModel]
Progress = Callable[[str], Awaitable[None]]


class ExtractionFailed(RuntimeError):
    """The step cannot produce a result (the message is shown to the user)."""


@dataclass(frozen=True)
class ExtractionConfig:
    instructions: str
    schema: dict[str, Any] | None
    example: Any | None
    model: str
    assembly_model: str
    mode: Literal["auto", "whole", "pages"]
    pages_per_batch: int
    max_pages: int
    concurrency: int


@dataclass
class ExtractionResult:
    data: Any
    valid: bool
    errors: list[dict[str, str]]
    warnings: list[str]
    mode: Literal["whole", "pages"]
    pages_total: int
    pages_read: int

    def as_output(self) -> dict[str, Any]:
        return {
            "data": self.data,
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "mode": self.mode,
            "pages": {"total": self.pages_total, "read": self.pages_read},
        }


@dataclass
class _Run:
    config: ExtractionConfig
    build_model: ModelFactory
    progress: Progress
    warnings: list[str] = field(default_factory=list[str])
    strict_ok: bool = True

    @property
    def guide(self) -> Guide:
        return Guide(self.config.instructions, self.config.schema, self.config.example)

    async def final(self, model_name: str, prompt: str, too_large: str) -> Any:
        """A call whose reply must follow the schema: strict when possible, else JSON."""
        model = self.build_model(model_name)
        schema = self.config.schema
        if schema is not None and self.strict_ok:
            try:
                reply = await ask_strict(model, prompt, model_copy(schema))
            except SchemaRejectedError:
                self.strict_ok = False
                self.warnings.append(STRICT_FALLBACK_WARNING)
                reply = await ask_json(model, prompt)
        else:
            reply = await ask_json(model, prompt)
        if reply.truncated:
            raise ExtractionFailed(too_large)
        return reply.data

    async def checked(
        self, model_name: str, data: Any, too_large: str
    ) -> tuple[Any, list[dict[str, str]]]:
        schema = self.config.schema
        if schema is None:
            return data, []
        errors = check(data, schema)
        if not errors:
            return data, []
        retried = await self.final(model_name, repair_prompt(self.guide, data, errors), too_large)
        return retried, check(retried, schema)


async def run_extraction(
    text: str, config: ExtractionConfig, *, build_model: ModelFactory, progress: Progress
) -> ExtractionResult:
    pages = split_pages(text)
    if len(pages) > config.max_pages:
        raise ExtractionFailed(
            f"document has {len(pages)} pages; the limit is {config.max_pages}"
        )
    mode = config.mode
    if mode == "auto":
        mode = "whole" if estimate_tokens(text) < WHOLE_DOCUMENT_TOKENS else "pages"
    run = _Run(config, build_model, progress)
    if mode == "whole":
        return await _whole(run, text, len(pages) or 1)
    return await _by_pages(run, pages)


async def _whole(run: _Run, text: str, total: int) -> ExtractionResult:
    too_large = "result too large for one reply"
    data = await run.final(run.config.model, whole_prompt(run.guide, text), too_large)
    data, errors = await run.checked(run.config.model, data, too_large)
    return ExtractionResult(data, not errors, errors, run.warnings, "whole", total, total)


async def _by_pages(run: _Run, pages: list[Page]) -> ExtractionResult:
    raise NotImplementedError  # Task 8


__all__ = [
    "WHOLE_DOCUMENT_TOKENS",
    "ExtractionConfig",
    "ExtractionFailed",
    "ExtractionResult",
    "run_extraction",
]
```

In this task, import only what whole mode uses: drop `asyncio`, `ReplyNotJsonError`, `Page`, `page_range_label` and `read_prompt`/`assemble_prompt` from the imports above (ruff would flag them as unused), and type `_by_pages`'s `pages` parameter as `list[Any]`. Task 8 adds `asyncio`, `Page`, `page_range_label`, `read_prompt` and `assemble_prompt` back with the code that uses them. `ReplyNotJsonError` is never needed in the runner.

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_runner_whole.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/extraction/runner.py tests/unit/extraction/conftest.py tests/unit/extraction/test_runner_whole.py
git commit -m "Run whole-document extraction with schema checking and one retry

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Runner — page-by-page reading and assembly

**Files:**
- Modify: `src/extraction/runner.py` (`_by_pages`)
- Test: `tests/unit/extraction/test_runner_pages.py`

- [ ] **Step 1: Write the failing tests**

```python
import asyncio
from typing import Any

import pytest

from src.conversion.pdf_pages import PAGE_MARKER
from src.extraction import runner
from src.extraction.calls import Reply, SchemaRejectedError
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
from tests.unit.extraction.conftest import ScriptedModel, no_progress


def _doc(n: int) -> str:
    return "\n\n".join(f"{PAGE_MARKER.format(page=i, count=n)}\nline {i}" for i in range(1, n + 1))


def _config(**overrides: Any) -> ExtractionConfig:
    base: dict[str, Any] = {
        "instructions": "", "schema": None, "example": None, "model": "read",
        "assembly_model": "assemble", "mode": "pages", "pages_per_batch": 2,
        "max_pages": 500, "concurrency": 2,
    }
    return ExtractionConfig(**{**base, **overrides})


class _ByName:
    """One scripted model per model name; reading replies answer by page content."""

    def __init__(self, assemble: list[str], fail_pages: set[int] | None = None) -> None:
        self.assembler = ScriptedModel(assemble)
        self.read_prompts: list[str] = []
        self.fail_pages = fail_pages or set()
        self.in_flight = 0
        self.peak = 0

    def __call__(self, name: str) -> Any:
        return self.assembler if name == "assemble" else self

    async def ainvoke(self, messages: Any, *_a: Any, **_kw: Any) -> Any:
        from langchain_core.messages import AIMessage

        prompt: str = messages[0].content
        self.read_prompts.append(prompt)
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(0)
        self.in_flight -= 1
        extract_part = prompt.split("## Pages to extract", 1)[1]
        if any(f"line {p}" in extract_part for p in self.fail_pages):
            raise RuntimeError("provider error")
        return AIMessage(content=[{"type": "text", "text": '{"seen": true}'}], response_metadata={})


async def test_reads_in_batches_with_context_page_and_assembles_in_order() -> None:
    models = _ByName(['{"merged": true}'])
    result = await run_extraction(_doc(5), _config(), build_model=models, progress=no_progress)
    assert result.data == {"merged": True} and result.mode == "pages"
    assert (result.pages_total, result.pages_read) == (5, 5)
    assert len(models.read_prompts) == 3  # 2 + 2 + 1
    second = next(p for p in models.read_prompts if "pages 3–4" in p)
    assert "line 2" in second.split("## Pages to extract")[0]  # context page
    assembled = models.assembler.prompts[0]
    assert assembled.index("pages 1–2") < assembled.index("pages 3–4") < assembled.index("page 5")


async def test_concurrency_is_bounded() -> None:
    models = _ByName(['{"ok": 1}'])
    await run_extraction(_doc(12), _config(concurrency=2), build_model=models, progress=no_progress)
    assert models.peak <= 2


async def test_a_batch_failing_twice_is_skipped_with_a_warning() -> None:
    models = _ByName(['{"ok": 1}'], fail_pages={3})
    result = await run_extraction(_doc(4), _config(), build_model=models, progress=no_progress)
    assert result.pages_read == 2
    assert "pages 3–4 could not be read" in result.warnings


async def test_every_batch_failing_fails_the_step() -> None:
    models = _ByName([], fail_pages={1, 2})
    with pytest.raises(ExtractionFailed, match="could be read"):
        await run_extraction(_doc(2), _config(), build_model=models, progress=no_progress)


async def test_over_the_page_cap_fails_before_any_call() -> None:
    models = _ByName([])
    with pytest.raises(ExtractionFailed, match="limit is 3"):
        await run_extraction(_doc(4), _config(max_pages=3), build_model=models, progress=no_progress)
    assert models.read_prompts == []


async def test_progress_messages() -> None:
    seen: list[str] = []

    async def progress(message: str) -> None:
        seen.append(message)

    await run_extraction(_doc(3), _config(), build_model=_ByName(['{"a": 1}']), progress=progress)
    assert "Reading pages 1–2 of 3" in seen and seen[-1] == "Assembling"


async def test_assembly_is_checked_and_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _refuse(*_a: Any, **_kw: Any) -> Reply:
        raise SchemaRejectedError("grammar")

    monkeypatch.setattr(runner, "ask_strict", _refuse)
    schema = {"type": "object", "required": ["total"]}
    models = _ByName(['{"nope": 1}', '{"total": 5}'])
    result = await run_extraction(_doc(2), _config(schema=schema), build_model=models, progress=no_progress)
    assert result.valid is True and result.data == {"total": 5}


async def test_auto_picks_pages_above_the_cut_off() -> None:
    big = _doc(2) + "\n" + "x" * 210_000
    models = _ByName(['{"a": 1}'])
    result = await run_extraction(big, _config(mode="auto"), build_model=models, progress=no_progress)
    assert result.mode == "pages"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_runner_pages.py -v`
Expected: FAIL with `NotImplementedError`.

- [ ] **Step 3: Implement `_by_pages`**

Replace the stub in `src/extraction/runner.py`:

```python
async def _by_pages(run: _Run, pages: list[Page]) -> ExtractionResult:
    if not pages:
        raise ExtractionFailed("the document is empty")
    size = run.config.pages_per_batch
    batches = [pages[i : i + size] for i in range(0, len(pages), size)]
    gate = asyncio.Semaphore(run.config.concurrency)
    total = len(pages)
    reader = run.build_model(run.config.model)

    async def read(index: int, batch: list[Page]) -> tuple[str, Any] | None:
        start = index * size
        context = pages[start - 1] if start > 0 else None
        label = page_range_label(batch)
        async with gate:
            await run.progress(f"Reading {label} of {total}")
            prompt = read_prompt(run.guide, context, batch)
            for _attempt in range(2):
                try:
                    reply = await ask_json(reader, prompt)
                except Exception:  # noqa: BLE001 — any failure: one retry, then skip the batch
                    continue
                if not reply.truncated:
                    return label, reply.data
        run.warnings.append(f"{label} could not be read")
        return None

    results = await asyncio.gather(*(read(i, b) for i, b in enumerate(batches)))
    fragments = [r for r in results if r is not None]
    if not fragments:
        raise ExtractionFailed("none of the document's pages could be read")
    read_count = sum(len(b) for b, r in zip(batches, results, strict=True) if r is not None)

    await run.progress("Assembling")
    too_large = "result too large to assemble in one pass"
    model = run.config.assembly_model
    data = await run.final(model, assemble_prompt(run.guide, fragments), too_large)
    data, errors = await run.checked(model, data, too_large)
    return ExtractionResult(data, not errors, errors, run.warnings, "pages", total, read_count)
```

Also restore the imports Task 7 left out (`asyncio`, `Page`, `page_range_label`, `read_prompt`, `assemble_prompt`) and type `pages` as `list[Page]` again.

Note: `asyncio.gather` returns results in submission order, so `fragments` are in page order even though batches finish out of order. Warnings for skipped batches are appended as they happen and need no sorting.

- [ ] **Step 4: Run both runner suites**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/extraction/runner.py tests/unit/extraction/test_runner_pages.py
git commit -m "Read long documents in parallel batches, then assemble one result

Each batch sees the page before it as context; a batch that fails twice is
skipped with a warning; the assembly is checked and retried like a whole read.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: `node_progress` event

**Files:**
- Modify: `src/engine/events.py` (`EventType`)
- Create: `src/engine/progress.py`
- Test: `tests/unit/engine/test_progress.py`

- [ ] **Step 1: Write the failing tests**

```python
from typing import Any

import pytest

from src.engine import progress as progress_mod
from src.engine.context import set_current_event_bus, set_current_execution_id, set_current_node_id
from src.engine.progress import emit_node_progress


class _Store:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def append(self, event: Any) -> int:
        self.events.append(event)
        return len(self.events)


async def test_emits_node_progress_with_node_id(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _Store()
    notified: list[Any] = []

    async def _notify(execution_id: str, *, seq: int) -> None:
        notified.append((execution_id, seq))

    monkeypatch.setattr(progress_mod, "notify_execution_event", _notify)
    set_current_event_bus(store)  # pyright: ignore[reportArgumentType]
    set_current_execution_id("exec-1")
    set_current_node_id("extract_1")
    try:
        await emit_node_progress("Reading pages 1–3 of 9")
    finally:
        set_current_event_bus(None)
        set_current_execution_id(None)
    event = store.events[0]
    assert event.type == "node_progress"
    assert event.as_json()["nodeId"] == "extract_1"
    assert event.as_json()["message"] == "Reading pages 1–3 of 9"
    assert notified == [("exec-1", 1)]


async def test_no_execution_no_event() -> None:
    set_current_execution_id(None)
    await emit_node_progress("ignored")  # must not raise


async def test_store_failure_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Broken:
        async def append(self, _event: Any) -> int:
            raise RuntimeError("db down")

    set_current_event_bus(_Broken())  # pyright: ignore[reportArgumentType]
    set_current_execution_id("exec-1")
    set_current_node_id("extract_1")
    try:
        await emit_node_progress("x")
    finally:
        set_current_event_bus(None)
        set_current_execution_id(None)
```

Check `set_current_node_id`'s return (a reset token) — the test ignores it; the context var is task-local in pytest-asyncio, so no reset is needed.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/engine/test_progress.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement**

In `src/engine/events.py`, add `"node_progress",` to `EventType` after `"node_started",`.

`src/engine/progress.py`:

```python
"""Progress from inside a running step ("Reading pages 31–33 of 107").

Never raises: progress is informational, and losing one update must not fail a
step that is doing real, possibly expensive work.
"""

import logging

from src.engine.context import (
    get_current_event_bus,
    get_current_execution_id,
    get_current_node_id,
)
from src.engine.events import ExecutionEvent
from src.engine.events_notify import notify_execution_event

logger = logging.getLogger(__name__)


async def emit_node_progress(message: str) -> None:
    execution_id = get_current_execution_id()
    node_id = get_current_node_id()
    store = get_current_event_bus()
    if execution_id is None or node_id is None or store is None:
        return
    event = ExecutionEvent(
        type="node_progress",
        execution_id=execution_id,
        payload={"nodeId": node_id, "message": message},
    )
    try:
        seq = await store.append(event)
        await notify_execution_event(execution_id, seq=seq)
    except Exception:
        logger.exception("Failed to persist node_progress for execution %s", execution_id)


__all__ = ["emit_node_progress"]
```

Confirm `notify_execution_event`'s signature matches `(execution_id, seq=seq)` as used in `src/engine/events_wrapper.py`'s `_persist_and_notify`; adjust the test's fake if it differs.

- [ ] **Step 4: Run tests and the event suites**

Run: `.venv/Scripts/python -m pytest tests/unit/engine -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/engine/events.py src/engine/progress.py tests/unit/engine/test_progress.py
git commit -m "Add a node_progress event for updates from inside a running step

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Extract executor — the `v2` path

**Files:**
- Modify: `src/executors/extract.py`
- Test: `tests/unit/executors/test_extract_executor_v2.py`

- [ ] **Step 1: Write the failing tests**

```python
from typing import Any

import pytest

from src.engine.state import initial_state
from src.engine.workflow import ExtractNode
from src.executors import extract as extract_mod
from src.executors.extract import ExtractExecutor, ExtractNodeError
from src.extraction.runner import ExtractionConfig, ExtractionResult


def _node(**data: Any) -> ExtractNode:
    return ExtractNode.model_validate(
        {"id": "extract_1", "type": "extract", "position": {"x": 0, "y": 0},
         "data": {"label": "E", "outputShape": "v2", **data}}
    )


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    async def _run(text: str, config: ExtractionConfig, **_kw: Any) -> ExtractionResult:
        seen["text"], seen["config"] = text, config
        return ExtractionResult({"n": 1}, True, [], [], "whole", 1, 1)

    monkeypatch.setattr(extract_mod, "run_extraction", _run)
    return seen


async def test_v2_output_shape(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["doc"] = "Invoice INV-1"
    delta = await ExtractExecutor(_node(input="{{doc}}")).arun(state)
    out = delta["node_results"]["extract_1"]["output"]
    assert out == {"data": {"n": 1}, "valid": True, "errors": [], "warnings": [],
                   "mode": "whole", "pages": {"total": 1, "read": 1}}
    assert delta["variables"]["lastOutput"] == out
    assert captured["text"] == "Invoice INV-1"


async def test_v2_config_from_step_and_settings(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    await ExtractExecutor(
        _node(instructions="Rules", exampleOutput='{"n": 0}', documentMode="pages",
              pagesPerBatch=5, jsonSchema={"type": "object"})
    ).arun(state)
    config: ExtractionConfig = captured["config"]
    assert config.instructions == "Rules" and config.example == {"n": 0}
    assert config.mode == "pages" and config.pages_per_batch == 5
    assert config.model == "anthropic/claude-sonnet-5-5"
    assert config.assembly_model == config.model
    assert config.max_pages == 500 and config.concurrency == 4


async def test_v2_bad_example_fails_clearly(captured: dict[str, Any]) -> None:
    state = initial_state()
    state["variables"]["lastOutput"] = "doc"
    with pytest.raises(ExtractNodeError, match="example output"):
        await ExtractExecutor(_node(exampleOutput="{not json")).arun(state)


async def test_v2_empty_document_fails(captured: dict[str, Any]) -> None:
    with pytest.raises(ExtractNodeError, match="empty input"):
        await ExtractExecutor(_node()).arun(initial_state())
```

Also add to the existing `tests/unit/executors/test_extract_executor.py`:

```python
async def test_old_steps_keep_the_old_prompt_and_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without outputShape the step behaves exactly as before ADR-0046."""
    captured: dict[str, Any] = {}
    from src.llm import providers
    from src.llm import structured_output as so

    async def _fake_invoke(_model: Any, messages: Any, **_kw: Any) -> dict[str, Any]:
        captured["prompt"] = messages[0].content
        return {"title": "x"}

    monkeypatch.setattr(so, "structured_invoke", _fake_invoke)
    monkeypatch.setattr(providers, "build_chat_model", lambda name, **_kw: captured.setdefault("model", name))
    node = _extract_node(input="Hello", jsonSchema={"type": "object"})
    delta = await ExtractExecutor(node).arun(initial_state())
    assert captured["prompt"] == "Extract structured data from:\n\nHello"
    assert captured["model"] == "anthropic/claude-haiku-4-5-20251001"
    assert delta["variables"]["lastOutput"] == {"title": "x"}
```

- [ ] **Step 2: Run to verify the v2 tests fail**

Run: `.venv/Scripts/python -m pytest tests/unit/executors/test_extract_executor_v2.py tests/unit/executors/test_extract_executor.py -v`
Expected: v2 tests FAIL (output is the legacy shape); the legacy test PASSES already.

- [ ] **Step 3: Implement**

In `src/executors/extract.py`:
- Add imports:

```python
from src.config import get_settings
from src.engine.progress import emit_node_progress
from src.extraction.runner import ExtractionConfig, ExtractionFailed, run_extraction
```

- Add the constant `DEFAULT_DOCUMENT_MODEL = "anthropic/claude-sonnet-5-5"` below `DEFAULT_EXTRACT_MODEL` (and to `__all__`).
- Rename the body of `arun` after the empty-input check into `async def _legacy(self, input_text: str) -> dict[str, Any]` unchanged, and make `arun`:

```python
    async def arun(self, state: WorkflowStateDict) -> dict[str, Any]:
        template = self.node.data.input_text or "{{lastOutput}}"
        input_text = substitute(template, state)
        if not input_text.strip():
            raise ExtractNodeError(f"extract node {self.node.id!r} has empty input")
        if self.node.data.output_shape != "v2":
            return await self._legacy(input_text)
        return await self._document(input_text)

    async def _document(self, text: str) -> dict[str, Any]:
        data = self.node.data
        example: Any = None
        if data.example_output and data.example_output.strip():
            try:
                example = json.loads(data.example_output)
            except json.JSONDecodeError as exc:
                raise ExtractNodeError(
                    f"extract node {self.node.id!r}: the example output is not valid JSON"
                ) from exc
        model = data.model or DEFAULT_DOCUMENT_MODEL
        settings = get_settings()
        config = ExtractionConfig(
            instructions=data.instructions or "",
            schema=data.json_schema,
            example=example,
            model=model,
            assembly_model=data.assembly_model or model,
            mode=data.document_mode,
            pages_per_batch=data.pages_per_batch,
            max_pages=settings.extract_max_pages,
            concurrency=settings.extract_read_concurrency,
        )
        langsmith = get_current_langsmith()
        try:
            result = await run_extraction(
                text,
                config,
                build_model=lambda name: _providers.build_chat_model(
                    name, langsmith_config=langsmith
                ),
                progress=emit_node_progress,
            )
        except ExtractionFailed as exc:
            raise ExtractNodeError(f"extract node {self.node.id!r}: {exc}") from exc
        output = result.as_output()
        return {
            "variables": {"lastOutput": output},
            "current_node_id": self.node.id,
            "node_results": {
                self.node.id: {
                    "node_id": self.node.id,
                    "status": "completed",
                    "input": {"input": text[:200]},
                    "output": output,
                }
            },
        }
```

- [ ] **Step 4: Run tests**

Run: `.venv/Scripts/python -m pytest tests/unit/executors -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/executors/extract.py tests/unit/executors/test_extract_executor_v2.py tests/unit/executors/test_extract_executor.py
git commit -m "Run upgraded Extract steps through the document extraction runner

Steps without outputShape keep the old prompt, default model and output.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Save warning and run refusal for bad Extract settings

**Files:**
- Create: `src/extraction/config_check.py`
- Modify: `src/engine/graph_builder.py` (`validate_workflow_runnable`)
- Modify: `src/api/_runnable.py` (`RunnableWarning.code`, `runnable_warnings`)
- Modify: `src/api/workflows.py` (`WorkflowWarning.code`)
- Test: `tests/unit/extraction/test_config_check.py`, `tests/unit/api/test_extract_config_gate.py`

- [ ] **Step 1: Write the failing tests**

`tests/unit/extraction/test_config_check.py`:

```python
from typing import Any

from src.engine.workflow import Workflow
from src.extraction.config_check import find_extract_config_problems


def _wf(**extract: Any) -> Workflow:
    return Workflow.model_validate(
        {
            "name": "w",
            "nodes": [
                {"id": "start", "type": "start", "position": {"x": 0, "y": 0}, "data": {"label": "Start"}},
                {"id": "x", "type": "extract", "position": {"x": 0, "y": 0},
                 "data": {"label": "Read invoice", "outputShape": "v2", **extract}},
                {"id": "end", "type": "end", "position": {"x": 0, "y": 0}, "data": {"label": "End"}},
            ],
            "edges": [{"id": "a", "source": "start", "target": "x"}, {"id": "b", "source": "x", "target": "end"}],
        }
    )


def test_invalid_schema_blocks() -> None:
    (problem,) = find_extract_config_problems(_wf(jsonSchema={"type": "strnig"}))
    assert problem.blocking and "Read invoice" in problem.message and "schema" in problem.message


def test_invalid_example_blocks() -> None:
    (problem,) = find_extract_config_problems(_wf(exampleOutput="{nope"))
    assert problem.blocking and "example" in problem.message


def test_example_not_matching_schema_only_advises() -> None:
    (problem,) = find_extract_config_problems(
        _wf(jsonSchema={"type": "object", "required": ["n"]}, exampleOutput="{}")
    )
    assert not problem.blocking


def test_old_steps_are_not_checked() -> None:
    wf = _wf(jsonSchema={"type": "strnig"})
    wf.nodes[1].data.output_shape = None  # pyright: ignore[reportAttributeAccessIssue]
    assert find_extract_config_problems(wf) == []


def test_good_settings_have_no_problems() -> None:
    assert find_extract_config_problems(
        _wf(jsonSchema={"type": "object"}, exampleOutput='{"n": 1}')
    ) == []
```

`tests/unit/api/test_extract_config_gate.py` — follow the fixture style of the existing gate tests (find them with `grep -rln "refuse_unrunnable\|missing_branch" tests/unit/api | head`); the two assertions are:

```python
from typing import Any

import pytest

from src.engine.graph_builder import WorkflowValidationError, validate_workflow_runnable
from src.api._runnable import runnable_warnings
from tests.unit.extraction.test_config_check import _wf


class _Row:
    def __init__(self, wf: Any) -> None:
        self.name, self.nodes, self.edges = wf.name, [n.model_dump(by_alias=True) for n in wf.nodes], [e.model_dump(by_alias=True) for e in wf.edges]


def test_bad_schema_is_a_blocking_save_warning() -> None:
    warnings = runnable_warnings(_Row(_wf(jsonSchema={"type": "strnig"})))
    assert [(w.code, w.blocking) for w in warnings] == [("extract_config", True)]


def test_bad_schema_refuses_to_run() -> None:
    with pytest.raises(WorkflowValidationError, match="schema"):
        validate_workflow_runnable(_wf(jsonSchema={"type": "strnig"}))
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/extraction/test_config_check.py tests/unit/api/test_extract_config_gate.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement**

`src/extraction/config_check.py`:

```python
"""Problems with upgraded Extract steps' settings, for save warnings and the run gate."""

import json
from typing import NamedTuple

from src.engine.workflow import Workflow
from src.extraction.schema import check, schema_problem


class ExtractConfigProblem(NamedTuple):
    node_id: str
    message: str
    blocking: bool


def find_extract_config_problems(workflow: Workflow) -> list[ExtractConfigProblem]:
    problems: list[ExtractConfigProblem] = []
    for node in workflow.nodes:
        if node.type != "extract" or node.data.output_shape != "v2":
            continue
        name = node.data.label or node.id
        schema = node.data.json_schema
        bad_schema = schema_problem(schema) if schema else None
        if bad_schema:
            problems.append(ExtractConfigProblem(
                node.id, f'Step "{name}": the output schema is not a valid JSON Schema: {bad_schema}', True
            ))
        text = node.data.example_output
        if not text or not text.strip():
            continue
        try:
            example = json.loads(text)
        except json.JSONDecodeError:
            problems.append(ExtractConfigProblem(
                node.id, f'Step "{name}": the example output is not valid JSON.', True
            ))
            continue
        if schema and not bad_schema and check(example, schema):
            problems.append(ExtractConfigProblem(
                node.id, f'Step "{name}": the example output does not match the output schema.', False
            ))
    return problems


__all__ = ["ExtractConfigProblem", "find_extract_config_problems"]
```

In `src/engine/graph_builder.py`, `validate_workflow_runnable`, change the `problems` line to:

```python
    from src.extraction.config_check import find_extract_config_problems

    problems = [
        *collect_missing_branches(workflow),
        *collect_barrier_refusals(workflow),
        *(p.message for p in find_extract_config_problems(workflow) if p.blocking),
    ]
```

(Import inside the function only if a module-level import creates a cycle; try module level first and run the test suite.)

In `src/api/_runnable.py`: add `"extract_config"` to `RunnableWarning.code`'s `Literal`, import `find_extract_config_problems`, and append to the list returned by `runnable_warnings`:

```python
        *(
            RunnableWarning(p.node_id, "extract_config", None, p.message, p.blocking)
            for p in find_extract_config_problems(workflow)
        ),
```

In `src/api/workflows.py`, add `"extract_config",` to `WorkflowWarning.code`'s `Literal`, and add to the comment above it: "extract_config blocks when an upgraded Extract step's schema or example is invalid, and only advises when the example does not match the schema."

- [ ] **Step 4: Run the API and engine suites**

Run: `.venv/Scripts/python -m pytest tests/unit/api tests/unit/engine tests/unit/extraction -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/extraction/config_check.py src/engine/graph_builder.py src/api/_runnable.py src/api/workflows.py tests/unit/extraction/test_config_check.py tests/unit/api/test_extract_config_gate.py
git commit -m "Warn on save and refuse to run an Extract step with an invalid schema or example

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: AI Builder knows the new Extract

**Files:**
- Modify: `src/builder/node_catalog.py` (`NODE_PURPOSES["extract"]`)
- Modify: `src/builder/builder_tools.py` (`create_node`)
- Test: `tests/unit/builder/test_builder_extract.py`

- [ ] **Step 1: Write the failing tests**

```python
from src.builder.node_catalog import NODE_PURPOSES


def test_purpose_describes_document_extraction() -> None:
    purpose = NODE_PURPOSES["extract"]
    for word in ("instructions", "schema", "long documents"):
        assert word in purpose
```

For `create_node`, find how existing tests build a `BuilderContext` and call tools (`grep -n "make_builder_tools" tests/unit/builder/*.py | head`) and add, in the same style:

```python
def test_new_extract_nodes_get_the_document_shape() -> None:
    ctx = _context()  # the helper the existing builder-tool tests use
    tools = {t.name: t for t in make_builder_tools(ctx)}
    tools["create_node"].invoke({"node_type": "extract", "node_id": "x", "label": "Read", "data": {}})
    assert ctx.draft.nodes["x"].data.output_shape == "v2"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/unit/builder/test_builder_extract.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement**

`node_catalog.py`:

```python
    "extract": (
        "pull structured data out of a document: plain-language instructions, a JSON Schema for "
        "the result and an optional example; reads long documents page by page and assembles "
        "one result; output is {data, valid, errors, warnings, mode, pages}, so later steps use "
        "{{<id>.data...}} and can branch on {{<id>.valid}}"
    ),
```

`builder_tools.py`, inside `create_node`, before `_try_build_node`:

```python
        payload = {"label": label, **data}
        if node_type == "extract":
            payload.setdefault("outputShape", "v2")
```

- [ ] **Step 4: Run the builder suite and the step-reference suite**

Run: `.venv/Scripts/python -m pytest tests/unit/builder tests/unit/documents -q`
Expected: all PASS (the step reference is generated from these models and purposes; if a snapshot test of the reference exists, update its expected text to the new purpose line).

- [ ] **Step 5: Commit**

```bash
git add src/builder/node_catalog.py src/builder/builder_tools.py tests/unit/builder/test_builder_extract.py
git commit -m "Teach the AI Builder the document Extract step

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: Frontend

**Files:**
- Modify: `frontend/lib/ws.ts`, `frontend/components/composer/execution-progress.tsx`
- Create: `frontend/components/composer/canvas/node-panels/model-picker.tsx`
- Create: `frontend/components/composer/canvas/node-panels/load-from-file.tsx`
- Modify: `frontend/components/composer/canvas/node-panels/extract.tsx`
- Modify: `frontend/components/composer/canvas/workflow-canvas.tsx` (drop handler, ~line 550)
- Modify: `frontend/lib/workflow-warnings.ts`
- Modify: `frontend/lib/api/generated/schema.ts` (regenerate)
- Test: `frontend/components/composer/canvas/node-panels/extract.test.tsx`, `load-from-file.test.tsx`, `frontend/components/composer/execution-progress.test.tsx` (extend if it exists)

Frontend commands run from `frontend/` with Node 24: `npx vitest run <file>`, `npx tsc --noEmit`, `npx eslint <files>`, `npx prettier --check <files>`. Vitest on Windows needs the uppercase drive path (`D:\GitHub\composer\frontend`).

- [ ] **Step 1: Progress event**

`ws.ts`: add `| "node_progress"` to `ComposerEvent["type"]`.

`execution-progress.tsx`: add `progress?: string` to the node row type, handle the event, and render it under the step name:

```tsx
      if (ev.type === "node_progress") {
        const e = ev as unknown as { nodeId: string; message: string };
        setNodes((prev) =>
          prev.map((n) => (n.nodeId === e.nodeId ? { ...n, progress: e.message } : n))
        );
      }
```

```tsx
              {n.status === "running" && n.progress && (
                <div className="text-xs text-muted-foreground">{n.progress}</div>
              )}
```

Test (extend the existing `execution-progress` test, mocking `subscribeExecution` the way it already does): emit `node_started` then `node_progress` with `message: "Reading pages 1–3 of 9"` and assert the text is visible; then `node_completed` and assert it is gone.

- [ ] **Step 2: `LoadFromFile`**

```tsx
"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";

const MAX_BYTES = 1024 * 1024;

/** Reads a local text file into a box. Nothing is uploaded; the text is saved with the workflow. */
export function LoadFromFile({
  accept,
  onLoad,
  label = "Load from file",
}: {
  accept: string;
  onLoad: (text: string) => void;
  label?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);

  async function handle(file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_BYTES) {
      setError("That file is over 1 MB. Workflows are limited to 1 MB in total.");
      return;
    }
    setError(null);
    onLoad(await file.text());
  }

  return (
    <div className="flex items-center gap-2">
      <Button type="button" variant="outline" size="sm" onClick={() => input.current?.click()}>
        {label}
      </Button>
      <input
        ref={input}
        type="file"
        accept={accept}
        className="hidden"
        aria-label={label}
        onChange={(e) => {
          void handle(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
```

Tests (`load-from-file.test.tsx`): uploading a small `File(["hello"], "a.md")` via `userEvent.upload` calls `onLoad("hello")`; a file whose `size` is over 1 MB (`new File([new Uint8Array(1024 * 1024 + 1)], "big.md")`) shows the 1 MB message and does not call `onLoad`.

- [ ] **Step 3: `ModelPicker`**

A provider + model dropdown that keeps the provider in local state and writes only the combined `model` string (Extract's data model forbids extra keys, so it must never write `provider`). Move `PROVIDER_OPTIONS` and `providerFromModel` out of `agent.tsx` into this file and import them back into `agent.tsx` (no behaviour change for Agent).

```tsx
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { listEnabledLlmModels } from "@/lib/api/llm-models";

// export const PROVIDER_OPTIONS = ... (moved verbatim from agent.tsx)
// export function providerFromModel(...) ... (moved verbatim from agent.tsx)

export function ModelPicker({
  id,
  label,
  value,
  onChange,
  emptyHint,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (model: string) => void;
  emptyHint: string;
}) {
  const [provider, setProvider] = useState(() => providerFromModel(value));
  const { data: models = [], isLoading } = useQuery({
    queryKey: ["llm-models", provider],
    queryFn: () => listEnabledLlmModels(provider),
    enabled: Boolean(provider),
  });
  const options = models.map((m) => ({
    value: `${provider}/${m.modelId}`,
    label: m.label ? `${m.label} (${m.modelId})` : m.modelId,
  }));
  const missing =
    !isLoading && Boolean(value) && options.length > 0 && !options.some((o) => o.value === value);
  const shown = missing
    ? [{ value, label: `${value.split("/").pop()} (unavailable — pick a replacement)` }, ...options]
    : options;

  return (
    <div className="space-y-2">
      <Label htmlFor={`${id}-provider`}>{label}</Label>
      <NativeSelect
        id={`${id}-provider`}
        value={provider}
        onValueChange={(v) => {
          setProvider(v);
          onChange("");
        }}
        options={PROVIDER_OPTIONS}
        placeholder="Select provider"
      />
      {provider &&
        (isLoading ? (
          <p className="text-xs text-muted-foreground">Loading models…</p>
        ) : (
          <NativeSelect
            id={id}
            value={value}
            onValueChange={onChange}
            options={shown}
            placeholder="Select model"
          />
        ))}
      {!value && <p className="text-xs text-muted-foreground">{emptyHint}</p>}
      {missing && (
        <p className="text-xs text-destructive">
          This model is no longer available. Pick a replacement, or the next run will fail.
        </p>
      )}
    </div>
  );
}
```

Run the existing Agent panel tests after the move: `npx vitest run components/composer/canvas/node-panels/agent.test.tsx` — expected PASS.

- [ ] **Step 4: The Extract panel**

Rewrite `extract.tsx`. Keep the existing `stringifySchema`, `parseSchema` and legacy-field migration `useEffect` unchanged. The component body:

```tsx
  const upgraded = data.outputShape === "v2";
  const mode = (data.documentMode as string) ?? "auto";
  const [exampleError, setExampleError] = useState<string | null>(null);

  function handleExampleChange(text: string) {
    onChange({ exampleOutput: text || undefined });
    if (!text.trim()) return setExampleError(null);
    try {
      JSON.parse(text);
      setExampleError(null);
    } catch {
      setExampleError("Invalid JSON.");
    }
  }

  if (!upgraded) {
    return (
      <div className="space-y-4">
        <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
          <p>
            This step uses the old output. Upgrade to get instructions, long-document reading and
            schema checks. Steps that use this step&apos;s output will need <code>.data</code>{" "}
            added; saving shows which.
          </p>
          <Button size="sm" className="mt-2" onClick={() => onChange({ outputShape: "v2" })}>
            Upgrade
          </Button>
        </div>
        {/* the existing three fields (Input, Output schema, Model) unchanged */}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Document: the existing Input field, label changed to "Document" */}
      <div className="space-y-2">
        <Label htmlFor="extract-instructions">Instructions</Label>
        <Textarea
          id="extract-instructions"
          value={(data.instructions as string) ?? ""}
          onChange={(e) => onChange({ instructions: e.target.value || undefined })}
          rows={8}
          placeholder="What to extract, what to skip, and how to handle unusual cases."
        />
        <LoadFromFile accept=".md,.txt" onLoad={(t) => onChange({ instructions: t })} />
        {!data.instructions && (
          <p className="text-xs text-muted-foreground">Results are better with instructions.</p>
        )}
      </div>
      {/* Output schema: the existing textarea and error, plus: */}
      <LoadFromFile accept=".json" onLoad={(t) => handleSchemaChange(t)} />
      <div className="space-y-2">
        <Label htmlFor="extract-example">Example output (optional)</Label>
        <Textarea
          id="extract-example"
          value={(data.exampleOutput as string) ?? ""}
          onChange={(e) => handleExampleChange(e.target.value)}
          rows={6}
          className="font-mono text-xs"
          aria-invalid={exampleError !== null}
        />
        {exampleError && <p className="text-xs text-destructive">{exampleError}</p>}
        <LoadFromFile accept=".json" onLoad={handleExampleChange} />
      </div>
      <ModelPicker
        id="extract-model"
        label="Model"
        value={(data.model as string) ?? ""}
        onChange={(m) => onChange({ model: m || undefined })}
        emptyHint="Leave empty to use Claude Sonnet 5.5."
      />
      <div className="space-y-2">
        <Label htmlFor="extract-mode">Long documents</Label>
        <NativeSelect
          id="extract-mode"
          value={mode}
          onValueChange={(v) => onChange({ documentMode: v })}
          options={[
            { value: "auto", label: "Automatic" },
            { value: "whole", label: "Whole document" },
            { value: "pages", label: "Page by page" },
          ]}
        />
      </div>
      {mode !== "whole" && (
        <details>
          <summary className="cursor-pointer text-sm">Advanced</summary>
          <div className="mt-3 space-y-4">
            <ModelPicker
              id="extract-assembly-model"
              label="Assembly model"
              value={(data.assemblyModel as string) ?? ""}
              onChange={(m) => onChange({ assemblyModel: m || undefined })}
              emptyHint="Leave empty to use the Model above."
            />
            <div className="space-y-2">
              <Label htmlFor="extract-batch">Pages per batch</Label>
              <Input
                id="extract-batch"
                type="number"
                min={1}
                max={10}
                value={(data.pagesPerBatch as number) ?? 3}
                onChange={(e) => onChange({ pagesPerBatch: Number(e.target.value) || 3 })}
              />
            </div>
          </div>
        </details>
      )}
    </div>
  );
```

Factor the existing Input / schema / model JSX into small local components (`DocumentField`, `SchemaField`, `LegacyModelField`) so both branches reuse them instead of duplicating JSX.

Tests (`extract.test.tsx`, extend the existing file):
- an old step (no `outputShape`) shows the banner and the three old fields; clicking **Upgrade** calls `onChange({ outputShape: "v2" })`;
- an upgraded step shows Instructions, Output schema, Example output, Model, Long documents;
- **Advanced** is present for `auto` and `pages` and absent for `whole`;
- typing `{nope` in Example output shows "Invalid JSON.";
- *Load from file* on Instructions calls `onChange` with the file text;
- `ModelPicker` never calls `onChange` with a `provider` key (assert every `onChange` patch's keys ⊆ the ExtractNodeData field set).
Mock `listEnabledLlmModels` as `agent.test.tsx` does.

- [ ] **Step 5: New Extract steps start upgraded**

In `workflow-canvas.tsx`'s drop handler (the branch at ~line 550 that sets `data: { label: dragData.label }`):

```tsx
        data:
          dragData.type === "extract"
            ? { label: dragData.label, outputShape: "v2" }
            : { label: dragData.label },
```

(Use the actual variable that holds the dropped node type in that handler.) Add a canvas test if one covers drops; otherwise cover it in Task 15's manual check.

- [ ] **Step 6: Blocking warning code and generated types**

`extract_config` is blocking or advisory per warning, so the frontend must read the server's flag instead of a fixed code list:

- `src/api/workflows.py`: add `blocking: bool = True` to `WorkflowWarning`; in `_to_workflow_read` pass `blocking=m.blocking` from each `RunnableWarning`; `_unknown_variable_warnings` sets `blocking=False`.
- `tests/unit/api/test_extract_config_gate.py`: add a test that a workflow read for the bad-example-mismatch case carries `blocking: false` and the invalid-schema case `blocking: true`.
- `workflow-warnings.ts`:

```ts
export function blocksRun(warning: WorkflowWarning): boolean {
  return warning.blocking ?? BLOCKING_CODES.has(warning.code);
}
```

Regenerate the client types with the backend running locally (`uv run uvicorn src.main:app --reload` in another terminal), then `npm run generate-client`. If no local backend is available, regenerate offline the way Task 0's commit did: dump `app.openapi()` to a file with `.venv/Scripts/python -c "import json; from src.main import app; print(json.dumps(app.openapi()))" > openapi.json` and run `npx openapi-typescript openapi.json -o lib/api/generated/schema.ts`, then delete `openapi.json`.

- [ ] **Step 7: Run the frontend checks**

Run (in `frontend/`): `npx tsc --noEmit && npx eslint . && npx prettier --check . && npx vitest run`
Expected: all clean; vitest all PASS.

- [ ] **Step 8: Commit**

```bash
git add frontend src/api/workflows.py tests/unit/api/test_extract_config_gate.py
git commit -m "Give the Extract panel instructions, an example, long-document settings and progress

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14: Documentation

**Files:**
- Modify: `docs/decisions.md` (ADR-0046), `docs/designer-guide.md`, `CHANGELOG.md`, `docs/deferred-backlog.md`, `docs/manifest.json`, `.dockerignore`
- Create: `docs/how-to/extract-data-from-a-document.md` (check `docs/manifest.json` for the folder other how-to pages use, and follow it)

- [ ] **Step 1: ADR-0046** — append after ADR-0045 in `docs/decisions.md`, in the same format as ADR-0045 (Status, Context, Decision, Consequences). Context: the gaps in §1 of the spec. Decision: D1–D7 from the spec's §3 table, one short paragraph each. Consequences: old Extract steps unchanged until upgraded; `jsonschema` added; page cap tied to the attempt budget; merging in stages, OCR and saving progress between batches deferred.

- [ ] **Step 2: Designer guide** — rewrite the Extract section: the panel fields table from spec §4.1, the output table from §4.2, the three modes, what *Load from file* does (text saved in the workflow), the upgrade banner and `.data`, and that `valid: false` results are passed on so a later If / Else can branch on `{{<step>.valid}}`.

- [ ] **Step 3: How-to page** — "Extract data from a document": a File Trigger (page markers on) → Extract → File Write → End walk-through using a neutral invoice example (instructions, a small invoice JSON Schema, an example), and an If / Else on `valid` sending invalid results to a review folder. Add it to `docs/manifest.json` like the neighbouring pages and add its `!docs/...` re-include line to `.dockerignore` next to the others.

- [ ] **Step 4: Changelog** — under `[Unreleased]` → Added: "Extract step for documents: instructions, example output and any standard JSON Schema; long documents read page by page and assembled into one result; results checked against the schema and flagged when they don't match (ADR-0046)." Fixed: "structured_invoke's JSON mode returned Claude 5.x reply blocks instead of the parsed JSON."

- [ ] **Step 5: Backlog** — add entries to `docs/deferred-backlog.md`: merging in stages for results over one reply; OCR for scanned PDFs; live-linked instruction/schema files; default models of Agent, Guardrails, Jira and MCP; saving Extract progress between batches; Design B (File Write JSON/CSV/Excel and Google Drive). This file also holds the user's earlier uncommitted edit, and partial staging (`git add -p`) is interactive and unavailable. So leave the file unstaged, and tell the user which entries you added so they can commit it with their own edit.

- [ ] **Step 6: Check links and commit**

Run: `.venv/Scripts/python scripts/check_doc_links.py`
Expected: "All links resolve."

```bash
git add docs/decisions.md docs/designer-guide.md docs/how-to/extract-data-from-a-document.md docs/manifest.json .dockerignore CHANGELOG.md
git commit -m "Document the Extract step for documents (ADR-0046)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 15: Full CI equivalent

- [ ] **Step 1: Backend**

Run: `UV run ruff check src tests && UV run ruff format --check src tests && UV run pyright src tests && UV run pytest -m "not integration" -q`
Expected: clean; pyright 0 errors; pytest no failures.

- [ ] **Step 2: Frontend**

Run (in `frontend/`): `npx tsc --noEmit && npx eslint . && npx prettier --check . && npx vitest run`
Expected: clean; vitest all PASS.

- [ ] **Step 3: Grep for domain words**

Run: `git diff main --stat -- src frontend | tail -1 && git diff main -- src frontend | grep -inE "^\+.*(course|semester|curricul|syllabus|mnnit|rpip)" || echo "none"`
Expected: `none`.

---

### Task 16: Acceptance run (paid — ask first)

Do not start this task without the user's explicit approval and a cost quote (pages 1–5 of the sample PDF: under $0.30).

- [ ] **Step 1:** Start a throwaway local Postgres and the app (see memory "Builder node completeness": local DB needs a throwaway Docker container), sign in, and in the Designer build by hand: File Trigger (local folder, page markers on) → Extract (instructions loaded from the user's PARSING_TIPS.md, schema from course_parse.schema.json, example from course_parse.example.json, Page by page, Model Sonnet 5.5) → File Write (Markdown, content `{{extract_1.data}}`) → End. The user's files are in `var/flows/course-content-extractor/reference/` (gitignored; never commit them).
- [ ] **Step 2:** Run it on a 5-page cut of the sample PDF. Compare `data` with the example: one programme, 15 rows, semesters 1 and 2, categories `CES`/`CEE`, alternates `CY N12501`. Record `valid`, `errors`, `warnings` and the cost from Insights.
- [ ] **Step 3:** Report the results to the user. The 107-page run only with separate approval.
