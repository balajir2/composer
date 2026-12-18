"""The light check that runs on every commit for docs/architect/."""

from pathlib import Path

from src.ci.architect_docs import problems_in


def _tree(tmp_path: Path, files: dict[str, str | bytes]) -> Path:
    for rel, content in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    return tmp_path / "docs" / "architect"


def test_the_repository_architect_docs_are_valid() -> None:
    assert problems_in() == []


def test_a_missing_directory_has_nothing_to_validate(tmp_path: Path) -> None:
    assert problems_in(tmp_path / "docs" / "architect", tmp_path) == []


def test_a_valid_document_passes(tmp_path: Path) -> None:
    directory = _tree(
        tmp_path,
        {
            "docs/architect/a.md": "# Title\n\nSee [b](b.md#part) and [web](https://x.test).\n",
            "docs/architect/b.md": "# B\n\n```\n[not a link](missing.md)\n```\n`[nor](gone.md)`\n",
        },
    )

    assert problems_in(directory, tmp_path) == []


def test_non_markdown_files_are_refused(tmp_path: Path) -> None:
    directory = _tree(tmp_path, {"docs/architect/run.py": "print('x')\n"})

    assert problems_in(directory, tmp_path) == [
        "docs/architect/run.py: only Markdown files belong in docs/architect/"
    ]


def test_missing_title_bad_encoding_and_broken_links_are_reported(tmp_path: Path) -> None:
    directory = _tree(
        tmp_path,
        {
            "docs/architect/a.md": "no title\n\n[gone](missing.md)\n",
            "docs/architect/b.md": b"# B\n\xff\xfe broken\n",
            "docs/architect/c.md": "# C\n\n[escape](../../../../outside.md)\n",
        },
    )

    problems = problems_in(directory, tmp_path)

    assert "docs/architect/a.md: must start with a '# ' title" in problems
    assert "docs/architect/a.md: link 'missing.md' points at a missing file" in problems
    assert "docs/architect/b.md: not valid UTF-8" in problems
    assert any("leaves the repository" in p for p in problems)
