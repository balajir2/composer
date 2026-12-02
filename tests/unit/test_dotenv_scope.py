"""Tests read only this repository's own .env, never one found by walking up.

A worktree under `.worktrees/` sits inside the main checkout, whose `.env` can hold real
database credentials; a bare load_dotenv() would pick it up.
"""

from pathlib import Path

from tests.conftest import _dotenv_path  # pyright: ignore[reportPrivateUsage]


def test_parent_directory_dotenv_is_not_loaded(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("DATABASE_URL=postgresql://real\n")
    conftest = tmp_path / "worktree" / "tests" / "conftest.py"
    conftest.parent.mkdir(parents=True)
    conftest.write_text("")
    assert _dotenv_path(conftest) is None


def test_repository_root_dotenv_is_loaded(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    conftest = root / "tests" / "conftest.py"
    conftest.parent.mkdir(parents=True)
    conftest.write_text("")
    (root / ".env").write_text("X=1\n")
    assert _dotenv_path(conftest) == (root / ".env").resolve()
