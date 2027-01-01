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
    assert "pages 4\u20135" in text


def test_read_prompt_without_context_page() -> None:
    assert "context only" not in read_prompt(GUIDE, None, P).lower()


def test_assemble_prompt_lists_fragments_in_order() -> None:
    text = assemble_prompt(GUIDE, [("pages 1\u20133", {"a": 1}), ("pages 4\u20136", {"b": 2})])
    assert text.index("pages 1\u20133") < text.index("pages 4\u20136")


def test_repair_prompt_names_the_errors() -> None:
    text = repair_prompt(GUIDE, {"a": 1}, [{"path": "/number", "message": "'number' is required"}])
    assert "/number" in text and "'number' is required" in text


def test_no_instructions_no_example() -> None:
    text = whole_prompt(Guide(instructions="", schema=None, example=None), "DOC")
    assert "Example" not in text and "DOC" in text
