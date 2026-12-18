# Compliance report: credential containment and gated, reversible releases

> **Audience:** the Codex architect who issued the instruction, and the operator (Balaji) who must authorize the external steps.
> **Branch:** `security/release-hardening`. It is stacked on PR #78 (`ci/unblock-security-scans`, keeps provider keys out of PR CI) and has PR #76 (`security/key-theft-hardening`, pre-commit gitleaks, ADR-0044, billing cap) merged in. **Not pushed.** Nothing was deployed, rotated, revoked or deleted, and no external IAM was changed.
> **Architect review:** implementation at `5fbff38` approved, subject to CI and the operational merge gates; Q12 directed and implemented (§3b).
> **Date:** 2026-12-17. **Decision record:** ADR-0045 in [`../decisions.md`](../decisions.md).

## 1. Summary

The code side of every P0 item is implemented and tested. Its production effect waits on the operator bootstrap in §6, which needs explicit authorization. Until phase 1–4 of that bootstrap runs, **the new release workflow cannot deploy** (no WIF provider, identities or environments exist yet). The old key-based deploy is gone from the code, so merging this branch before the bootstrap pauses production deploys. That is intended: it fails closed.

The P1 items are partly done. §5 lists what is done, what is not, and why.

Four defects were found and fixed along the way. The first and fourth were in my own work; the other two were in existing docs and design:

1. **Public-URL readiness probe during canary.** Old revisions return `/ready` 503 once the schema moves past them, so probing `/ready` on the shared public URL would have rolled back every release that migrated. Fix: observe with `/health` plus the authenticated reads, and keep strict `/ready` on the candidate tag URL only (commit `534ceff`).
2. **Manual rollback across a migration.** An older commit does not know the newest Alembic revision, so `alembic upgrade head` and the head check would have failed. Fix: classify the database as behind, at-head or newer. A newer database is accepted only for a manual dispatch, and its candidate's `schema: mismatch` is accepted only with that proof.
3. **`ENCRYPTION_KEY` generation in four live docs** (`openssl rand -hex 32`). A key made that way decodes to 48 bytes and the backend refuses to start. Corrected to `openssl rand -base64 32`.
4. **Rollback across a contract step was allowed.** My first submission left this as an open question (Q11) while the workflow accepted every manual rollback onto a newer database. That was a known unsafe path, and the architect rightly rejected the report. It was worse than open: `0006_drop_legacy_tables` really is a contract step (images before phase 7 read the tables it drops), but it was exempted from the policy test without a marker, so a marker-based check would have missed it. Fix: the contract guard (§3a) and a `CONTRACT_STEP` on 0006.

## 2. Plan as executed (commits)

| Commit | What |
|---|---|
| `23aa30b` | Merge PR #76 into this branch (CHANGELOG conflict resolved, both entries kept) |
| `e1c7831` | Refuse to start on Cloud Run unless `ENVIRONMENT=production` |
| `db8c8fb` | Bounded advisory-lock wait, `lock_timeout`, `statement_timeout`; `migration_status` head check |
| `fffb6cd` | Expand/contract policy test for Alembic revisions |
| `3bbf746` | Declarative Cloud Run config + releaser (no-traffic candidate, digest check, smoke, 5/25/100, auto-rollback, evidence) |
| `4c9174e` | Release workflow rewrite (workflow_run gate, keyless WIF, build-once by digest, approval, per-job identities); CI timeouts, permissions, detector self-test, secrets canary; live-provider environment; workflow policy tests |
| `9124dd4` | CODEOWNERS; phased keyless bootstrap script |
| `534ceff` | Canary observation and rollback across expand-only migrations (defects 1–2 above) |
| `2ff47f9`, `346b0ab` | Independent-review fixes (§11) and their docs |
| the commit after `346b0ab` | Contract-step rollback guard (§3a, defect 4) |
| `3c4558f` | ADR-0045, runbooks, rotation checklist, threat model, CHANGELOG; doc fix (defect 3) |

## 3. Evidence table

Status: ✅ done and verified · 🟡 code done, needs operator action to take effect · ⚠️ partial · ❌ not done.

### P0: contain the credential risk

