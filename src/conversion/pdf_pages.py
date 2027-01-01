"""PDF text with page markers, for workflows that must cite the page a fact came from.

Plain extraction joins the pages into one string, so a workflow cannot tell which
page a line was on, and blank or unreadable pages vanish. With markers every page of
the file gets a line ``=== PAGE n OF N ===`` (n is the 1-based position in the file,
not the number printed in its footer) followed by that page's text, which is empty
when the page has no text layer. The page count is therefore in every marker, and a
page that yielded nothing is still visibly there.
"""

import io
import re

PAGE_MARKER = "=== PAGE {page} OF {count} ==="
# Matches one marker line written by PAGE_MARKER; group 1 is the page number.
PAGE_MARKER_PATTERN = re.compile(r"^=== PAGE (\d+) OF \d+ ===$", re.MULTILINE)


def pdf_text_with_page_markers(data: bytes) -> str:
    """Return every page's text under its own marker, blank pages included."""
    from pypdf import PdfReader  # imported here, like the other extractors, to keep startup light

    reader = PdfReader(io.BytesIO(data))
    count = len(reader.pages)
    parts: list[str] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            # pypdf raises on a few exotic content streams. Keep the marker so the
            # page is still accounted for; the workflow sees it as having no text.
            text = ""
        marker = PAGE_MARKER.format(page=number, count=count)
        parts.append(f"{marker}\n{text}" if text else marker)
    return "\n\n".join(parts)


__all__ = ["PAGE_MARKER", "PAGE_MARKER_PATTERN", "pdf_text_with_page_markers"]
