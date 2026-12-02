from src.documents.links import rewrite_links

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