| # | Requirement | Status | Changed files | Tests / evidence | Operator action |
|---|---|---|---|---|---|
| 1 | Inventory credentials without values | ✅ | `docs/operations/secrets.md` "Credential inventory and rotation" | Read-only gcloud/gh metadata queries; §7 below | — |
| 2 | Rotation checklist (owner, env, consumers, order, validation, revocation) | ✅ | `docs/operations/secrets.md` | Doc review | — |
| 3 | Revoke leaked credentials | 🟡 | `scripts/gcp-keyless-bootstrap.sh` phase 6 | Dry-run output reviewed | Authorize phase 6; revoke GitHub `GOOGLE_API_KEY` at its provider (§7) |
| 4 | Signing/encryption rotation only with plans | ✅ (plan) / ❌ (tooling) | `secrets.md` | — | No re-encryption job exists (Q3) |
| 5 | Full-history gitleaks, redacted | ✅ | — | Local: `gitleaks git . --log-opts=--all --redact`: 1,170 commits, **no leaks**; CI job unchanged and passing on PR #78 | — |
| 6 | `.env` / `frontend/.env.local` untracked; only sanitized examples | ✅ | — | `git ls-files` shows only `.env.example`, `frontend/.env.example`; `test_secret_hygiene.py` | — |
| 7 | Local pre-commit + full-history CI scan, detectors not weakened | ✅ | `.githooks/pre-commit` (#76), `ci.yml` detector self-test | Hook refused a synthetic AWS + GitHub token commit (exit 1, no commit); CI self-test run locally: 2 leaks, exit 1 | Each clone: `git config core.hooksPath .githooks` |
| 8 | No secrets in `NEXT_PUBLIC_*`, ARG, layers, logs, outputs, artifacts, bundles | ✅ / ⚠️ | `ci.yml` canary step; `test_secret_hygiene.py` (#76) | Canary greps logs, Playwright output, `.next/static` (runs in CI, not run locally); release evidence holds no password (unit test) | Picker key: confirm API + referrer restriction (Q5) |

### P0: remove the long-lived GCP key

| # | Requirement | Status | Changed files | Tests | Operator action |
|---|---|---|---|---|---|
| 1 | OIDC + WIF in every workflow | 🟡 | `deploy-gcp.yml`, bootstrap phase 1 | `test_no_long_lived_cloud_key` (every workflow), `test_each_cloud_job_has_its_own_environment_and_identity` | Bootstrap phase 1 |
| 2 | `id-token: write` + `contents: read` only | ✅ | all workflows | `test_write_scopes_are_only_the_oidc_token`, `test_default_token_has_no_permissions` | — |
| 3 | Bound to exact repo + protected main/environment | 🟡 | bootstrap phase 1: condition on repository_id, owner id, `refs/heads/main`, workflow_ref, event, environment; identities bound to `repository_id:environment` | Dry-run reviewed; independent review found the claims match what GitHub issues for `workflow_run` (§11) | Phase 1, 4 |
| 4 | Separate identities | 🟡 | builder, migrator, deployer, backend runtime, frontend runtime; `composer-tasks` stays the Tasks/Scheduler caller | Workflow tests; config tests reject the default compute SA | Phase 2 |
| 5 | Least privilege; deployer not Owner/Editor/SM Admin | 🟡 | Deployer: `run.developer` on 2 services, `actAs` on 2 runtime SAs, read-only `run.viewer` and `artifactregistry.reader` | Script review; proven only by the release after phase 5 | Phases 2, 5 |
| 6 | Delete deployer keys, remove `GCP_SA_KEY` | 🟡 | phase 6 | Inventory: **one** user-managed key on `composer-deployer` (created 2026-05-27) | Phase 5, after one keyless release succeeds |
| 7 | Runbooks stop instructing JSON keys | ✅ | `gcp-cloud-run-setup.md`, `incident-response.md`, workflow header | `grep` shows no JSON-key instructions outside archive | — |

### P0: prevent unverified production deployments

| # | Requirement | Status | Changed files | Tests | Operator action |
|---|---|---|---|---|---|
| 1 | No deploy before CI passes | ✅ | `deploy-gcp.yml` (`workflow_run` on CI completed) | `test_runs_only_after_ci_or_by_manual_dispatch` | — |
| 2 | Deploy only the SHA that passed all checks | ✅ | `verify` job | `test_verify_rejects_failed_fork_and_non_push_runs`, `test_every_later_job_checks_out_the_verified_commit`, `test_ci_checks_cannot_pass_while_a_step_failed`, `test_ci_runs_every_required_gate` | — |
| 3 | workflow_run verifying SHA + conclusion; never a different main SHA | ✅ | `verify` job: conclusion, event, branch, repo, workflow path, SHA == main head (else skip); dispatch: SHA on main + successful push CI | as above | — |
| 4 | Protected `production` environment, reviewers, branch restriction, env-scoped config | 🟡 | `approve` job; smoke secret scoped to `production-deploy` | `test_each_cloud_job…` | Phase 4 (Q1: solo reviewer) |
| 5 | No production secrets to PR workflows | ✅ | `ci.yml` reads none (#78); live keys to `live-providers` env | `test_workflows_reachable_from_pull_requests_read_no_secrets`, `test_no_workflow_runs_untrusted_code_with_base_privileges`, `test_no_cloud_credentials_outside_the_deploy_workflow` | Move provider secrets to the `live-providers` environment, then delete the repo-level copies |
| 6 | Timeouts + least-privilege permissions on every job | ✅ | all 3 workflows | `test_every_job_has_a_timeout_and_explicit_permissions` | — |

### P0: atomic and reversible deployment

| # | Requirement | Status | Changed files | Tests |
|---|---|---|---|---|
| 1 | Build once, deploy by digest | ✅ | `build` job; `cloudrun.py` refuses non-digest images | `test_images_are_built_once_without_mutable_tags`, `test_the_scanned_digest_is_the_deployed_digest`; releaser unit tests (non-digest refused, revision digest mismatch → rollback) |
| 2 | SBOM + provenance retained with artifact | ✅ | BuildKit attestations stored with the digest in Artifact Registry | workflow test | Check: `scripts/artifact-registry-cleanup-policies.json` must not delete attestations of rollback targets (Q7) |
| 3 | Scan exact digest | ✅ | Trivy on the pulled `@sha256` ref | workflow test |
| 4 | Candidate with no traffic | ✅ | `--no-traffic --tag c-<sha12>` | releaser unit tests |
| 5 | Readiness + authenticated functional smoke on candidate | ✅ | `/ready`, login as non-admin smoke account, `/auth/me` (identity match), `/workflows`; frontend `/login` + CSP | 6 parametrized smoke-failure tests |
| 6 | Progressive 5→25→100 with observation | ✅ | 120 s per step, `/health` + authenticated reads on the public URL | happy-path order test; public `/ready` 503 does not fail a release |
| 7 | Auto-restore previous revision; keep diagnostics | ✅ | `_restore` for both services; candidate conditions in evidence | observation failure, frontend-after-backend failure, restore failure → `rollback_failed` |
| 8 | Record SHA, digest, DB revision, Cloud Run revision, actor, run, rollback target | ✅ | release summary + `release-evidence.json` (400-day retention) | `test_release_evidence_is_always_recorded` |
| 9 | One declarative revision, no follow-up `services update` | ✅ | `deploy/cloudrun/*.toml`, one `gcloud run deploy` (`--env-vars-file`, `--set-secrets`) | `test_release_is_one_declarative_step_with_no_service_mutation`; config tests |
| 10 | Frontend/CORS never proceed after backend failure | ✅ | CORS origins live in `backend.toml`; any failure restores both | frontend-after-backend test |

### P0: safe database migrations

| # | Requirement | Status | Changed files | Tests |
|---|---|---|---|---|
| 1 | Direct endpoint for migrations, pooled for app | 🟡 | migrator secret must not contain `-pooler`; app uses `composer-database-url` (pooled) | workflow test | Phase 3 creates the migrator secret |
| 2 | Dedicated migrator identity | 🟡 | `composer-migrator` reads only its secret | workflow test | Phase 2–3; separate Neon DDL role (Q4) |
| 3 | Advisory lock | ✅ (existed) | `env.py` | **Integration, run locally on Postgres 15:** two concurrent `upgrade head` both exit 0 and apply once; a blocked migrator gives up with "lock timeout" |
| 4 | `lock_timeout`, `statement_timeout` | ✅ | `env.py` (120 s lock wait, 10 s DDL lock, 10 min statement; validated `-x` overrides) | injection attempt via `-x` refused (integration) |
| 5–6 | Expand/contract; no destructive change with the first release that stops using it | ✅ (static) | `test_migration_policy.py` (`CONTRACT_STEP` required) | Policy tests plus a well-formedness check on every revision's marker; the exemption list is now empty (0006 declares `CONTRACT_STEP`) |
| 7 | Alembic current == head before promotion | ✅ | `migration_status` (behind / at-head / newer) | 12 unit tests; CLI checked against a real database, including a simulated newer revision |
| 8 | Failed migration leaves old revision serving | ✅ | migrate runs before any deploy | job-order test |
| 9 | No automatic production downgrade | ✅ | no `alembic downgrade` anywhere in the workflow | workflow test |

## 3a. Contract-step rollback guard

| Requirement | Implementation | Evidence |
|---|---|---|
| Target head and database revision, from the verified `main` checkout | The `migrate` job runs `python -m src.db.migration_status --ini target/alembic.ini --allow-newer` from the root (`main`, `config_sha`) checkout. The target head comes from the target's scripts, the database revision from Alembic's version table, the history from `main`'s `alembic.ini` (`HISTORY_INI`) | `test_the_contract_guard_runs_before_any_deployment` (runs from root, not `target`) |
| Walk the ordered revisions between them | `check_rollback` follows `down_revision` from the database revision to the target head in `main`'s history, then checks oldest first | `test_a_contract_revision_among_several_intervening_revisions_refuses` |
| Refuse if any intervening revision declares a valid module-level `CONTRACT_STEP` | `contract_step()` parses the source (AST, never imported): exactly one module-level binding to a string literal of at least 20 characters. The policy test uses the same parser | `test_one_intervening_contract_revision_refuses`, `test_the_contract_revision_being_the_database_revision_refuses`, `test_real_history_refuses_rolling_back_across_0006` |
| Fail closed on unknown, malformed, branched, ambiguous or unreachable history | Refuses: more than one head (`main` or target), merges, branch points, `depends_on`, cycles, missing parents and duplicate revisions (Alembic warnings raised as errors), a database revision or target head unknown to `main`, a target history that differs from `main`'s below its head, a target that is not an ancestor of the database revision, a database not at exactly one revision, and a marker that is malformed, unparseable or bound anywhere else | `test_a_malformed_contract_marker_refuses` (6 forms), `test_a_missing_parent_revision_refuses`, `test_a_duplicated_revision_refuses`, `test_a_branched_history_with_two_heads_refuses`, `test_a_merge_between_target_and_database_refuses`, `test_a_target_with_several_heads_refuses`, `test_a_database_not_at_exactly_one_revision_refuses` (2), `test_a_database_revision_unknown_to_main_refuses`, `test_a_target_head_unknown_to_main_refuses`, `test_a_target_newer_than_the_database_is_not_an_ancestor`, `test_a_target_whose_history_differs_from_main_refuses`, `test_cli_allow_newer_fails_closed_on_a_malformed_history` |
| Fail before any candidate deployment or traffic change | Refusal exits 1 inside `migrate` (under `set -euo pipefail`); `release` needs `migrate` and has no job condition; no `continue-on-error` | `test_the_contract_guard_runs_before_any_deployment`; `test_the_migrate_step_stops_when_the_guard_refuses[guard-refuses]` runs the step's real script under bash with stub tools: the step fails and writes no `revision` output |
| Report the blocking revision and a sanitized description | `::error::Rollback refused: … <revision> (CONTRACT_STEP: <description>)`; descriptions are reduced to one printable line, `::` and `%` neutralised against workflow-command injection, at most 200 characters | `test_cli_allow_newer_refuses_a_contract_rollback`, `test_the_reported_description_is_sanitized`, `test_sanitize_bounds_length_and_strips_control_characters` |
| No override flag | The CLI accepts only `--ini`, `--state`, `--allow-newer`; the guard is inside `--allow-newer`; the workflow uses `--allow-newer` once, with no `||` fallback and no input besides `sha` | `test_cli_has_no_option_to_skip_the_guard`, `test_the_workflow_cannot_bypass_the_contract_guard` |
| Rollback still works when everything in between is expand-only | Returns the database revision; the workflow proceeds with `state=newer` | `test_expand_only_revisions_after_the_target_allow_the_rollback`, `test_a_contract_step_at_or_below_the_target_does_not_block`, `test_real_history_allows_rolling_back_across_expand_only_0007_and_0008`, `test_cli_allow_newer_accepts_an_expand_only_rollback`, `test_the_migrate_step_stops_when_the_guard_refuses[guard-allows]` |

**Effect on production today.** The only contract step in the history is `0006_drop_legacy_tables`, so a dispatch rolling back to any commit whose head is below 0006 is refused. Commits at 0006 or 0007 can still be rolled back to with production at 0008 (0007 and 0008 are expand-only). Adding the constant to 0006 changes no schema: Alembic ignores it.

## 3b. Every revision classifies itself (Q12)

Directed by the architect with the approval of `5fbff38`.

| Requirement | Implementation | Evidence |
|---|---|---|
| Every revision after `0008` declares exactly one of `EXPAND_ONLY = True` or `CONTRACT_STEP` | `classify()` in `src/db/rollback_guard.py`; `test_every_revision_after_0008_classifies_itself` runs on every revision file in CI | `test_classify_valid_markers`, `test_policy_refuses_unclassified_and_contradictory_revisions` |
| CI fails on neither marker | Policy test asserts the classification is not `unclassified` | `test_classify_reports_a_missing_marker_as_unclassified`, `test_policy_refuses_unclassified_and_contradictory_revisions` |
| CI fails on both markers | `classify()` raises | `test_declaring_both_markers_is_malformed`, `test_rollback_across_a_revision_with_both_markers_refuses` |
| CI fails on malformed, reassigned, imported, computed or non-module-level markers | One parser for both names: exactly one module-level `name = <literal>`; any other binding anywhere (second or augmented or annotated assignment, `del`, import, star import, def/class name, match capture, attribute store, the name as a string such as `globals()["…"]`) is malformed | `test_malformed_markers_are_refused` (16 forms), `test_a_malformed_contract_marker_refuses`, `test_obscure_bindings_are_malformed` |
| `EXPAND_ONLY` only as the literal `True` | `value is True` on an `ast.Constant` | `expand-false`, `-int`, `-string`, `-expression`, `-call` cases |
| `CONTRACT_STEP` meets the existing description rules | String literal, at least 20 characters after stripping; concatenations and f-strings are refused | `contract-concatenated`, `contract-fstring`, `short`, `not-a-string` cases |
| `EXPAND_ONLY` cannot hide a destructive change | Policy test runs the destructive-operation detector on `EXPAND_ONLY` revisions | `test_policy_refuses_unclassified_and_contradictory_revisions` |
| Rollback fails closed across an unclassified post-0008 revision | The guard refuses an `unclassified` revision not in `GRANDFATHERED_REVISIONS` | `test_rollback_across_an_unclassified_revision_refuses`, `test_real_history_refuses_an_unclassified_revision_after_0008` |
| `0001`–`0008` grandfathered; history not rewritten beyond 0006's marker | `GRANDFATHERED_REVISIONS`, by revision id; no migration file changed in this step | `test_grandfathered_revisions_are_exactly_0001_to_0008`, `test_real_history_allows_a_classified_expand_revision_after_0008` (crosses unclassified 0008, allowed) |
| Authors are told | `script.py.mako` explains both markers and pre-fills neither; "Writing a migration" in `docs/getting-started.md` | `test_the_revision_template_asks_for_a_classification` |

## 4. Required tests

| # | Test | How it is covered | Result |
|---|---|---|---|
| 1 | Fork PR cannot reach secrets | Static: PR-triggered workflows reference no secrets; no `pull_request_target`; cloud auth only in deploy; `verify` rejects non-push and foreign-repo runs; WIF condition rejects non-main refs | Pass (static). **Not exercised with a real fork PR.** |
| 2 | Synthetic secret fails locally and in CI | Hook on a real commit; CI self-test command run locally | Pass (both) |
| 3 | Failed required check prevents deploy | `verify` `if:` + in-step conclusion check; CI jobs cannot be skipped or `continue-on-error` | Pass (static) |
| 4 | Deploys the tested commit and scanned digest | workflow tests + releaser digest check | Pass |
| 5 | Bad candidate gets no traffic | releaser tests (every smoke failure: candidate never in any traffic split) | Pass |
| 6 | Post-promotion smoke failure restores prior revision | observation failure at 25%; frontend failure after backend at 100% | Pass |
| 7 | Missing config prevents promotion | config validation (8+ cases), `check` step before auth, smoke env required, `COMPOSER_API_URL` preflight, Cloud Run fail-closed startup | Pass |
| 8 | Concurrent migrations serialize | integration test on Postgres 15 | Pass (local) |
| 9 | Old revisions work after an additive migration | Static expand/contract policy; at runtime the canary's public-URL reads hit the old revision on the new schema | ⚠️ No dedicated runtime test of "previous release's code against the new schema" |
| 10 | Logs/artifacts free of synthetic secrets | E2E canary step; password absent from gcloud args, evidence and errors (unit) | Pass (unit); **canary step runs only in CI** |

## 5. P1 status

| Item | Status | Notes |
|---|---|---|
| 1 Fail closed on missing config | ✅ | Existing checks + new Cloud Run `ENVIRONMENT` check (4 tests) |
| 2 Versioned Secret Manager refs; avoid shell copies | ⚠️ | All runtime refs pinned. The migrator URL still passes through a masked shell variable |
| 3 Actions pinned by SHA; Dependabot | ✅ | Already true; now enforced by `test_third_party_actions_are_pinned_to_a_full_commit` |
| 4 CODEOWNERS | 🟡 | File added; enforcement needs branch protection (Q1) |
| 5 Protect main | 🟡 | Today: no required checks or reviews, no conversation resolution, `enforce_admins` off. Operator action (Q1) |
| 6 Leakage review of logs/traces/exceptions/outputs | ❌ | Not re-audited in this pass; `src/telemetry/redaction.py` exists |
| 7 Redaction regression tests across API responses, workflow documents, execution events, rendered config | ⚠️ | Logs and bundle (canary) and release evidence covered; the other surfaces not added here |
| 8 Rate limits on auth, reset, external invoke, admin key verify, provider calls | ⚠️ | Auth, reset and run routes already limited; admin key verification and provider calls not audited |
| 9 Audit log of privileged actions and key lifecycle | ❌ | Needs a new table (Alembic revision) and a design decision (Q6) |
| 10 Runtime SAs cannot deploy, mutate IAM or read other secrets | 🟡 | Designed in config and bootstrap; effective after the first keyless release and phase 6 |
| Provider: budgets, quotas, restrictions | 🟡 | Operator, per provider console |
| Provider: per-environment / per-subsystem keys | 🟡 | Documented; operator |
| Provider: PR/CI never get live keys | ✅ | #78 plus policy tests plus `live-providers` environment |
| Provider: live smoke in protected env, tight timeout | 🟡 | Workflow done (20 min); environment and secret move are operator steps |
| Provider: kill switch without deploy | ❌ | Design choice needed (Q2) |

## 6. Operator actions, in order (each needs explicit authorization)

1. Review and merge #78, then #76, then this branch (or merge this one, which contains both).
2. `scripts/gcp-keyless-bootstrap.sh 1-wif`, then `2-identities`, `3-secrets`, `4-github`. Run each first without `APPLY=1` and read the printed commands.
3. In the app, create the non-admin smoke account; set `PRODUCTION_SMOKE_EMAIL` (variable) and `PRODUCTION_SMOKE_PASSWORD` (secret) on the `production-deploy` environment.
4. Move the live-provider keys to the `live-providers` environment and delete the repository-level copies.
5. Let one release run end to end (approve it). Confirm the summary shows `promoted` and both services run as the new runtime accounts.
6. `5-strip-legacy` (removes Editor from the default compute account and the deployer's broad roles), then **release again**: only this release proves the narrow roles suffice.
7. `6-revoke-key` (deletes the deployer JSON key and `GCP_SA_KEY`).
8. Branch protection on `main`: required checks (the six CI jobs), code-owner review, resolved conversations, no force-push; decide admin bypass (Q1).
9. Revoke GitHub `GOOGLE_API_KEY` at Google (it predates the theft; §7); disable `composer-encryption-key` v1 once confirmed unused (Q3).

## 7. Inventory findings that need attention (metadata only)

- **Runtime has `roles/editor`.** Both Cloud Run services run as the default compute account, which holds Editor and project-wide secret access. A backend compromise is a project compromise today. The new runtime accounts fix this after step 5–6.
- **The App Engine default account also holds `roles/editor`.** It is not used by Composer as far as the code shows; not touched by the script (Q8).
- **One deployer JSON key**, live since 2026-05-27, stored as `GCP_SA_KEY`.
- **GitHub repository secrets from 2026-04-20** (`GOOGLE_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `TAVILY_API_KEY`, `FIRECRAWL_API_KEY`, `SERPER_API_KEY`, `BROWSERLESS_API_KEY`, `LANGCHAIN_API_KEY`) were never rotated after the 2026-12-09 theft. Only `ANTHROPIC_API_KEY` was (2026-12-11). Treat all of them as exposed.
- **`composer-encryption-key` has two enabled versions** (v1, v2; production reads v2).
- **Production secrets are referenced as `:latest`** today. This branch pins them to the current versions (DB 1, JWT 1, encryption 2, others 1).
- **Production pulls images by mutable tag** today (`backend:<sha>`, not a digest).
- **Full-history gitleaks**: clean.

## 8. Deviations from the instruction

- **Approval is a separate job, and migrate and release use their own environments.** GitHub asks for approval once per job that names a reviewer-protected environment. So `production` (with a reviewer) gates two jobs that use `production-migrate` and `production-deploy` (no reviewer, main only). The WIF condition limits tokens to this workflow file on main, so no other workflow can use those environments' identities.
- **Docs-only commits now release too.** `paths-ignore` does not apply to `workflow_run`. The in-app documentation ships inside the image, so this is arguably correct.
- **The canary observes liveness and reads, not `/ready`, on the public URL** (defect 1 above).
- **Candidate smoke uses JWT login.** Per-user API keys only work on `/api/run/{slug}`, which would execute a workflow.
- **The Picker key stays a `NEXT_PUBLIC` build argument.** It is public by design, and `provenance: mode=max` records build arguments in the attestation.
- **Release config comes from `main`, images from the released commit.** The instruction says to deploy the tested commit; the image is exactly that. The configuration is taken from `main` as verified so that a rollback cannot restore a rotated secret version (review finding 2). For automatic releases both are the same commit.
- **Re-runs of `migrate` and `release` are refused** (review finding 1). Retrying means a new dispatch, through approval again.
- **Release refuses on unmanaged live settings** (review finding 5). Two hand-set marker variables that no code reads are retired explicitly in `backend.toml`.
- **No startup-probe or ingress changes.** Cloud Run keeps its existing TCP startup probe. `/ready` must not become the startup probe (rollback onto a newer schema).

## 9. Verification run (exact results)

| Check | Result |
|---|---|
| `pytest -m "not integration"` (full unit suite, with the contract guard) | 2989 passed, 1 skipped (symlinks), 1050 deselected; `tests.coverage_floors`: overall 87.7%, 13 module floors PASS |
| Contract guard targeted set (`test_rollback_guard`, `test_deploy_workflow`, `test_migration_policy`, `test_migration_status`) | 89 passed, 0 skipped (both bash-executed step tests ran, under Git for Windows bash) |
| New and changed unit tests (release, workflow policy, deploy workflow, migration status, migration policy) | 280 passed |
| Migration policy + config validation + secret hygiene | 12 + 28 + 5 passed |
| Integration on Postgres 15 (throwaway container): migration lock, 0006, 0008, baseline | 45 passed; re-run after the review fixes (lock + 0008, incl. the unknown `-x` key test): 8 passed. Not re-run for the contract guard: it needs no database (the guard reads scripts; the database revision is an input), and 0006 gained only a module constant Alembic ignores |
| `ruff check src tests` | All checks passed |
| `ruff format --check src tests` | 684 files already formatted |
| `pyright src tests` (strict) | 0 errors (92 warnings that predate this branch) |
| `scripts/check_doc_links.py` | All links resolve |
| Full integration suite | **Not run locally**; runs in CI on push |
| E2E canary step | **Not run locally**; runs in CI |
| Independent Opus review of the release path | See §11 |

Local note: the venv had drifted from `uv.lock` (`langchain-anthropic` 1.6.1 vs 1.7.13), which caused a pyright error in an untouched file. `uv sync --frozen` fixed it; CI was not affected.

## 10. Questions for the architect

1. **Solo maintainer vs required reviews.** The repository has one collaborator. GitHub will not let you approve your own pull request, and "prevent self-review" on the `production` environment would block every release. Options: (a) required reviews with admin bypass as the documented break-glass path; (b) no required PR review, but required checks plus code owners plus environment approval by the same person; (c) add a second trusted reviewer account. Recommendation: (b) now, (c) when a second maintainer exists. Which do you want?
2. **Provider kill switch.** Should it be (a) an admin-only database flag checked in `build_chat_model` and the tool providers (instant, no new revision, needs an Alembic revision and an admin UI toggle), or (b) an env var in `backend.toml` (needs a release)? Recommendation: (a).
3. **`ENCRYPTION_KEY` rotation tooling.** Ciphertext has no key id, so rotation needs a versioned format (`enc:v2:<kid>:…`) and a re-encryption job. Build that now, or keep rotation blocked until a leak forces it? Also: may v1 of the secret be disabled? Nothing in production reads v1, but data written before the v2 rotation may still be under v1; that needs a decrypt check, not a guess.
4. **Neon roles.** Split a schema-owner role for the migrator from a DML-only application role? It changes table ownership and needs a one-off migration run by an operator.
5. **Picker key.** Keep `NEXT_PUBLIC_GOOGLE_PICKER_API_KEY` as a public build argument, provided the operator confirms the API and HTTP-referrer restrictions on it?
6. **Audit log (P1-9).** New `audit_events` table (actor, action, target, request id, no secret values), written by admin routes and key lifecycle events, with retention? It needs an Alembic revision; confirm scope before I start.
7. **Artifact Registry cleanup policy.** Should images (and their attestations) that are a recorded rollback target be kept for a fixed window, for example the last 10 released digests?
8. **App Engine default account with Editor.** Remove the role, or delete the account, if App Engine is unused in this project?
9. **Observation window.** 120 s per step per service makes a release take about 12 minutes of observation. Keep it, or shorten the 5% step?

## 11. Independent review

An Opus reviewer with no access to my reasoning read the diff. It found **nothing critical**: no path for a fork or pull request to get cloud credentials or deploy its code. It confirmed that the WIF claims (`ref`, `workflow_ref`) match what GitHub issues for `workflow_run`, that untrusted values reach scripts only through `env:`, and that the lock SQL is correct. Each finding was checked against the code before acting:

| # | Finding | Verdict | Disposition |
|---|---|---|---|
| 1 | Re-running only `release` reuses an old approval and outputs | Valid | Fixed: `migrate`/`release` refuse `run_attempt > 1` (test) |
| 2 | Rollback also rolls back config and pinned secret versions | Valid, serious | Fixed: config and tooling from `main` as verified, images from the released SHA, migrations classified against the released commit's own scripts (`--ini`; checked against a real pre-0008 checkout: `newer`) |
| 3 | Cancel or timeout leaves traffic split | Valid | Fixed: restore on `BaseException`, SIGTERM raises (test) |
| 4 | Least privilege is never exercised before legacy roles are stripped | Valid | Fixed: `run.viewer` + `artifactregistry.reader` added; order is now strip, release again, then revoke the key |
| 5 | Release silently drops hand-set env vars | Not true today (the TOMLs mirror every live name; the two left out are read by nothing), but a real future risk | Fixed: drift guard plus explicit `[retire]` (tests) |
| 6 | Approver does not see digests before approving | Valid | Fixed: summary written in `build` (test) |
| 7 | WIF binding by environment name is pool-wide | Valid | Fixed: bind `repository_id:environment` |
| — | Failed candidate keeps its tag URL | Valid | Fixed (tests) |
| — | No check that a new revision was made | Valid | Fixed (test) |
| — | CODEOWNERS gaps (dependency pins, `alembic.ini`, guard tests, `record_doc_dates.py`) | Valid | Fixed |
| — | `DATABASE_URL` exported before `uv sync`; doc dates recorded after auth | Valid | Fixed (tests) |
| — | Unknown `-x` keys ignored; runbook implied the workflow passes `-x` | Valid | Fixed: unknown keys refused (integration test); runbook corrected |
| — | Policy misses `alter_column(type_=…)` | Valid | Fixed. Non-concurrent index creation is a lock concern, not compatibility: left |
| — | `newer` cannot detect a rollback across an applied contract step | Valid | Fixed: contract guard, §3a (first submitted as an open question; the architect required the fix) |
| — | 5% step samples the candidate weakly | Valid | Open: Q9 |
| — | Workflow tests match substrings of `run:` text | Valid | Open: executing the verify script against fixture events would be stronger; noted as a limitation |
| — | `provenance: mode=max` records build args | Valid | Documented; only the public Picker key is passed |

### Further questions raised by the review

10. **Reviewers on the job environments too?** Re-runs are now refused in the workflow itself. Adding the reviewer to `production-migrate` and `production-deploy` as well would be defence in depth, at the cost of three approvals per release. Recommendation: no, given the re-run guard plus CODEOWNERS on the workflow.
11. **Rolling back across a contract step.** Resolved, not open: implemented as directed (§3a), with no override.
12. **Marker strictness.** Resolved: the architect directed it with the approval of `5fbff38`; implemented (§3b).

### Review of the contract guard (`d943a9b`)

A second independent review found nothing critical; two important and five minor findings, all fixed in `77b535e` with regression tests. Details, and the commands to verify everything independently: [2026-12-17-release-hardening-verification.md](2026-12-17-release-hardening-verification.md).
