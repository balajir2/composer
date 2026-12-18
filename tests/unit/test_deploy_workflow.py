"""Guards on the production release workflow (ADR-0045).

The release must deploy only the commit that passed CI, only by the image
digest that was scanned, only after approval, with migrations first and an
automatic rollback, and with no long-lived Google credential.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/deploy-gcp.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
DOC = cast("dict[str, Any]", yaml.load(TEXT, Loader=yaml.BaseLoader))
# Executable content only: comments may explain what the workflow never does.
CODE = "\n".join(ln for ln in TEXT.splitlines() if not ln.lstrip().startswith("#"))
JOBS = cast("dict[str, dict[str, Any]]", DOC["jobs"])


def _steps(job: str) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", JOBS[job]["steps"])


def _step(job: str, name: str) -> dict[str, Any]:
    return next(s for s in _steps(job) if s.get("name") == name)


def _needs(job: str) -> set[str]:
    needs = JOBS[job].get("needs", [])
    return {needs} if isinstance(needs, str) else set(cast("list[str]", needs))


def test_releases_are_serialised_and_never_cancelled() -> None:
    assert DOC["concurrency"]["group"] == "deploy-gcp-production"
    # Cancelling mid-migration or mid-traffic-shift is worse than queueing.
    assert DOC["concurrency"]["cancel-in-progress"] == "false"


def test_runs_only_after_ci_or_by_manual_dispatch() -> None:
    on = cast("dict[str, Any]", DOC["on"])
    assert set(on) == {"workflow_run", "workflow_dispatch"}
    run = on["workflow_run"]
    assert run["workflows"] == ["CI"]
    assert run["types"] == ["completed"]
    assert run["branches"] == ["main"]
    assert on["workflow_dispatch"]["inputs"]["sha"]["required"] == "true"


def test_default_token_has_no_permissions() -> None:
    assert DOC["permissions"] == {}


def test_verify_rejects_failed_fork_and_non_push_runs() -> None:
    cond = JOBS["verify"]["if"]
    assert "github.event.workflow_run.conclusion == 'success'" in cond
    assert "github.event.workflow_run.event == 'push'" in cond
    assert "head_repository.full_name == github.repository" in cond
    run = _step("verify", "Verify commit, branch and CI result")["run"]
    # Checked again inside the step, plus branch, triggering workflow and freshness.
    for check in (
        '[ "$RUN_CONCLUSION" = "success" ]',
        '[ "$RUN_EVENT" = "push" ]',
        '[ "$RUN_BRANCH" = "main" ]',
        '[ "$RUN_REPO" = "$REPO" ]',
        '[ "$RUN_PATH" = ".github/workflows/ci.yml" ]',
        'if [ "$sha" != "$head" ]',
    ):
        assert check in run, check


def test_manual_dispatch_requires_a_tested_commit_on_main() -> None:
    run = _step("verify", "Verify commit, branch and CI result")["run"]
    assert '[ "$REF" = "refs/heads/main" ]' in run
    assert "^[0-9a-f]{40}$" in run
    assert 'git merge-base --is-ancestor "$sha" "$head"' in run
    assert "workflows/ci.yml/runs?head_sha=$sha&event=push&status=success" in run


def _checkouts(job: str) -> list[dict[str, Any]]:
    return [s for s in _steps(job) if s.get("uses", "").startswith("actions/checkout@")]


def test_images_and_migrations_come_from_the_verified_commit() -> None:
    sha = "${{ needs.verify.outputs.sha }}"
    source = [c for c in _checkouts("build") if "path" not in c["with"]]
    assert len(source) == 1
    assert source[0]["with"]["ref"] == sha
    target = next(c for c in _checkouts("migrate") if c["with"].get("path") == "target")
    assert target["with"]["ref"] == sha
    for job in ("build", "migrate", "release"):
        assert "verify" in _needs(job), job
        for checkout in _checkouts(job):
            assert checkout["with"]["persist-credentials"] == "false", job


def test_release_config_and_tooling_come_from_main_as_verified() -> None:
    # A rollback to an older image must not also roll back pinned secret
    # versions, CORS origins or the release logic.
    config = "${{ needs.verify.outputs.config_sha }}"
    assert JOBS["verify"]["outputs"]["config_sha"] == "${{ steps.check.outputs.config_sha }}"
    assert (
        'echo "config_sha=$head"' in _step("verify", "Verify commit, branch and CI result")["run"]
    )
    (release,) = _checkouts("release")
    assert release["with"]["ref"] == config
    root = next(c for c in _checkouts("migrate") if "path" not in c["with"])
    assert root["with"]["ref"] == config
    run = _step("migrate", "Apply database migrations")["run"]
    assert '--ini "$ini"' in run
    assert "(cd target && uv run alembic upgrade head)" in run


def test_migrate_and_release_refuse_re_runs() -> None:
    # Re-running one job would reuse an earlier run's approval and outputs.
    for job in ("migrate", "release"):
        first = _steps(job)[0]
        assert first["name"] == "Refuse re-runs", job
        assert '[ "$GITHUB_RUN_ATTEMPT" != "1" ]' in first["run"]
        assert "exit 1" in first["run"]


def test_the_approver_sees_the_digests_before_approving() -> None:
    names = [s.get("name") for s in _steps("build")]
    summary = _step("build", "Summarise what is up for approval")
    assert summary["env"]["BACKEND"] == "${{ steps.refs.outputs.backend }}"
    assert summary["env"]["FRONTEND"] == "${{ steps.refs.outputs.frontend }}"
    assert names.index("Summarise what is up for approval") > names.index("Record image digests")


def test_repository_code_runs_before_any_credential_exists() -> None:
    names = [s.get("name") for s in _steps("build")]
    assert names.index("Record document dates") < names.index(
        "Authenticate to Google Cloud (builder)"
    )


def test_dependencies_install_before_the_database_url_is_exported() -> None:
    run = _step("migrate", "Apply database migrations")["run"]
    assert run.index("uv sync --frozen") < run.index('DATABASE_URL="$(gcloud secrets')
    assert run.index("(cd target && uv sync --frozen)") < run.index(
        'DATABASE_URL="$(gcloud secrets'
    )


def test_job_order_build_approve_migrate_release() -> None:
    assert _needs("build") == {"verify"}
    assert JOBS["build"]["if"] == "needs.verify.outputs.deploy == 'true'"
    assert {"verify", "build"} <= _needs("approve")
    assert {"verify", "approve"} <= _needs("migrate")
    assert {"verify", "build", "migrate"} <= _needs("release")


def test_each_cloud_job_has_its_own_environment_and_identity() -> None:
    expected = {
        "build": ("production-build", "BUILDER_SA"),
        "migrate": ("production-migrate", "MIGRATOR_SA"),
        "release": ("production-deploy", "DEPLOYER_SA"),
    }
    for job, (environment, sa) in expected.items():
        assert JOBS[job]["environment"] == environment
        assert JOBS[job]["permissions"] == {"contents": "read", "id-token": "write"}
        auth = [
            s for s in _steps(job) if s.get("uses", "").startswith("google-github-actions/auth@")
        ]
        assert len(auth) == 1, job
        assert auth[0]["with"]["workload_identity_provider"] == "${{ env.WIF_PROVIDER }}"
        assert auth[0]["with"]["service_account"] == f"${{{{ env.{sa} }}}}"
    # The approval gate holds no credentials at all.
    assert JOBS["approve"]["environment"] == "production"
    assert JOBS["approve"]["permissions"] == {}
    assert JOBS["verify"]["permissions"] == {"contents": "read", "actions": "read"}
    identities = {DOC["env"][k] for k in ("BUILDER_SA", "MIGRATOR_SA", "DEPLOYER_SA")}
    assert len(identities) == 3


def test_images_are_built_once_without_mutable_tags() -> None:
    assert ":latest" not in CODE
    for name in ("Build and push backend image", "Build and push frontend image"):
        step = _step("build", name)
        assert step["with"]["tags"].endswith(":${{ needs.verify.outputs.sha }}")
        assert "\n" not in step["with"]["tags"].strip()
        assert step["with"]["sbom"] == "true"
        assert step["with"]["provenance"] == "mode=max"
    # Only the build job builds; nothing later can rebuild a different image.
    builders = [
        job
        for job, spec in JOBS.items()
        for s in cast("list[dict[str, Any]]", spec.get("steps", []))
        if s.get("uses", "").startswith("docker/build-push-action@")
    ]
    assert set(builders) == {"build"}


def test_the_scanned_digest_is_the_deployed_digest() -> None:
    # The scan, the deploy and the release's Cloud Run check all use the
    # linux/amd64 runtime digest resolved from the pushed index (2026-12-18:
    # deploying the index digest made Cloud Run record a different digest).
    refs = _step("build", "Record image digests")
    assert refs["id"] == "refs"
    assert refs["env"]["BACKEND_DIGEST"] == "${{ steps.backend.outputs.digest }}"
    assert refs["env"]["FRONTEND_DIGEST"] == "${{ steps.frontend.outputs.digest }}"
    run = refs["run"]
    assert "/usr/bin/python3 -I src/release/digest.py" in run
    assert 'echo "${name}=${REGISTRY}/${name}@${runtime}"' in run
    assert 'echo "${name}_index=${index}"' in run
    assert "^sha256:[0-9a-f]{64}$" in run
    assert JOBS["build"]["outputs"]["backend_image"] == "${{ steps.refs.outputs.backend }}"
    assert JOBS["build"]["outputs"]["backend_index"] == "${{ steps.refs.outputs.backend_index }}"
    assert JOBS["build"]["outputs"]["frontend_index"] == (
        "${{ steps.refs.outputs.frontend_index }}"
    )
    scan = _step("build", "Scan the pushed digests (Trivy)")
    assert scan["env"]["BACKEND"] == "${{ steps.refs.outputs.backend }}"
    assert scan["env"]["FRONTEND"] == "${{ steps.refs.outputs.frontend }}"
    assert "--exit-code 1" in scan["run"]
    release = _step("release", "Release")
    assert release["env"]["BACKEND_IMAGE"] == "${{ needs.build.outputs.backend_image }}"
    assert release["env"]["FRONTEND_IMAGE"] == "${{ needs.build.outputs.frontend_image }}"
    assert release["env"]["BACKEND_INDEX"] == "${{ needs.build.outputs.backend_index }}"
    assert release["env"]["FRONTEND_INDEX"] == "${{ needs.build.outputs.frontend_index }}"
    assert '--backend-index-digest "$BACKEND_INDEX"' in release["run"]
    assert '--frontend-index-digest "$FRONTEND_INDEX"' in release["run"]


def test_the_resolver_is_mains_release_tooling_not_the_released_commit() -> None:
    # Google credentials exist from the auth step on; only main's verified
    # tooling runs after it, as in the release job.
    tooling = next(c for c in _checkouts("build") if c["with"].get("path") == "release-tooling")
    assert tooling["with"]["ref"] == "${{ needs.verify.outputs.config_sha }}"
    assert tooling["with"]["persist-credentials"] == "false"
    refs = _step("build", "Record image digests")
    assert refs["working-directory"] == "release-tooling"
    names = [s.get("name") for s in _steps("build")]
    assert names.index("Authenticate to Google Cloud (builder)") < names.index(
        "Record image digests"
    )
    assert names.index("Record image digests") < names.index("Scan the pushed digests (Trivy)")
    # The index is read from the registry by digest, over https only, and the
    # access token is masked before anything can print it.
    run = refs["run"]
    assert "--proto '=https'" in run
    assert "--max-time 60" in run
    assert '/manifests/$index"' in run
    assert run.index('echo "::add-mask::$token"') < run.index("curl ")
    # The token reaches curl through a 0600 file, never its command line.
    assert '-H @"$header"' in run
    assert 'Bearer $token"' not in run
    assert "umask 077" in run
    # Earlier steps ran the released commit's code and could have set BASH_ENV
    # or PATH/PYTHON* through $GITHUB_ENV / $GITHUB_PATH.
    assert refs["shell"].startswith("/usr/bin/env -u BASH_ENV -u ENV /bin/bash ")
    assert "/usr/bin/curl " in run
    assert "python3 -m" not in run


def test_index_and_runtime_digests_are_shown_and_recorded_everywhere() -> None:
    summary = _step("build", "Summarise what is up for approval")
    assert summary["env"]["BACKEND_INDEX"] == "${{ steps.refs.outputs.backend_index }}"
    assert summary["env"]["FRONTEND_INDEX"] == "${{ steps.refs.outputs.frontend_index }}"
    assert "$BACKEND_INDEX" in summary["run"] and "$FRONTEND_INDEX" in summary["run"]
    approved = _step("approve", "Record what was approved")
    assert approved["env"]["BACKEND_INDEX"] == "${{ needs.build.outputs.backend_index }}"
    assert approved["env"]["FRONTEND_INDEX"] == "${{ needs.build.outputs.frontend_index }}"
    assert "$BACKEND_INDEX" in approved["run"] and "$FRONTEND_INDEX" in approved["run"]
    record = _step("release", "Release summary")["run"]
    for field in ("index_digest", "traffic_restored", "cleanup_complete", "tag_removed"):
        assert field in record, field
    # jq's `//` treats false like null; a failed restore must never print "n/a".
    assert ".traffic_restored //" not in record
    assert ".cleanup_complete //" not in record
    assert ".tag_removed //" not in record


def _index_bytes(children: list[dict[str, Any]]) -> bytes:
    import json

    doc = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": children,
    }
    return json.dumps(doc, indent=2).encode()


def _child(digest: str, os_: str = "linux", arch: str = "amd64") -> dict[str, Any]:
    return {
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "digest": digest,
        "size": 1,
        "platform": {"os": os_, "architecture": arch},
    }


def _attestation(subject: str) -> dict[str, Any]:
    return {
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "digest": "sha256:" + "9" * 64,
        "size": 1,
        "annotations": {
            "vnd.docker.reference.digest": subject,
            "vnd.docker.reference.type": "attestation-manifest",
        },
        "platform": {"os": "unknown", "architecture": "unknown"},
    }


@pytest.mark.parametrize("frontend_ok", [True, False], ids=["both-resolve", "frontend-ambiguous"])
def test_the_resolve_step_outputs_runtime_digests_or_fails_closed(
    tmp_path: Path, frontend_ok: bool
) -> None:
    """Run the step's real script with stub gcloud/curl and the real resolver."""
    import hashlib

    bash = _bash()
    if bash is None:
        pytest.skip("bash unavailable")
    backend_rt, frontend_rt = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    bodies = {
        "backend": _index_bytes([_child(backend_rt), _attestation(backend_rt)]),
        "frontend": _index_bytes(
            [_child(frontend_rt), _attestation(frontend_rt)]
            if frontend_ok
            else [_child(frontend_rt), _child("sha256:" + "3" * 64)]
        ),
    }
    registry = tmp_path / "registry"
    registry.mkdir()
    digests: dict[str, str] = {}
    for name, raw in bodies.items():
        hexd = hashlib.sha256(raw).hexdigest()
        digests[name] = "sha256:" + hexd
        (registry / hexd).write_bytes(raw)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    python = Path(sys.executable).as_posix()
    scripts = {
        "gcloud": 'echo "ya29.stub-token"',
        # Serve /v2/<repo>/<name>/manifests/sha256:<hex> from the fake registry.
        "curl": f"""out=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -H) case "$2" in @*) grep -qx "Authorization: Bearer ya29.stub-token" "${{2#@}}" || exit 9 ;; esac; shift 2 ;;
    --proto|--max-time|--retry) shift 2 ;;
    https://*) url="$1"; shift ;;
    *) shift ;;
  esac
done
case "$url" in https://us-docker.pkg.dev/v2/p/r/*/manifests/sha256:*) ;; *) echo "bad url $url" >&2; exit 22 ;; esac
cp "{registry.as_posix()}/${{url##*sha256:}}" "$out" || exit 22""",
        "python3": f'exec "{python}" "$@"',
    }
    for name, body in scripts.items():
        (stubs / name).write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8", newline="\n")
        (stubs / name).chmod(0o755)
    out, temp = tmp_path / "output", tmp_path / "runner-temp"
    temp.mkdir()
    script = tmp_path / "step.sh"
    # Stubs first, set inside bash: Git Bash puts its own curl ahead of PATH.
    prelude = (
        f"stubs='{stubs.as_posix()}'\n"
        'if command -v cygpath >/dev/null; then stubs="$(cygpath -u "$stubs")"; fi\n'
        'export PATH="$stubs:$PATH"\n'
    )
    # The step pins /usr/bin/python3 and /usr/bin/curl; point them at the stubs.
    body = (
        _step("build", "Record image digests")["run"]
        .replace("/usr/bin/python3", "python3")
        .replace("/usr/bin/curl", "curl")
    )
    script.write_text(prelude + body, encoding="utf-8", newline="\n")
    env = {
        **os.environ,
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "REGISTRY": "us-docker.pkg.dev/p/r",
        "BACKEND_DIGEST": digests["backend"],
        "FRONTEND_DIGEST": digests["frontend"],
        "RUNNER_TEMP": temp.as_posix(),
        "GITHUB_OUTPUT": out.as_posix(),
    }
    result = subprocess.run(  # fixed interpreter, test-owned script; cwd = the tooling
        [bash, script.as_posix()], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )
    written = out.read_text(encoding="utf-8") if out.exists() else ""
    assert "ya29.stub-token" not in result.stdout.replace("::add-mask::ya29.stub-token", "")
    assert f"backend=us-docker.pkg.dev/p/r/backend@{backend_rt}" in written
    assert f"backend_index={digests['backend']}" in written
    if frontend_ok:
        assert result.returncode == 0, result.stderr
        assert f"frontend=us-docker.pkg.dev/p/r/frontend@{frontend_rt}" in written
        assert f"frontend_index={digests['frontend']}" in written
    else:
        assert result.returncode != 0
        assert "found 2" in result.stderr
        assert "frontend=" not in written


