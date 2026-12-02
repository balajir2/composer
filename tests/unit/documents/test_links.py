import re
from pathlib import Path

from src.documents.content import build_store
from src.documents.links import rewrite_links, rewrite_links_collect
from src.documents.markdown import FenceTracker

MAP = {
    "architecture.md": "architecture/architecture",
    "operations/scaling.md": "operations/scaling",
}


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


def test_image_outside_docs_becomes_alt_text() -> None:
    assert rewrite_links("![shot](../../x.png)", "README.md", MAP) == "shot"


def test_link_pointing_into_repo_becomes_text() -> None:
    assert rewrite_links("[code](../src/main.py)", "README.md", MAP) == "code"


def test_link_text_containing_code_is_rewritten() -> None:
    out = rewrite_links("See [`arch`](architecture.md#joins) now.", "README.md", MAP)
    assert out == "See [`arch`](/docs/architecture/architecture#joins) now."
    out = rewrite_links("[`operations/scaling.md`](operations/scaling.md)", "README.md", MAP)
    assert out == "[`operations/scaling.md`](/docs/operations/scaling)"


def test_unlisted_link_with_code_text_keeps_the_code() -> None:
    assert rewrite_links("[`spec`](superpowers/x.md)", "README.md", MAP) == "`spec`"


def test_standalone_code_span_before_a_link_is_protected() -> None:
    md = "`[y](architecture.md)` and [z](architecture.md)"
    assert rewrite_links(md, "README.md", MAP) == (
        "`[y](architecture.md)` and [z](/docs/architecture/architecture)"
    )


def test_linked_image_keeps_image_and_rewrites_both() -> None:
    out = rewrite_links("[![img](a.png)](architecture.md)", "README.md", MAP)
    assert out == "[![img](/documents/assets/a.png)](/docs/architecture/architecture)"
    unlisted = rewrite_links("[![img](a.png)](nope.md)", "README.md", MAP)
    assert unlisted == "![img](/documents/assets/a.png)"


def test_fences_close_only_with_matching_char_and_length() -> None:
    md = "~~~\n```\n[x](architecture.md)\n```\n~~~\n[y](architecture.md)"
    assert rewrite_links(md, "README.md", MAP) == (
        "~~~\n```\n[x](architecture.md)\n```\n~~~\n[y](/docs/architecture/architecture)"
    )
    md4 = "````\n```\n[x](architecture.md)\n````\n[y](architecture.md)"
    out = rewrite_links(md4, "README.md", MAP)
    assert out.endswith("[y](/docs/architecture/architecture)")
    assert "[x](architecture.md)" in out


def test_reference_definitions_are_rewritten_or_dropped() -> None:
    md = (
        "See [a][arch] and [b][gone].\n\n"
        "[arch]: architecture.md#joins\n"
        "[gone]: superpowers/x.md\n"
        "[ext]: https://example.com\n"
    )
    out = rewrite_links(md, "README.md", MAP)
    assert "[arch]: /docs/architecture/architecture#joins" in out
    assert "gone]:" not in out
    assert "[ext]: https://example.com" in out
    assert "See [a][arch] and [b][gone]." in out


def test_collect_reports_referenced_images() -> None:
    _, images = rewrite_links_collect("![a](x/p.png) ![b](../out.png)", "README.md", MAP)
    assert images == {"x/p.png"}


def test_real_store_has_no_relative_md_links_left() -> None:
    store = build_store(Path(__file__).resolve().parents[3] / "docs")
    rx = re.compile(r"\]\((?!https?:|mailto:|/docs/|#)([^)\s]*\.md[^)\s]*)")
    bad: list[str] = []
    for page in store.pages.values():
        tracker = FenceTracker()
        for line in page.markdown.splitlines():
            if tracker.feed(line) != "text":
                continue
            # Drop standalone code spans (not those that are link text).
            line = re.sub(r"(?<!\[)`[^`]*`(?!\])", "", line)
            bad.extend(f"{page.slug}: {m}" for m in rx.findall(line))
    assert bad == []


def test_prose_and_footnotes_that_look_like_definitions_are_untouched() -> None:
    for line in ("[Note]: this is important", "[^1]: footnote text", "[Note]: important"):
        assert rewrite_links(line, "README.md", MAP) == line


def test_real_definitions_still_rewritten_or_dropped() -> None:
    assert rewrite_links("[x]: architecture.md#a", "README.md", MAP) == (
        "[x]: /docs/architecture/architecture#a"
    )
    assert rewrite_links('[x]: <architecture.md> "Title"', "README.md", MAP) == (
        '[x]: /docs/architecture/architecture "Title"'
    )
    assert rewrite_links("[x]: superpowers/x.md", "README.md", MAP) == ""
