from src.conversion.pdf_pages import PAGE_MARKER, pdf_text_with_page_markers
from src.extraction.pages import estimate_tokens, page_range_label, split_pages
from tests.unit.conversion.test_pdf_pages import three_page_pdf_with_blank_middle


def _marked(*texts: str) -> str:
    n = len(texts)
    return "\n\n".join(
        f"{PAGE_MARKER.format(page=i, count=n)}\n{t}" for i, t in enumerate(texts, 1)
    )


def test_markers_make_numbered_pages() -> None:
    pages = split_pages(_marked("alpha", "", "gamma"))
    assert [(p.number, p.kind, p.text) for p in pages] == [
        (1, "page", "alpha"),
        (2, "page", ""),
        (3, "page", "gamma"),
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
    assert page_range_label(pages[0:3]) == "pages 1\u20133"


def test_real_pdf_marker_output_round_trips() -> None:
    pages = split_pages(pdf_text_with_page_markers(three_page_pdf_with_blank_middle()))
    assert [p.number for p in pages] == [1, 2, 3]
    assert pages[1].text == ""


def test_text_before_the_first_marker_joins_the_first_page() -> None:
    text = "Cover note\n\n" + _marked("alpha", "beta")
    pages = split_pages(text)
    assert [p.number for p in pages] == [1, 2]
    assert pages[0].text == "Cover note\n\nalpha"


def test_blank_text_before_the_first_marker_adds_nothing() -> None:
    pages = split_pages("  \n" + _marked("alpha"))
    assert pages[0].text == "alpha"