def test_migration_uses_the_direct_endpoint_and_checks_head() -> None:
    migrate = _step("migrate", "Apply database migrations")
    run = migrate["run"]
    assert "migrator-secret deploy/cloudrun/backend.toml" in run
    assert 'gcloud secrets versions access "$version"' in run
    assert "versions access latest" not in CODE
    assert "*-pooler.*)" in run
    assert "uv run alembic upgrade head" in run
    assert "alembic downgrade" not in CODE
    assert "continue-on-error" not in migrate
    assert int(migrate["env"]["DB_CONNECT_TIMEOUT_SECONDS"]) >= 10
    # Forward releases upgrade and must then sit exactly at the code's head.
    assert 'state=$(uv run python -m src.db.migration_status --ini "$ini" --state)' in run
    assert "behind|at-head)" in run
    assert 'revision=$(uv run python -m src.db.migration_status --ini "$ini")' in run
    assert migrate["id"] == "status"


def test_only_a_manual_rollback_may_meet_a_newer_schema() -> None:
    run = _step("migrate", "Apply database migrations")["run"]
    newer = run[run.index("newer)") : run.index(";;", run.index("newer)"))]
    assert 'if [ "$EVENT" != "workflow_dispatch" ]' in newer
    assert "exit 1" in newer
    assert "--allow-newer" in newer
    assert "alembic upgrade" not in newer
    # Anything other than behind / at-head / newer fails the release.
    assert "Database state: $state" in run
    assert JOBS["migrate"]["outputs"]["db_revision"] == "${{ steps.status.outputs.revision }}"


