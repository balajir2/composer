"""Policy tests for skipping heavy CI on architect-docs-only pull-request pushes.

The rule: only a `pull_request` synchronize whose pushed range touches nothing but
Markdown under docs/architect/ may skip the heavy jobs, and the "CI required" job
must turn any other skip into a failure. Every doubt resolves to full CI.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from src.ci.changes import (
    ALWAYS_JOBS,
    HEAVY_JOBS,
    classify,
    classify_files,
    git_diff_names,
    is_architect_doc,
    main,
    verdict,
)

BEFORE = "a" * 40
AFTER = "b" * 40


def _sync(**overrides: str) -> dict[str, str]:
    env = {
        "EVENT_NAME": "pull_request",
        "PR_ACTION": "synchronize",
        "BEFORE_SHA": BEFORE,
        "AFTER_SHA": AFTER,
    }
    env.update(overrides)
    return env


FakeDiff = Callable[[str, str], "list[str] | None"]


def _diff(files: list[str] | None) -> tuple[FakeDiff, list[tuple[str, str]]]:
    calls: list[tuple[str, str]] = []

    def fake(before: str, after: str) -> list[str] | None:
        calls.append((before, after))
        return files

    return fake, calls


# ─── classification ───────────────────────────────────────────────────────────


def test_only_architect_docs_changed_skips_heavy_jobs() -> None:
    fake, calls = _diff(
        ["docs/architect/2026-12-18-status.md", "docs/architect/2026-12-19-next.md"]
    )

    result = classify(_sync(), fake)

    assert result.architect_docs_only is True
    assert calls == [(BEFORE, AFTER)]  # only the newly pushed range is inspected


@pytest.mark.parametrize(
    "other",
    [
        "src/security/jwt.py",
        "tests/unit/test_config.py",
        "frontend/package-lock.json",
        "uv.lock",
        "Dockerfile",
        "frontend/Dockerfile",
        "scripts/gcp-keyless-bootstrap.sh",
        "src/db/migrations/versions/0009_next.py",
        "deploy/cloudrun/backend.toml",
        "pyproject.toml",
        "security/audit-allowlist.json",
    ],
)
def test_source_or_config_plus_architect_docs_runs_full_ci(other: str) -> None:
    fake, _ = _diff(["docs/architect/2026-12-18-status.md", other])

    assert classify(_sync(), fake).architect_docs_only is False


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        ".github/CODEOWNERS",
        "docs/manifest.json",
        "docs/operations/production-deployment.md",  # shipped in the in-app Documents
        "docs/getting-started.md",
        "README.md",
        "CHANGELOG.md",
        "docs/architecture.md",
        "docs/architect",  # the directory name itself
        "docs/architect/",
        "docs/architect/script.py",  # only Markdown counts as an architect document
        "docs/architect/data.json",
        "docs/architect/../../src/main.py",
        "docs/architect/./x.md",
        "docs/architect//x.md",
        "docs/architecture/x.md",  # a prefix look-alike
        "docs/architect/odd\nname.md",
    ],
)
def test_workflow_config_manifest_and_product_docs_run_full_ci(path: str) -> None:
    fake, _ = _diff([path])

    assert classify(_sync(), fake).architect_docs_only is False
    assert is_architect_doc(path) is False


def test_a_source_file_moved_into_docs_architect_runs_full_ci(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With rename detection the diff would list only the new path; --no-renames
    also lists the deleted source path, so the move cannot pass as documentation."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    git("config", "user.email", "ci@example.invalid")
    git("config", "user.name", "ci")
    (repo / "src").mkdir()
    (repo / "src" / "auth.py").write_text("SECRET_CHECK = True\n" * 20, encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "base")
    before = git("rev-parse", "HEAD")
    (repo / "docs" / "architect").mkdir(parents=True)
    git("mv", "src/auth.py", "docs/architect/auth.md")
    git("commit", "-q", "-m", "move")
    after = git("rev-parse", "HEAD")

    monkeypatch.chdir(repo)
    files = git_diff_names(before, after)

    assert files is not None and "src/auth.py" in files
    assert classify_files(files).architect_docs_only is False


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("", AFTER),
        (BEFORE, ""),
        ("0" * 40, AFTER),  # GitHub's "no previous commit"
        ("not-a-sha", AFTER),
        (BEFORE.upper(), AFTER),
        (BEFORE[:39], AFTER),
        (BEFORE, BEFORE),
    ],
)
def test_missing_or_malformed_range_runs_full_ci(before: str, after: str) -> None:
    fake, calls = _diff(["docs/architect/x.md"])

    assert classify(_sync(BEFORE_SHA=before, AFTER_SHA=after), fake).architect_docs_only is False
    assert calls == []  # git is never asked about an unvalidated value


@pytest.mark.parametrize("files", [None, []])
def test_unknown_or_empty_diff_runs_full_ci(files: list[str] | None) -> None:
    fake, _ = _diff(files)

    assert classify(_sync(), fake).architect_docs_only is False


def test_git_failure_reads_as_unknown_diff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # not a git repository

    assert git_diff_names(BEFORE, AFTER) is None


@pytest.mark.parametrize("action", ["opened", "reopened"])
def test_opened_pull_request_runs_full_validation(action: str) -> None:
    fake, calls = _diff(["docs/architect/x.md"])

    result = classify(_sync(PR_ACTION=action), fake)

    assert result.architect_docs_only is False
    assert calls == []


@pytest.mark.parametrize("action", ["", "edited", "ready_for_review", "labeled"])
def test_any_other_pull_request_action_runs_full_ci(action: str) -> None:
    fake, _ = _diff(["docs/architect/x.md"])

    assert classify(_sync(PR_ACTION=action), fake).architect_docs_only is False


@pytest.mark.parametrize("event", ["push", "workflow_dispatch", "pull_request_target", ""])
def test_anything_but_a_pull_request_runs_full_ci(event: str) -> None:
    """A push to main is what deploy-gcp.yml releases: it must never skip."""
    fake, calls = _diff(["docs/architect/x.md"])

    assert classify(_sync(EVENT_NAME=event), fake).architect_docs_only is False
    assert calls == []


def test_classify_cli_writes_the_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    for key, value in _sync(EVENT_NAME="push").items():
        monkeypatch.setenv(key, value)

    assert main(["classify"]) == 0
    assert out.read_text(encoding="utf-8") == "architect_docs_only=false\n"


# ─── "CI required" aggregation: no false green ────────────────────────────────


def _results(heavy: str, **overrides: str) -> dict[str, str]:
    results = dict.fromkeys(ALWAYS_JOBS, "success")
    results.update(dict.fromkeys(HEAVY_JOBS, heavy))
    results.update(overrides)
    return results


def test_full_run_all_green_passes() -> None:
    assert verdict(_results("success"), "false", event="push") == (True, [])


def test_docs_only_pull_request_with_skipped_heavy_jobs_passes() -> None:
    assert verdict(_results("skipped"), "true", event="pull_request")[0] is True


@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_skipped_heavy_jobs_cannot_turn_a_code_change_green(event: str) -> None:
    passed, problems = verdict(_results("skipped"), "false", event=event)

    assert passed is False
    assert len(problems) == len(HEAVY_JOBS)


def test_one_skipped_heavy_job_fails_a_code_change() -> None:
    passed, problems = verdict(
        _results("success", **{"e2e-smoke": "skipped"}), "false", event="pull_request"
    )
    assert passed is False
    assert problems == ["e2e-smoke concluded 'skipped' for a change that needs full CI"]


def test_a_docs_only_claim_on_a_push_to_main_fails() -> None:
    passed, problems = verdict(_results("skipped"), "true", event="push")

    assert passed is False
    assert any("push" in p for p in problems)


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_classification_that_did_not_succeed_fails(result: str) -> None:
    passed, _ = verdict(
        _results("skipped", **{"classify-changes": result}), "", event="pull_request"
    )

    assert passed is False


@pytest.mark.parametrize("output", ["", "TRUE", "yes", "1", "true\n"])
def test_a_malformed_classification_output_fails(output: str) -> None:
    passed, _ = verdict(_results("success"), output, event="pull_request")

    assert passed is False


@pytest.mark.parametrize("job", sorted(HEAVY_JOBS))
@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_a_failed_or_cancelled_heavy_job_fails(job: str, result: str) -> None:
    passed, _ = verdict(_results("success", **{job: result}), "false", event="push")

    assert passed is False


@pytest.mark.parametrize("job", ["secret-scan", "architect-docs"])
@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_the_always_jobs_must_succeed_even_on_a_docs_only_push(job: str, result: str) -> None:
    passed, _ = verdict(_results("skipped", **{job: result}), "true", event="pull_request")

    assert passed is False


def test_a_job_missing_from_the_aggregation_fails() -> None:
    results = _results("success")
    del results["container-scan"]

    passed, problems = verdict(results, "false", event="push")

    assert passed is False
    assert any("missing" in p for p in problems)


def test_verdict_cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    needs = {job: {"result": r} for job, r in _results("skipped").items()}
    monkeypatch.setenv("NEEDS_JSON", json.dumps(needs))
    monkeypatch.setenv("DOCS_ONLY", "false")
    monkeypatch.setenv("EVENT_NAME", "pull_request")

    assert main(["verdict"]) == 1
    assert "CI required: FAIL" in capsys.readouterr().out

    monkeypatch.setenv("DOCS_ONLY", "true")
    assert main(["verdict"]) == 0

    monkeypatch.setenv("NEEDS_JSON", "not json")
    assert main(["verdict"]) == 1
    assert main(["nonsense"]) == 2
