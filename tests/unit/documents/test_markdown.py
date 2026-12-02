from pathlib import Path

from src.documents.content import build_store
from src.documents.markdown import (
    FenceTracker,
    Slugger,
    extract_headings,
    plain_text,
    rendered_text,
    slugify_heading,
)


def test_slugify_matches_github_slugger() -> None:
    # Expected values are what github-slugger 2.x produces (the frontend uses it).
    assert slugify_heading("Hello World") == "hello-world"
    assert slugify_heading("ADR-0040: Every step waits") == "adr-0040-every-step-waits"
    assert slugify_heading("Café déjà vu") == "café-déjà-vu"
    assert (
        slugify_heading("🟢 P1-2 — Durable workers (RESOLVED)") == "-p1-2--durable-workers-resolved"
    )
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


def _ids(md: str) -> list[str]:
    return [h.id for h in extract_headings(md)]


def test_underscores_survive_in_heading_ids_real_cases() -> None:
    assert _ids("### By user_id") == ["by-user_id"]
    assert _ids("## 2. Get the DATABASE_URL") == ["2-get-the-database_url"]
    assert _ids(
        "## ADR-0008: Structured output — LangChain `with_structured_output`, shared primitive"
    ) == ["adr-0008-structured-output--langchain-with_structured_output-shared-primitive"]
    assert _ids('## ADR-0015: Dev-mode auth fallback — `user_id="dev"` when no header') == [
        "adr-0015-dev-mode-auth-fallback--user_iddev-when-no-header"
    ]
    assert _ids("### Rolling back across `0008_drop_workflow_id_idx`") == [
        "rolling-back-across-0008_drop_workflow_id_idx"
    ]


def test_heading_text_follows_rendered_text_rules() -> None:
    assert _ids("# *em* and _em2_ and ~~gone~~") == ["em-and-em2-and-gone"]
    assert _ids("# snake_case_name") == ["snake_case_name"]
    assert _ids(r"# literal \_ and \*star\*") == ["literal-_-and-star"]
    assert _ids("# Fish &amp; chips") == ["fish--chips"]
    assert _ids("# A <b>bold</b> move") == ["a-bold-move"]
    assert _ids("# See [the `x_y` guide](a.md) ![img](p.png)") == ["see-the-x_y-guide-img"]
    assert _ids("# C#") == ["c"]
    assert _ids("# Title ##") == ["title"]


def test_atx_heading_may_be_indented_up_to_three_spaces() -> None:
    assert _ids("   ## Three\n    ## Four") == ["three"]


def test_fence_closes_only_with_same_char_and_enough_length() -> None:
    tilde = "~~~\n```\n# inside\n```\n~~~\n# Outside\n"
    assert _ids(tilde) == ["outside"]
    four = "````\n```\n# inside\n```\n````\n# Outside\n"
    assert _ids(four) == ["outside"]


def test_plain_text_strips_task_and_paren_list_markers_and_keeps_underscores() -> None:
    text = plain_text("- [ ] todo item\n- [x] done item\n1) first\n2. second user_id")
    assert text == "todo item done item first second user_id"


def test_every_real_heading_id_is_slug_of_rendered_text() -> None:
    store = build_store(Path(__file__).resolve().parents[3] / "docs")
    underscore_seen = 0
    for page in store.pages.values():
        slugger = Slugger()
        tracker = FenceTracker()
        expected: list[str] = []
        for line in page.markdown.splitlines():
            if tracker.feed(line) != "text":
                continue
            stripped = line.lstrip(" ")
            if len(line) - len(stripped) > 3 or not stripped.startswith("#"):
                continue
            body = stripped.lstrip("#")
            if not body.startswith((" ", "\t")) or len(stripped) - len(body) > 6:
                continue
            body = body.strip()
            while body.endswith("#") and body[:-1].endswith(" "):
                body = body[:-1].rstrip()
            expected.append(slugger.slug(rendered_text(body)))
        assert [h.id for h in page.headings] == expected, page.slug
        for h in page.headings:
            if "_" in h.text:
                assert "_" in h.id, (page.slug, h.text)
        underscore_seen += sum("_" in h.id for h in page.headings)
    assert underscore_seen > 0


def test_empty_headings_are_skipped() -> None:
    assert _ids("#\n\n## \n\n# Real") == ["real"]
