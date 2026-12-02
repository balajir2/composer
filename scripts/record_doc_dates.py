"""Write docs/.dates.json: the last commit date of every page in docs/manifest.json.

Run from the repository root before building the backend image (CI and deploy do), because the
image has no git history. Plain Python 3 standard library, so no dependencies are needed on
the runner. The app reads the file at startup; without it pages simply show no date.
"""

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


def manifest_files(docs_root: Path) -> list[str]:
    """Every page file the manifest lists, relative to the docs root, in manifest order."""
    manifest = json.loads((docs_root / "manifest.json").read_text(encoding="utf-8"))
    return [page["file"] for section in manifest["sections"] for page in section["pages"]]


def git_commit_date(path: str) -> str:
    """ISO committer date of the last commit that touched ``path``; empty when none."""
    result = subprocess.run(
        ["git", "log", "-1", "--format=%cI", "--", path],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def record_dates(
    docs_root: Path, date_of: Callable[[str], str] = git_commit_date
) -> dict[str, str]:
    dates: dict[str, str] = {}
    for file in manifest_files(docs_root):
        date = date_of(f"{docs_root.as_posix()}/{file}")
        if date:
            dates[file] = date
    (docs_root / ".dates.json").write_text(json.dumps(dates, indent=0), encoding="utf-8")
    return dates


if __name__ == "__main__":
    recorded = record_dates(Path("docs"))
    print(f"recorded {len(recorded)} document dates", file=sys.stderr)
