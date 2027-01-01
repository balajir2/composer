"""Tests for the shared extract_text() helper (used by composer watch and
the Google Drive poller)."""

import pytest


def test_extracts_plain_text() -> None:
    from src.storage_providers.text_extraction import extract_text

    assert extract_text("notes.txt", b"hello world") == "hello world"


def test_extracts_markdown() -> None:
    from src.storage_providers.text_extraction import extract_text

    assert extract_text("notes.md", b"# Heading") == "# Heading"


def test_raises_on_unsupported_extension() -> None:
    from src.storage_providers.text_extraction import UnsupportedFileTypeError, extract_text

    with pytest.raises(UnsupportedFileTypeError, match=r"image\.png"):
        extract_text("image.png", b"\x89PNG\r\n")


def test_pdf_page_markers_are_opt_in() -> None:
    from src.storage_providers.text_extraction import extract_text
    from tests.unit.conversion.test_pdf_pages import three_page_pdf_with_blank_middle

    pdf = three_page_pdf_with_blank_middle()
    plain = extract_text("course.pdf", pdf)
    marked = extract_text("course.pdf", pdf, page_markers=True)
    assert "=== PAGE" not in plain
    assert marked.startswith("=== PAGE 1 OF 3 ===")
    assert "=== PAGE 2 OF 3 ===" in marked


def test_page_markers_leave_non_pdf_files_alone() -> None:
    from src.storage_providers.text_extraction import extract_text

    assert extract_text("notes.txt", b"hello", page_markers=True) == "hello"
