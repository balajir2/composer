"""Decide when a pull-request CI run may skip its heavy jobs, and judge the result.

Only one kind of change may skip the heavy jobs (tests, builds, E2E, audits,
container scans): a follow-up push to an open pull request whose new commits touch
nothing but `docs/architect/**`. Those files are builder-architect working notes;
they are not shipped in the product (the in-app Documents feature serves files
chosen by `docs/manifest.json`, and any change outside `docs/architect/` runs
everything).

Everything else runs full CI, and every doubt resolves to full CI:

- any event other than `pull_request` (a push to `main` is what deploy-gcp.yml
  releases, so it always runs everything);
- an opened or reopened pull request (its first validation is always complete);
- a `before`/`after` SHA that is missing, malformed or all zeros;
- a diff git cannot produce, or an empty diff;
- any path outside `docs/architect/`, or a path that is odd in any way.

The diff is taken with `--no-renames`: with rename detection, moving `src/x.py` to
`docs/architect/x.py` would list only the new path and look like documentation.

    python -m src.ci.changes classify        # writes architect_docs_only to $GITHUB_OUTPUT
    python -m src.ci.changes verdict          # the "CI required" aggregation job
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

ARCHITECT_DOCS_PREFIX = "docs/architect/"

# Jobs that may be skipped for an architect-docs-only follow-up commit.
HEAVY_JOBS = frozenset(
    {
        "lint-typecheck-test",
        "frontend",
        "e2e-smoke",
        "dependency-audit",
        "tooling-audit",
        "container-scan",
    }
)
# Jobs that run on every commit and must always succeed.
ALWAYS_JOBS = frozenset({"classify-changes", "secret-scan", "architect-docs"})

_SHA = re.compile(r"[0-9a-f]{40}")
_ZERO_SHA = "0" * 40
_SAFE_PATH = re.compile(r"[A-Za-z0-9._/ -]+")


@dataclass(frozen=True)
class Classification:
    architect_docs_only: bool
    reason: str
    files: tuple[str, ...] = ()


def is_architect_doc(path: str) -> bool:
    """True only for a plain Markdown file path under docs/architect/."""
    if not path.startswith(ARCHITECT_DOCS_PREFIX) or len(path) == len(ARCHITECT_DOCS_PREFIX):
        return False
    if not _SAFE_PATH.fullmatch(path) or "//" in path or not path.endswith(".md"):
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def classify_files(files: Sequence[str]) -> Classification:
    if not files:
        return Classification(False, "the diff is empty or could not be read")
    outside = [f for f in files if not is_architect_doc(f)]
    if outside:
        shown = ", ".join(outside[:5]) + (" ..." if len(outside) > 5 else "")
        return Classification(False, f"changes outside docs/architect/: {shown}", tuple(files))
    return Classification(True, "every changed file is under docs/architect/", tuple(files))


def _valid_sha(value: str) -> bool:
    return bool(_SHA.fullmatch(value)) and value != _ZERO_SHA


GitDiff = Callable[[str, str], "list[str] | None"]


def git_diff_names(before: str, after: str) -> list[str] | None:
    """Changed paths between two commits, or None if git cannot say."""
    try:
        out = subprocess.run(
            ["git", "diff", "--name-only", "--no-renames", "-z", before, after],
            check=True,
            capture_output=True,
            timeout=60,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        text = out.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return [p for p in text.split("\0") if p]


def classify(env: Mapping[str, str], diff: GitDiff = git_diff_names) -> Classification:
    event = env.get("EVENT_NAME", "")
    action = env.get("PR_ACTION", "")
    if event != "pull_request":
        return Classification(False, f"event {event or 'unknown'!r} always runs full CI")
    if action in ("opened", "reopened"):
        return Classification(False, f"a newly {action} pull request runs full CI")
    if action != "synchronize":
        return Classification(False, f"pull_request action {action or 'unknown'!r} runs full CI")
    before, after = env.get("BEFORE_SHA", ""), env.get("AFTER_SHA", "")
    if not (_valid_sha(before) and _valid_sha(after)) or before == after:
        return Classification(False, "the pushed range is missing or malformed")
    files = diff(before, after)
    if files is None:
        return Classification(False, f"git could not diff {before[:12]}..{after[:12]}")
    return classify_files(files)


# ─── "CI required" aggregation ──────────────────────────────────────────────────


def verdict(
    results: Mapping[str, str], docs_only_output: str, *, event: str
) -> tuple[bool, list[str]]:
    """Return (passed, problems) for the aggregation job.

    `results` maps each needed job to its result (success, failure, cancelled,
    skipped). A heavy job may be skipped only when classification succeeded, said
    exactly "true", and the run is for a pull request.
    """
    problems: list[str] = []
    expected = HEAVY_JOBS | ALWAYS_JOBS
    missing = sorted(expected - set(results))
    if missing:
        problems.append(f"jobs missing from the aggregation: {', '.join(missing)}")
    if results.get("classify-changes") != "success":
        problems.append("classify-changes did not succeed, so nothing can be skipped")
    if docs_only_output not in ("true", "false"):
        problems.append(f"classify-changes produced {docs_only_output!r}, not true/false")
    skip_allowed = (
        results.get("classify-changes") == "success"
        and docs_only_output == "true"
        and event == "pull_request"
    )
    if docs_only_output == "true" and event != "pull_request":
        problems.append(f"a docs-only skip was claimed for a {event!r} run")
    for job in sorted(ALWAYS_JOBS - {"classify-changes"}):
        if results.get(job) != "success":
            problems.append(f"{job} concluded {results.get(job)!r}; it must always succeed")
    for job in sorted(HEAVY_JOBS):
        result = results.get(job)
        if result == "success":
            continue
        if result == "skipped" and skip_allowed:
            continue
        problems.append(f"{job} concluded {result!r} for a change that needs full CI")
    return (not problems, problems)


def _write_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{name}={value}\n")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["classify"]:
        result = classify(os.environ)
        print(f"architect_docs_only={str(result.architect_docs_only).lower()}: {result.reason}")
        for path in result.files[:50]:
            print(f"  {path}")
        _write_output("architect_docs_only", str(result.architect_docs_only).lower())
        return 0
    if args == ["verdict"]:
        try:
            raw: object = json.loads(os.environ.get("NEEDS_JSON", ""))
        except json.JSONDecodeError:
            print("::error::cannot read the job results")
            return 1
        needs = cast("dict[str, Any]", raw) if isinstance(raw, dict) else {}
        results = {
            str(name): str(cast("dict[str, Any]", info).get("result", ""))
            for name, info in needs.items()
            if isinstance(info, dict)
        }
        passed, problems = verdict(
            results, os.environ.get("DOCS_ONLY", ""), event=os.environ.get("EVENT_NAME", "")
        )
        for name in sorted(results):
            print(f"{name}: {results[name]}")
        for problem in problems:
            print(f"::error::{problem}")
        print("CI required: " + ("PASS" if passed else "FAIL"))
        return 0 if passed else 1
    print("usage: python -m src.ci.changes {classify|verdict}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