def test_the_contract_guard_runs_before_any_deployment() -> None:
    # The guard lives inside --allow-newer, in the migrate job. release needs
    # migrate and has no job condition, so a refusal means release never starts:
    # no candidate revision, no traffic change.
    assert "migrate" in _needs("release")
    assert "if" not in JOBS["release"]
    assert "continue-on-error" not in JOBS["migrate"]
    for step in _steps("migrate"):
        assert "continue-on-error" not in step, step.get("name")
    run = _step("migrate", "Apply database migrations")["run"]
    assert run.lstrip().startswith("set -euo pipefail")
    assert run.index("--allow-newer") < run.index('echo "revision=$revision" >> "$GITHUB_OUTPUT"')
    # Run from the root checkout (main), so the guard reads main's history.
    newer = run[run.index("newer)") : run.index(";;", run.index("newer)"))]
    assert "cd target" not in newer


def test_the_workflow_cannot_bypass_the_contract_guard() -> None:
    # One way onto a newer schema, through the guard; nothing to switch it off.
    assert CODE.count("--allow-newer") == 1
    assert set(DOC["on"]["workflow_dispatch"]["inputs"]) == {"sha"}
    for needle in ("rollback_guard", "--skip", "--force", "--no-", "CONTRACT_STEP", "HISTORY_INI"):
        assert needle not in CODE, needle
    run = _step("migrate", "Apply database migrations")["run"]
    newer = run[run.index("newer)") : run.index(";;", run.index("newer)"))]
    assert "||" not in newer
    assert (
        'revision=$(uv run python -m src.db.migration_status --ini "$ini" --allow-newer)' in newer
    )


