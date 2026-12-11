"""Guards that keep secrets out of images and public JavaScript (ADR-0044,
docs/operations/secrets.md). Written after the 2026-12-09 stolen-key incident."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"

# Every NEXT_PUBLIC_* value is baked into JavaScript anyone can download.
# Adding a name here is a security decision: it must never carry a secret.
# The Picker key is public by design and must be API- and referrer-restricted.
ALLOWED_PUBLIC_VARS = {
    "NEXT_PUBLIC_COMPOSER_API_URL",
    "NEXT_PUBLIC_AZURE_SSO_ENABLED",
    "NEXT_PUBLIC_GOOGLE_PICKER_API_KEY",
}
_SKIP_DIRS = {"node_modules", ".next", "out", "coverage", "playwright-report", "test-results"}


def _ignore_lines(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def test_backend_build_context_excludes_env_files() -> None:
    lines = _ignore_lines(ROOT / ".dockerignore")
    assert ".env" in lines
    assert "*.env" in lines


def test_frontend_build_context_excludes_every_env_file_but_the_template() -> None:
    # Next.js loads any .env* file present at build time, so a narrower list
    # (.env.local only) would let .env.production slip into the bundle.
    lines = _ignore_lines(FRONTEND / ".dockerignore")
    assert ".env*" in lines
    assert [ln for ln in lines if ln.startswith("!.env")] == ["!.env.example"]


def _public_vars_in(paths: list[Path]) -> set[str]:
    found: set[str] = set()
    for p in paths:
        found |= set(re.findall(r"NEXT_PUBLIC_[A-Z0-9_]+", p.read_text(encoding="utf-8")))
    return found


def _frontend_sources() -> list[Path]:
    suffixes = {".ts", ".tsx", ".js", ".mjs", ".cjs"}
    return [
        p
        for p in FRONTEND.rglob("*")
        if p.suffix in suffixes
        and p.is_file()
        and not _SKIP_DIRS & set(p.relative_to(FRONTEND).parts)
    ]


def test_frontend_reads_only_allowed_public_variables() -> None:
    found = _public_vars_in(_frontend_sources())
    assert "NEXT_PUBLIC_COMPOSER_API_URL" in found  # the walk really saw the sources
    assert found <= ALLOWED_PUBLIC_VARS


def test_builds_pass_only_allowed_public_variables() -> None:
    build_files = [FRONTEND / "Dockerfile", *sorted((ROOT / ".github/workflows").glob("*.yml"))]
    found = _public_vars_in(build_files)
    assert "NEXT_PUBLIC_COMPOSER_API_URL" in found
    assert found <= ALLOWED_PUBLIC_VARS


def test_pre_commit_hook_uses_the_ci_rules() -> None:
    hook = (ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    assert "gitleaks git" in hook
    assert "--staged" in hook
    assert ".gitleaks.toml" in hook
