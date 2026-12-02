from src.documents.markdown import Slugger, extract_headings, plain_text, slugify_heading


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