def _bash() -> str | None:
    if sys.platform == "win32":
        # Git for Windows' bash; System32's bash.exe is WSL, with other paths.
        git = shutil.which("git")
        if git is None:
            return None
        for parent in Path(git).resolve().parents:  # git.exe sits in cmd/ or mingw64/bin/
            if (parent / "bin" / "bash.exe").exists():
                return str(parent / "bin" / "bash.exe")
        return None
    return shutil.which("bash")


@pytest.mark.parametrize("guard_passes", [False, True], ids=["guard-refuses", "guard-allows"])
def test_the_migrate_step_stops_when_the_guard_refuses(tmp_path: Path, guard_passes: bool) -> None:
    """Run the step's real script with stub tools: a refusal must fail the step and write no revision."""
    bash = _bash()
    if bash is None:
        pytest.skip("bash unavailable")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (tmp_path / "target").mkdir()
    guard = (
        "echo r9; exit 0"
        if guard_passes
        else 'echo "::error::Rollback refused: r9 (CONTRACT_STEP: x)" >&2; exit 1'
    )
    scripts = {
        "uv": f"""case "$*" in
  "sync --frozen") exit 0 ;;
  *--state*) echo newer ;;
  *--allow-newer*) {guard} ;;
  *) echo "unexpected uv $*" >&2; exit 3 ;;
esac""",
        "python3": 'echo "composer-database-migrator-url 1"',
        "gcloud": 'echo "postgresql://u:p@ep-direct.example/db"',
    }
    for name, body in scripts.items():
        (stubs / name).write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8", newline="\n")
        (stubs / name).chmod(0o755)
    out, summary = tmp_path / "output", tmp_path / "summary"
    script = tmp_path / "step.sh"
    script.write_text(
        _step("migrate", "Apply database migrations")["run"],
        encoding="utf-8",
        newline="\n",
    )
    env = {
        **os.environ,
        # Stubs first; bash converts a Windows PATH itself.
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "EVENT": "workflow_dispatch",
        "PROJECT_ID": "p",
        "GITHUB_OUTPUT": out.as_posix(),
        "GITHUB_STEP_SUMMARY": summary.as_posix(),
    }
    result = subprocess.run(  # fixed interpreter, test-owned script
        [bash, script.name], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    written = out.read_text(encoding="utf-8") if out.exists() else ""
    if guard_passes:
        assert result.returncode == 0, result.stderr
        assert "revision=r9" in written
        assert "state=newer" in written
    else:
        assert result.returncode != 0
        assert "Rollback refused" in result.stderr
        assert "revision=" not in written


def test_release_is_one_declarative_step_with_no_service_mutation() -> None:
    # Partial configuration must never take traffic: no follow-up updates.
    assert "services update " not in CODE
    assert "--update-env-vars" not in CODE
    assert "gcloud run deploy" not in CODE  # only src/release/cloudrun.py deploys
    run = _step("release", "Release")["run"]
    assert "python3 -m src.release.cloudrun release" in run
    assert "deploy/cloudrun/backend.toml" in run
    assert "deploy/cloudrun/frontend.toml" in run
    check = _step("release", "Validate service configuration")["run"]
    assert "src.release.cloudrun check" in check


def test_release_evidence_is_always_recorded() -> None:
    summary = _step("release", "Release summary")
    assert summary["if"] == "always()"
    for field in ("Commit", "Database revision", "Actor", "Workflow run", "rollback target"):
        assert field in summary["run"], field
    keep = _step("release", "Keep release evidence")
    assert keep["if"] == "always()"
    assert keep["with"]["path"] == "release-evidence.json"


def test_smoke_credentials_come_from_the_deploy_environment() -> None:
    env = _step("release", "Release")["env"]
    assert env["SMOKE_PASSWORD"] == "${{ secrets.PRODUCTION_SMOKE_PASSWORD }}"
    assert env["SMOKE_EMAIL"] == "${{ vars.PRODUCTION_SMOKE_EMAIL }}"
    # The only secrets this workflow reads.
    import re

    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", TEXT)) == {
        "GOOGLE_PICKER_API_KEY",
        "PRODUCTION_SMOKE_PASSWORD",
    }


def test_schema_ahead_is_passed_only_from_the_migrate_jobs_proof() -> None:
    assert JOBS["migrate"]["outputs"]["db_state"] == "${{ steps.status.outputs.state }}"
    release = _step("release", "Release")
    assert release["env"]["DB_STATE"] == "${{ needs.migrate.outputs.db_state }}"
    assert 'if [ "$DB_STATE" = "newer" ]; then schema_ahead=(--schema-ahead); fi' in release["run"]
