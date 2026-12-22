"""Page markers keep every PDF page, blank ones included, at its position in the file."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from pypdf import PageObject, PdfReader, PdfWriter

from src.conversion.html_to_pdf import html_to_pdf
from src.conversion.pdf_pages import pdf_text_with_page_markers

if TYPE_CHECKING:
    import pytest


def three_page_pdf_with_blank_middle() -> bytes:
    """Page 1 'Semester One', page 2 blank, page 3 'Semester Two'."""
    rendered = html_to_pdf(
        "<p>Semester One</p><div style='page-break-before: always'></div><p>Semester Two</p>"
    )
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(rendered)).pages:
        writer.add_page(page)
    assert len(writer.pages) == 2
    writer.insert_blank_page(index=1)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_every_page_gets_a_marker_with_its_file_position_and_the_count() -> None:
    text = pdf_text_with_page_markers(three_page_pdf_with_blank_middle())
    assert text.splitlines()[0] == "=== PAGE 1 OF 3 ==="
    assert [line for line in text.splitlines() if line.startswith("=== PAGE")] == [
        "=== PAGE 1 OF 3 ===",
        "=== PAGE 2 OF 3 ===",
        "=== PAGE 3 OF 3 ===",
    ]


def test_text_sits_under_its_own_page_and_a_blank_page_stays_empty() -> None:
    text = pdf_text_with_page_markers(three_page_pdf_with_blank_middle())
    pages = text.split("\n\n")
    assert pages[0].startswith("=== PAGE 1 OF 3 ===\n") and "Semester One" in pages[0]
    assert pages[1] == "=== PAGE 2 OF 3 ==="
    assert pages[2].startswith("=== PAGE 3 OF 3 ===\n") and "Semester Two" in pages[2]


def test_a_page_pypdf_cannot_read_keeps_its_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = three_page_pdf_with_blank_middle()

    def broken(self: PageObject, *args: object, **kwargs: object) -> str:
        raise ValueError("exotic content stream")

    monkeypatch.setattr(PageObject, "extract_text", broken)
    text = pdf_text_with_page_markers(pdf)
    assert text == "=== PAGE 1 OF 3 ===\n\n=== PAGE 2 OF 3 ===\n\n=== PAGE 3 OF 3 ==="
