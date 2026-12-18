"""Security invariants for every GitHub Actions workflow (ADR-0045).

Each test names a way a workflow change could quietly reopen a hole: a
long-lived cloud key, a credential reachable from a pull request, an unpinned
third-party action, a job without a time limit or with inherited token scopes,
or a required check that can pass while a step failed.
"""

import re
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))
_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
_SECRET_REF = re.compile(r"\$\{\{\s*secrets\.([A-Za-z0-9_]+)")


def _load(path: Path) -> dict[str, Any]:
    # BaseLoader keeps every scalar a string and keeps the `on:` key literal
    # (the default loader turns it into the boolean True).
    return cast(
        "dict[str, Any]", yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    )


def _triggers(doc: dict[str, Any]) -> set[str]:
    on = doc["on"]
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(cast("list[str]", on))
    return set(cast("dict[str, Any]", on))


def _jobs(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return cast("dict[str, dict[str, Any]]", doc["jobs"])


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", job.get("steps", []))


def test_the_policy_sees_every_workflow() -> None:
    names = {p.name for p in WORKFLOWS}
    assert {"ci.yml", "deploy-gcp.yml", "live-provider-smoke.yml"} <= names


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_long_lived_cloud_key(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "GCP_SA_KEY" not in text
    assert "credentials_json" not in text
    assert "GOOGLE_APPLICATION_CREDENTIALS" not in text


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_has_a_timeout_and_explicit_permissions(path: Path) -> None:
    for name, job in _jobs(_load(path)).items():
        assert "timeout-minutes" in job, f"{path.name}:{name} has no timeout-minutes"
        assert 0 < int(job["timeout-minutes"]) <= 60, f"{path.name}:{name} timeout out of range"
        assert "permissions" in job, f"{path.name}:{name} inherits token permissions"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_write_scopes_are_only_the_oidc_token(path: Path) -> None:
    for name, job in _jobs(_load(path)).items():
        perms = job["permissions"]
        if isinstance(perms, str):
            # "{}" parses as a mapping; a string here would be read-all/write-all.
            pytest.fail(f"{path.name}:{name} uses permissions: {perms}")
        for scope, level in cast("dict[str, str]", perms).items():
            if level == "write":
                assert scope == "id-token", f"{path.name}:{name} grants {scope}: write"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_third_party_actions_are_pinned_to_a_full_commit(path: Path) -> None:
    for name, job in _jobs(_load(path)).items():
        for step in _steps(job):
            uses = step.get("uses")
            if uses is None or uses.startswith("./"):
                continue
            assert _PINNED.match(uses), f"{path.name}:{name} uses unpinned {uses}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflows_reachable_from_pull_requests_read_no_secrets(path: Path) -> None:
    doc = _load(path)
    if not _triggers(doc) & {"pull_request", "pull_request_target"}:
        return
    refs = set(_SECRET_REF.findall(path.read_text(encoding="utf-8")))
    assert refs <= {"GITHUB_TOKEN"}, f"{path.name} exposes {sorted(refs)} to pull requests"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_workflow_runs_untrusted_code_with_base_privileges(path: Path) -> None:
    assert "pull_request_target" not in _triggers(_load(path))


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_cloud_credentials_outside_the_deploy_workflow(path: Path) -> None:
    if path.name == "deploy-gcp.yml":
        return
    text = path.read_text(encoding="utf-8")
    assert "google-github-actions/auth" not in text
    assert "id-token: write" not in text


# Heavy jobs may be skipped for an architect-docs-only pull-request push, and only
# through this exact condition (src/ci/changes.py decides; "CI required" checks it).
_DOCS_ONLY_GATE = "needs.classify-changes.outputs.architect_docs_only != 'true'"
_HEAVY_CI_JOBS = {
    "lint-typecheck-test",
    "frontend",
    "dependency-audit",
    "tooling-audit",
    "container-scan",
    "e2e-smoke",
}
_ALWAYS_CI_JOBS = {"classify-changes", "architect-docs", "secret-scan"}


def test_ci_checks_cannot_pass_while_a_step_failed() -> None:
    # deploy-gcp.yml releases only when the whole CI run concluded `success`,
    # so a tolerated failure here would let an untested commit reach production.
    # A skipped job also counts as success, so the only `if:` allowed is the
    # docs-only gate on heavy jobs and `always()` on the aggregation job.
    for name, job in _jobs(_load(ROOT / ".github/workflows/ci.yml")).items():
        assert job.get("continue-on-error", "false") == "false", name
        if name in _HEAVY_CI_JOBS:
            assert job.get("if") == _DOCS_ONLY_GATE, name
        elif name == "ci-required":
            assert job.get("if") == "always()"
        else:
            assert "if" not in job, f"ci.yml:{name} can be skipped, which still counts as success"
        for step in _steps(job):
            assert step.get("continue-on-error", "false") == "false", f"{name}: {step.get('name')}"


def test_heavy_ci_jobs_skip_only_on_the_classifier_and_everything_else_always_runs() -> None:
    from src.ci.changes import ALWAYS_JOBS, HEAVY_JOBS

    jobs = _jobs(_load(ROOT / ".github/workflows/ci.yml"))
    assert HEAVY_JOBS == _HEAVY_CI_JOBS
    assert ALWAYS_JOBS == _ALWAYS_CI_JOBS
    assert set(jobs) == _HEAVY_CI_JOBS | _ALWAYS_CI_JOBS | {"ci-required"}
    for name in _HEAVY_CI_JOBS:
        assert jobs[name]["needs"] == "classify-changes", name
    for name in _ALWAYS_CI_JOBS:
        assert "needs" not in jobs[name], name


def test_classification_reads_only_the_pushed_range_of_a_pull_request() -> None:
    job = _jobs(_load(ROOT / ".github/workflows/ci.yml"))["classify-changes"]
    step = next(s for s in _steps(job) if s.get("id") == "classify")
    checkout = next(s for s in _steps(job) if str(s.get("uses", "")).startswith("actions/"))

    assert step["run"].strip() == "python -m src.ci.changes classify"
    assert step["env"] == {
        "EVENT_NAME": "${{ github.event_name }}",
        "PR_ACTION": "${{ github.event.action }}",
        "BEFORE_SHA": "${{ github.event.before }}",
        "AFTER_SHA": "${{ github.event.after }}",
    }
    assert str(checkout["with"]["fetch-depth"]) == "0"  # both ends of the range must exist
    assert job["outputs"]["architect_docs_only"] == (
        "${{ steps.classify.outputs.architect_docs_only }}"
    )


def test_ci_required_always_runs_and_judges_every_job() -> None:
    jobs = _jobs(_load(ROOT / ".github/workflows/ci.yml"))
    required = jobs["ci-required"]

    assert required["name"] == "CI required"
    assert set(required["needs"]) == set(jobs) - {"ci-required"}
    step = next(s for s in _steps(required) if s.get("name") == "Check every job's result")
    assert step["run"].strip() == "python -m src.ci.changes verdict"
    assert step["env"]["NEEDS_JSON"] == "${{ toJSON(needs) }}"
    assert step["env"]["DOCS_ONLY"] == ("${{ needs.classify-changes.outputs.architect_docs_only }}")
    assert step["env"]["EVENT_NAME"] == "${{ github.event_name }}"


def test_ci_has_no_broad_path_filters() -> None:
    """Shipped docs live under docs/: a `docs/**` or `*.md` filter would skip them."""
    on = _load(ROOT / ".github/workflows/ci.yml")["on"]
    for event in ("push", "pull_request"):
        trigger = on[event]
        assert "paths-ignore" not in trigger and "paths" not in trigger, event


def test_superseded_pull_request_runs_are_cancelled_but_main_runs_never_are() -> None:
    concurrency = _load(ROOT / ".github/workflows/ci.yml")["concurrency"]

    assert "github.event.pull_request.number || github.sha" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_ci_runs_every_required_gate() -> None:
    jobs = _jobs(_load(ROOT / ".github/workflows/ci.yml"))
    steps = {name: [s.get("name", "") for s in _steps(job)] for name, job in jobs.items()}
    backend = steps["lint-typecheck-test"]
    assert {"Lint (ruff)", "Format check (ruff)", "Type check (pyright)"} <= set(backend)
    assert {"Unit tests", "Integration tests"} <= set(backend)
    frontend = steps["frontend"]
    assert {"Format check (Prettier)", "Lint (ESLint)", "Type check (tsc)"} <= set(frontend)
    assert {"Unit tests (Vitest)", "Production build"} <= set(frontend)
    assert "Scan git history" in steps["secret-scan"]
    assert "Detector self-test (synthetic secrets must fail)" in steps["secret-scan"]
    assert "Scan images" in steps["container-scan"]
    assert "Run smoke specs" in steps["e2e-smoke"]
    assert any("No secret values" in s for s in steps["e2e-smoke"])
    assert any(s.startswith("Audit") for s in steps["dependency-audit"])
    assert "Audit the full npm tree, dev dependencies included" in steps["tooling-audit"]


def _run_of(job: dict[str, Any], step_name: str) -> str:
    return str(next(s for s in _steps(job) if s.get("name") == step_name)["run"])


def test_npm_is_audited_twice_and_the_gate_not_npm_decides() -> None:
    """Production-only audit stays; the full-tree audit adds dev tooling on top.

    `npm audit` exits non-zero on any finding (even low), so its status is ignored
    with `|| true` and the gate decides. That only works if the gate's verdict is
    what fails the step, so the gate command must be the last thing that runs and
    must not be softened.
    """
    jobs = _jobs(_load(ROOT / ".github/workflows/ci.yml"))
    production = _run_of(jobs["dependency-audit"], "Audit npm production dependencies")
    full = _run_of(jobs["tooling-audit"], "Audit the full npm tree, dev dependencies included")

    assert "npm audit --omit=dev --json" in production
    assert "npm audit --json --prefix frontend" in full
    assert "--omit" not in full and "--audit-level" not in full
    for run in (production, full):
        gate = run.strip().splitlines()
        assert "src.security.dependency_audit npm" in " ".join(gate[-3:])
        assert "--allowlist security/audit-allowlist.json" in run
        tail = run[run.index("src.security.dependency_audit") :]
        assert "|| true" not in tail and "|| exit 0" not in tail and "; true" not in tail
    upload = next(
        s for s in _steps(jobs["tooling-audit"]) if s.get("name") == "Upload tooling audit report"
    )
    assert upload["if"] == "always()"
    assert upload["with"]["path"] == "audit-reports/"


def test_ci_scans_the_full_history() -> None:
    job = _jobs(_load(ROOT / ".github/workflows/ci.yml"))["secret-scan"]
    checkout = next(s for s in _steps(job) if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == "0"
    scan = next(s for s in _steps(job) if s.get("name") == "Scan git history")
    assert "--redact" in scan["run"]
    assert "--exit-code 1" in scan["run"]


def test_live_provider_keys_live_in_a_protected_environment() -> None:
    doc = _load(ROOT / ".github/workflows/live-provider-smoke.yml")
    assert _triggers(doc) <= {"schedule", "workflow_dispatch"}
    for job in _jobs(doc).values():
        assert job.get("environment") == "live-providers"
        assert int(job["timeout-minutes"]) <= 20
