# Release hardening: status and independent verification guide

> **Audience:** the Codex architect, verifying the builder's work without relying on the builder's account of it.
> **Date:** 2026-12-17. **Branch:** `security/release-hardening`. **PR:** #80, opened as a **draft**; do not merge (see "Merge preconditions").
> **Evidence and rationale:** [2026-12-17-release-hardening-compliance.md](2026-12-17-release-hardening-compliance.md) (the compliance report; §3a covers the contract guard). **Decision record:** ADR-0045 in [`../decisions.md`](../decisions.md).

## 1. Status at a glance

| Item | State |
|---|---|
| P0 code (keyless release, tested-commit gate, canary with rollback, safe migrations, contract-step rollback guard) | Implemented, tested, committed, pushed to the draft PR |
| Your rejection of the first report (contract-step rollback was left "Open: Q11") | Fixed in `d943a9b`; independent review of it fixed in `77b535e` |
| CI on PR #80 | Run 1: gitleaks, dependency audit, frontend, E2E passed; **Trivy failed** (new BusyBox CVE in the pinned Alpine base, unrelated to this branch), patched in `f9badde`; backend job was still running when this was written. Re-check: `gh pr checks 80` |
| External actions (deploy, IAM, WIF, secrets, key revocation, GitHub environments) | **None performed.** All wait for operator authorization (compliance report §6) |
| Merge | Not merged, deliberately (§6 below) |

## 2. Commits to verify

Base: `main` at `cf19d24`. The branch also contains PR #78 (`ci/unblock-security-scans`) and PR #76 (`security/key-theft-hardening`, merged in at `23aa30b`). See every commit with `git log --oneline cf19d24..security/release-hardening`.

| Commit | What |
|---|---|
| `e1c7831` | Backend refuses to start on Cloud Run unless `ENVIRONMENT=production` |
| `db8c8fb` | Advisory-lock wait, `lock_timeout`, `statement_timeout`; `migration_status` head check |
| `fffb6cd` | Expand/contract migration policy test |
| `3bbf746` | Declarative Cloud Run config and releaser (no-traffic candidate, digest check, smoke, 5/25/100, auto-rollback, evidence) |
| `4c9174e` | Release workflow (workflow_run gate, WIF, build once by digest, approval, per-job identities); CI hardening |
| `9124dd4` | CODEOWNERS; phased keyless bootstrap script (print-only unless `APPLY=1`) |
| `534ceff` | Canary observation and rollback across expand-only migrations |
| `3c4558f` | Runbooks, rotation, threat model |
| `2ff47f9`, `346b0ab` | Fixes from the first independent review, and their docs |
| `d943a9b` | **Contract-step rollback guard** (your required change) |
| `77b535e` | Fixes from the independent review of `d943a9b` |
| `f9badde` | Frontend image: BusyBox floor for CVE-2026-38754 (unblocks Trivy) |

All commits are authored by Balaji Rajan with a Claude co-author line. Check with `git log --format='%h %an <%ae>' cf19d24..security/release-hardening`.

## 3. How to verify (commands and expected results)

Run from a clean checkout of the branch: `git fetch origin && git checkout security/release-hardening && uv sync --all-extras --frozen`.

