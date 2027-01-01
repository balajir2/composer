# Threat model: source to production

> **Audience:** anyone who changes CI, deployment, infrastructure, authentication or secret handling.
> **Companion docs:** [secrets.md](secrets.md) (where secrets live, rotation, leaked-key response), [production-deployment.md](production-deployment.md) (release and rollback), [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md) (keyless bootstrap). Decision records: ADR-0044 and ADR-0045 in [`../decisions.md`](../decisions.md).

Composer's repository is public and has one maintainer. Production is two Cloud Run services and a Neon Postgres database, deployed from GitHub Actions. On 2026-12-09 a provider key was stolen from a developer machine and abused for real money, so this model assumes **any credential can leak**. The goal is that a leaked credential is worth little, cannot reach production by itself, and is noticed quickly.

Each row names what an attacker wants, how they would try, what stops them, and what is still open. "Open" items are tracked in [`../deferred-backlog.md`](../deferred-backlog.md#-security-follow-ups-after-the-keyless-cutover-2026-12-18).

## Assets

| Asset | Why it matters |
|---|---|
| Production data in Neon (users, workflows, executions, encrypted provider keys and OAuth tokens) | Confidentiality of every tenant |
| `ENCRYPTION_KEY`, `JWT_SECRET`, `NEXTAUTH_SECRET` | Decrypt stored credentials; forge sessions |
| Provider keys (LLM, search, scraping) | Direct financial loss when abused |
| The ability to deploy | Code execution in production, with every runtime secret |
| Google Cloud project control | All of the above, plus billing |

## Trust boundaries and controls

### 1. Source control (GitHub)

| Threat | Controls | Open |
|---|---|---|
| A secret is committed (even briefly) | gitleaks pre-commit hook; gitleaks over full history in CI with a detector self-test; GitHub secret scanning and push protection; `.env*` untracked and excluded from both Docker contexts | Hook is opt-in per clone |
| A malicious or careless change to workflows, Dockerfiles, migrations, auth or config | CODEOWNERS on those paths; workflow and migration policy tests | Branch protection does not yet require reviews, code owners, checks or resolved conversations, and admins can bypass (operator action) |
| A pull request (or fork) reads secrets or cloud credentials | CI reads no secrets; policy test fails if a PR-triggered workflow references any; no `pull_request_target`; cloud auth only in the deploy workflow | Same-repo branches still see repository-level secrets until provider keys move to the `live-providers` environment |
| Dependency or action supply chain | Actions pinned to full commit SHAs; images and tools pinned by digest; Dependabot PRs pass the same CI; pip-audit and npm audit gate with expiring exceptions (each needs owner, reachability, compensating control and expiry); npm is audited twice, production-only and full tree including dev tooling; a report the gate cannot read fails | Dependabot PRs still need human review |
| A code change slips through CI by posing as an architect-notes-only push | Only a pull-request *synchronize* whose pushed range (`--no-renames`) is entirely Markdown under `docs/architect/` may skip heavy jobs; pushes to `main`, opened PRs and any unreadable diff run everything; the always-running "CI required" job fails if a heavy job was skipped for anything else (`src/ci/changes.py`, policy tests in `tests/unit/ci/`); deploy-gcp.yml trusts only `push` runs | Branch protection must require the "CI required" check (operator, Q1) |

### 2. CI and release (GitHub Actions)

| Threat | Controls | Open |
|---|---|---|
| Deploying code that did not pass CI | Release starts only from a successful CI run for a push to this repository's main, re-verified in the job; manual runs need a SHA on main with a successful push CI run | |
| Deploying a different commit or image than the one tested and scanned | Every job checks out the verified SHA; images built once; the pushed OCI index is resolved (hash-checked, exactly one `linux/amd64` image) to the runtime digest that Trivy scans, the release deploys, and Cloud Run must record by exact equality; the index digest is kept for SBOM/provenance; release refuses tags and refuses the index itself | |
| A stolen long-lived deploy key | No JSON keys: GitHub OIDC through Workload Identity Federation. The provider accepts only this repository's id, refs/heads/main, the deploy workflow file, workflow_run or dispatch, and the three job environments; each identity is bound to repository id plus environment | The old `composer-deployer` JSON key and `GCP_SA_KEY` stay live until the first keyless release succeeds (bootstrap phase 5) |
| One compromised job doing everything | Separate identities per job: builder (push to one repository), migrator (one secret), deployer (two services, act as two runtime accounts); each bound to its own environment | |
| Unreviewed release | `production` environment with a required reviewer before migrate and release; the approver sees the scanned digests first; `migrate` and `release` refuse re-run attempts, so an earlier approval cannot be reused | One maintainer approves their own releases; the job environments carry no reviewer of their own |
| Secrets in logs or artifacts | Masked values; release evidence holds names and revisions only; E2E canary fails CI if a test secret appears in logs, Playwright output or the client bundle | |

### 3. Registry (Artifact Registry)

| Threat | Controls | Open |
|---|---|---|
| Image swapped after scanning | Deploy by digest only; SBOM and SLSA provenance attestations stored with each image | No admission policy (Binary Authorization) verifies attestations at deploy time |
| Secrets baked into images | `.dockerignore` excludes `.env*`; frontend image carries only build output; `NEXT_PUBLIC_*` allowlist test | |

### 4. Cloud control plane (Google Cloud)

| Threat | Controls | Open |
|---|---|---|
| Over-privileged identities | Deployer holds `run.developer` on two services and `actAs` on two runtime accounts; no project roles | Old broad roles stay until bootstrap phase 6; App Engine default account holds `roles/editor` |
| Configuration drift by hand | Every revision is created whole from `deploy/cloudrun/*.toml` (reviewed, CODEOWNERS); secrets pinned to versions; a release refuses when the live service has settings the config does not list; rollbacks use current config, so rotated secret versions never return | Settings outside those files (probes, ingress, IAM) are not yet declarative |
| Runaway spend | Billing hard cap (budget, Pub/Sub, function that unlinks billing); provider-side quotas | Cap acts hours late; no in-app kill switch for provider calls yet |

### 5. Runtime (Cloud Run)

| Threat | Controls | Open |
|---|---|---|
| Code execution in the backend turns into project takeover | Dedicated runtime accounts: backend reads its own secrets, enqueues on one queue, acts as `composer-tasks`; frontend reads one secret. No deploy, IAM or other-secret rights | Effective only after cutover (first keyless release) and phase 6 |
| Starting with unsafe defaults | Production refuses to start without real JWT secret, encryption key, database URL, internal OIDC identity, public URLs; on Cloud Run it refuses unless `ENVIRONMENT=production`. `JWT_SECRET` must be at least 32/48/64 bytes for HS256/HS384/HS512 in production, and an empty one refuses to start anywhere; the error never contains the value | The live secret's length is confirmed by the operator locally before this check ships, never printed or logged |
| Forged or confused session tokens | No asymmetric JWT is verified anywhere (the legacy Azure AD SSO exchange and its JWKS fetching were removed on 2026-12-18, so there is no attacker-reachable key lookup or outbound key fetch). One HMAC decoder (`decode_hmac_jwt`) with an HS256/HS384/HS512 allowlist; `alg: none`, asymmetric algorithms, key-shaped secrets (public key as HMAC secret), unsupported `crit`/`b64: false`, future `iat`, malformed time claims (401, not 500) and any `aud` are refused; expiry is exact. Regression tests pin each one ([architecture.md](../architecture.md#auth-model)) | |
| A bad revision serving users | Candidate gets no traffic until smoke checks pass; 5/25/100% with observation; automatic restore of the previous revision | Observation probes health and reads, not error rates |
| Abuse of internal endpoints | `/internal/*` requires a Google-signed OIDC token for `composer-tasks` | |

### 6. Database (Neon)

| Threat | Controls | Open |
|---|---|---|
| Concurrent or runaway migrations | Advisory lock with bounded wait; `lock_timeout` and `statement_timeout`; one release at a time | |
| A migration breaking the serving revision | Expand/contract policy test; migrations run before traffic moves; failure leaves the old revision serving; production is never downgraded | Policy is static analysis; data backfills need review |
| A rollback deploying code that needs what a contract step removed | The contract guard walks `main`'s history between the target's head and the database revision and refuses before deploying if any revision declares `CONTRACT_STEP`, or if the history is not provably linear; no override | Relies on contract steps being marked; the policy test enforces the marker for the destructive operations it detects |
| Credential reuse between app and migrations | App uses the pooled endpoint secret; migrator reads a separate direct-endpoint secret only it can access | Both may still be the same Neon role until a DDL-owner role is split out |

### 7. Third-party providers

| Threat | Controls | Open |
|---|---|---|
| A provider key leaks and is abused | Keys held centrally (Secret Manager or encrypted in Postgres); separate keys per environment; provider budgets and quotas; leaked-key runbook | Per-subsystem keys and quotas not yet applied everywhere |
| CI spends provider money | Pull-request CI has no provider keys; live-provider tests run weekly or on demand from a protected environment with a 20-minute limit | |

## Dependency vulnerabilities and audit exceptions

CI audits dependencies on every run through one gate, `src/security/dependency_audit.py`:

- **Python** (`pip-audit`): every advisory fails the build, because pip-audit reports no severity.
- **npm, twice:** once with `--omit=dev` (what ships in the images), and once over the full tree ("Tooling audit"), which covers the build and test tooling that runs on developer machines and CI runners. `high`, `critical` and any severity the gate does not recognise fail the build; `info`, `low` and `moderate` do not.
- **A report the gate cannot trust fails** (exit 2): an npm error object, an unknown format, a summary that counts advisories the parser did not find, or a pip-audit report that lists no dependencies.

Fix a finding by upgrading, within the same major version where possible. An exception goes in `security/audit-allowlist.json` only when no fix exists or the fix is a separate, larger change. Every entry needs all of these, or the gate refuses the file:

| Field | What it must say |
|---|---|
| `id`, `ecosystem`, `package` | The advisory and the affected package |
| `owner` | The person who re-reviews it |
| `rationale` | Why it is not exploitable here: the reachability analysis in this codebase, not the advisory's general severity |
| `surface` | The files or dependency chain affected |
| `compensating_control` | What stops exploitation until the fix lands, and how the entry will be removed |
| `expires` | At most 365 days out; keep it short. An expired entry fails CI again until someone re-reviews it |

Never relax the gate or a detector just to make CI pass. The allowlist file is the only record of current exceptions and their reasoning; the CHANGELOG records when entries were added and removed.

## Out of scope here

Application-level threats (authorization between tenants, SSRF, prompt injection in workflows) are covered by the security regression tests and the security review notes. They are listed only where they meet a deployment control above.