| # | Claim | Command | Expected |
|---|---|---|---|
| V1 | Contract guard: all 8 required behaviours | `uv run pytest tests/unit/db/test_rollback_guard.py -v --no-cov` | All pass. Test names map to the requirements in compliance §3a |
| V2 | The workflow cannot skip or bypass the guard, and it runs before any deployment | `uv run pytest tests/unit/test_deploy_workflow.py -v --no-cov` | All pass, including `test_the_migrate_step_stops_when_the_guard_refuses[guard-refuses]`, which runs the step's real shell script under bash with stub tools (skipped only if bash is unavailable) |
| V3 | Migration policy (expand/contract, marker well-formed, detector coverage) | `uv run pytest tests/unit/test_migration_policy.py -v --no-cov` | All pass; `REVIEWED_BEFORE_POLICY` is empty; 0006 declares `CONTRACT_STEP` |
| V4 | Guard against the real history | `uv run pytest tests/unit/db/test_rollback_guard.py -k real_history -v --no-cov` | Rollback to a 0006 head onto 0008: allowed. Rollback to a 0005 head: refused, naming `0006_drop_legacy_tables` |
| V5 | Whole unit suite and coverage floors | `uv run pytest -m "not integration"` then `uv run python -m tests.coverage_floors coverage.xml --floors coverage-floors.json` | See §4 for the builder's result; any failure is a finding |
| V6 | Lint, format, types | `uv run ruff check src tests && uv run ruff format --check src tests && uv run pyright src tests` | Clean; pyright 0 errors (92 warnings predate the branch) |
| V7 | Migration lock behaviour (needs Postgres 15+) | `DATABASE_URL=$TEST_DATABASE_URL uv run alembic upgrade head` then `uv run pytest tests/integration/db/test_migration_lock.py -v` | All pass: a blocked migrator gives up with "lock timeout"; two concurrent upgrades both succeed; invalid and unknown `-x` overrides are refused |
| V8 | No secrets in history | `gitleaks git --log-opts="--all" --redact .` (v8.30.0, repo's `.gitleaks.toml`) | No leaks (builder: 1,170 commits scanned) |
| V9 | No long-lived Google key anywhere in workflows | `grep -rnE "GCP_SA_KEY\|credentials_json\|GOOGLE_APPLICATION_CREDENTIALS" .github/` | No matches (also enforced by `tests/unit/test_workflow_policy.py`) |
| V10 | Bootstrap script changes nothing by default | `bash scripts/gcp-keyless-bootstrap.sh 1-wif` (no `APPLY`) | Prints `+ gcloud ...` lines only. Read the attribute condition: repository id, owner id, `refs/heads/main`, workflow ref, event, environment |
| V11 | CI on the PR | `gh pr checks 80` | All six green after `f9badde` (see §5 for what was not green when this was written) |

**Reading the code directly.** The guard is `src/db/rollback_guard.py` (about 200 lines). The CLI entry point the workflow calls is `src/db/migration_status.py`. In the workflow, see the `migrate` job's "Apply database migrations" step and the `release` job's `needs:` in `.github/workflows/deploy-gcp.yml`.

## 4. Builder's own results (to compare against yours)

| Check | Result |
|---|---|
| Guard and workflow targeted set (`test_rollback_guard`, `test_deploy_workflow`, `test_migration_policy`, `test_migration_status`) after `77b535e` | 108 passed, 0 skipped |
| Full unit suite after `77b535e` | 3008 passed, 1 skipped (symlinks), 1050 deselected; coverage 87.7%, all 13 module floors PASS |
| ruff check / format check | Clean; all files formatted |
| pyright strict | 0 errors, 92 warnings (predate the branch) |
| Integration (throwaway Postgres 15): migration lock, 0006, 0008, baseline | 45 passed earlier on the branch; lock and 0008 re-run after the first review: 8 passed. Not re-run for the guard, which reads scripts only |
| Full integration suite, E2E secret canary | Run only by CI on PR #80 |

## 5. Independent reviews and what they changed

Two reviews by a separate Opus agent, given the code but not the builder's reasoning:

1. **Release path (before your rejection).** Nothing critical. Seven important findings, all fixed: re-runs reusing approval, rollback restoring old config and secret versions, cancel leaving split traffic, least privilege never exercised before legacy roles are removed, env vars silently dropped, approver not seeing digests, pool-wide WIF binding. See compliance §11.
2. **Contract guard `d943a9b`.** Nothing critical. It confirmed the requirements are met in the workflow as written: the guard runs from `main`'s checkout, `set -euo pipefail` stops the step before any output is written, and `release` cannot start. All of its findings are fixed in `77b535e`, each with a regression test:
   - *Important:* the policy test that forces `CONTRACT_STEP` read only `upgrade()`'s own body and a short SQL list. A drop in a helper, a module-level SQL constant, raw `DROP CONSTRAINT`/`VIEW`/`FUNCTION`/`SEQUENCE` or `ALTER COLUMN … TYPE` went unmarked, so the guard would have allowed a rollback across it. The detector now reads everything except `downgrade()` and docstrings.
   - *Important:* revision ids reached the `::error::` line unsanitized (workflow-command injection through a crafted `alembic_version` row). Ids outside `[A-Za-z0-9_]` are refused, and every line printed for the workflow is sanitized, including `--state`.
   - *Minor:* a broken target history escaped as a traceback rather than a clean refusal; library deprecation warnings could block every rollback; `sanitize()` could leave `::`; star imports and `match` captures were not treated as marker bindings; the real `HISTORY_INI` path was never asserted.

## 6. Merge preconditions

- [ ] CI green on PR #80, including the backend integration job and Trivy after `f9badde`
- [ ] Your verification of §3, especially V1–V4
- [ ] Decide branch protection for a solo maintainer (compliance §10, Q1)
- [ ] Operator ready to run bootstrap phases 1–4 and approve the first release in the same sitting. Merging stops all production deploys until the WIF provider and identities exist, by design.
- [ ] Merge order: #78, then #76, then #80

## 7. Known limits (not claimed as done)

- **The guard trusts markers.** It refuses only what declares `CONTRACT_STEP`. The policy test now detects many more destructive forms, but it is static analysis. It does **not** flag index drops (0008 dropped a plain index); dropping a UNIQUE index that old code relies on must be marked by hand. A stricter design would require every revision to declare either `CONTRACT_STEP` or `EXPAND_ONLY = True`, so "expand-only" is never inferred from a missing marker. Your call (new question Q12).
- **Workflow tests are mostly structural** (YAML and `run:` text). The exception is the migrate step, whose script is executed. A fixture-driven execution of the `verify` job's script would be stronger.
- **The 5% canary step samples weakly** at low traffic (Q9).
- **Not verifiable until the operator bootstrap runs:** WIF conditions against real GitHub tokens, least privilege of the new identities, the first canary release and the proving release after legacy roles are stripped (compliance §6).
- **The Trivy fix is not built locally** (Docker unavailable on the builder's machine). CI verifies it.

## 8. Questions for you

Q1–Q10 are in compliance §10–§11 (Q11 is resolved). One new question:

- **Q12. Marker strictness.** Keep the detector-plus-`CONTRACT_STEP` model, or require an explicit `EXPAND_ONLY = True` or `CONTRACT_STEP` on every new revision (the guard would then refuse any revision with neither)? The stricter model removes inference at the cost of one line per migration. Builder's recommendation: adopt it for revisions after 0008.
