# Changelog

All notable changes to Composer will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

Composer is deployed continuously: every merge to `main` runs `.github/workflows/deploy-gcp.yml`, which applies Alembic migrations and then rolls out both the backend (`composer-backend`) and the frontend (`composer-frontend`) to Cloud Run. There are no numbered releases; the app reports version `0.1.0`. Entries under **[Unreleased]** are merged on a branch but not yet live. When a branch merges, its entries move under the **Live in production** heading and that heading's commit and date are updated.

## [Unreleased]

### Changed — Live LLM tests use current models and keys from `live-providers` (2027-01-01)

- **Why:** the live provider smoke failed on OpenAI and Gemini. First their repository keys from 2026-04-20 were rejected; with new keys, the models were: OpenAI shut `gpt-5-nano` down on 2026-12-11 (replacement `gpt-6-luna`), and Google no longer serves `gemini-2.5-flash` to new keys (it suggests `gemini-3.5-flash-lite`).
- **What:** `test_agent_providers.py` uses `openai/gpt-6-luna` and `google/gemini-3.5-flash-lite`. The four LLM test keys (Anthropic, OpenAI, Google, Groq) are new low-quota keys in the `live-providers` environment, and their repository copies are deleted; `docs/operations/secrets.md` records it. Three unused repository secrets are deleted and no longer passed to the live smoke: `SERPER_API_KEY`, `BROWSERLESS_API_KEY` and `LANGCHAIN_API_KEY` (no live test read them, and the test setups strip LangSmith keys anyway). `GCP_SA_KEY` is deleted from GitHub too, since deploys have been keyless since 2026-12-18; the service-account key itself goes in bootstrap phase 6. The Tavily and Firecrawl keys are new keys in `live-providers` too, and their repository copies are deleted. The only repository secret left is the public Picker key.

### Changed — Per-project billing caps stop only their own project (2027-01-01)

- **Why:** the `billing-cap` function detached every project on the billing account whenever any budget on its topic was reached, so one capped project reaching its limit would have taken all the others, Composer production included, down with it.
- **What:** the function reads the reporting budget's project filter and detaches only those projects; a budget with no project filter (the account-wide cap) still detaches everything, and so does a budget whose scope cannot be read when it is reached. Each report now also logs the budget's scope. The decision lives in `security/billing-cap/scope.py` with unit tests. See `docs/operations/secrets.md`.

### Changed — January 2027 dependency batch (2027-01-01)

- **Why:** Dependabot opened eleven pull requests on 1 January (#90 to #100), and every one failed the npm tooling audit because advisories published after 24 December (js-yaml, minimatch, zod) also failed `main`. Taking them together, with the audit fixes, is one review and one deploy instead of eleven.
- **Backend:** the Python group (FastAPI 0.170, LangGraph 1.3, LangChain 1.7 and langchain-core 1.9, langchain-openai, langchain-google-genai, LangSmith 0.18, httpx 0.29, pytest-httpx 1.0 and others), uvicorn 0.58, SQLAlchemy 2.1.10, psycopg 3.3.11, cryptography 51. **langchain-anthropic 1.9.3**, and its limit moves from `<1.8` to `<1.10`: since 1.9.1 a Claude stream that ends without a stop reason raises a retryable error instead of returning a cut-off reply as complete, and 1.9.3 reads structured output from the last text block, so a reply with text before a tool call no longer yields a stale object. The Anthropic SDK requirement and the API-version handling of ADR-0042 are unchanged.
- **Security:** `e2b` 2.68 no longer depends on `wcmatch` (GHSA-5fhc-4v76-7q52). LangSmith, the LangGraph SDK and the Postgres checkpointer replaced `orjson`, which has three unfixed advisories, with `meteorjson`, Trail of Bits' temporary fork of it (verified: PyPI provenance from `trailofbits/meteorjson`). Whether `meteorjson` 3.13.0 carries the fix for the critical orjson serializer advisory (GHSA-x24x-6cph-g679) is not confirmed upstream; it is no worse than the `orjson` it replaces. Pillow 13.0.0 has an advisory with no fix yet (GHSA-rr9w-vmjp-9cg9).
- **Frontend:** the npm group (Next.js 16.5, react-query, react-hook-form and others), mermaid 13 (a rewrite; `initialize` and `render` unchanged), jsdom 31, and **zod 4.6** (GHSA-mrhx-c7xc-m3w5; zod 3 has no fix). The Start-form schema is now typed as `StartFormSchema` so the form resolver accepts it under zod 4. `npm audit` reports no vulnerabilities, dev tools included.
- **Dependabot:** `@types/node` major updates are ignored, because the frontend image runs Node 24 and the types must not offer APIs it lacks. #95 (`@types/node` 26) is not taken.
- **CI:** `astral-sh/setup-uv` 10.4.2, `actions/setup-node` 7.2.0 and `google-github-actions/auth` 3.1.0 (#91).

### Added — File Write saves JSON and writes to Google Drive; the Drive trigger passes the file's details; Extract known values (2026-12-24)

- **Why:** a designer could not build "take each PDF from a Drive folder, extract it, put the JSON in another Drive folder". File Write wrote only to the server's disk, which Cloud Run does not keep, and had no JSON format; a run started by the Drive trigger did not know which file started it, so the output could not be named after it; and fields such as the file's name, checksum and processing time could only come from the model, which invented them (a test run returned "UNKNOWN" and an all-zero SHA-256).
- **What:** File Write has a **Google Drive** destination (connection and folder picked in the panel, as on Download PDF; a file with the same name is updated in place) and a **JSON (.json)** format: the content must parse as JSON and is saved indented, otherwise the step fails without writing. The Drive File Trigger has an optional **File details Start input** (`fileInfoVariable`) that receives `{name, sha256, sizeBytes}`, the checksum computed from the bytes read. The Extract step has **Known values** (`knownValues`): result field paths mapped to values from the run, written over the model's answer before the schema check; one with nothing behind it fails the step, and a malformed path is a blocking save warning. Existing steps and triggers behave as before.
- **Security:** Download PDF's and File Write's Google Drive destinations now use a connection only when it belongs to the run's user; another user's connection is treated as missing, and a run with no user is refused. Before, `connectionId` was a plain id in owner-editable workflow JSON, so a workflow could upload into another user's Drive (Download PDF had this gap; the Drive poller already checked). Found in review.
- **Changed:** File Write accepts names such as `Q1..final` (names from Drive files); `.`, `..` and any `/` or `\` are still refused.
- **Docs:** the Designer guide and architecture now give the Drive poll interval as 15 minutes (it changed on 2026-10-17) and say that a Drive file is marked processed when its run starts, not when it succeeds.

### Added — Extract step for documents (2026-12-22, ADR-0046)

- **Why:** a designer could not build "pull structured data out of a document". The Extract step had no place for rules, rejected real-world JSON Schemas, and sent a long document to the model in one call.
- **What:** the Extract step takes instructions, optional example output and any standard JSON Schema (each can be loaded from a file). Long documents are read page by page and assembled into one result; results are checked against the schema and flagged (`valid: false`, `errors`) when they do not match, so an If / Else can route them. The run view shows live progress ("Reading pages 31-33 of 107", "Assembling"). Limits: `EXTRACT_MAX_PAGES` (500) and `EXTRACT_READ_CONCURRENCY` (4). Extract steps saved earlier keep their old behaviour until upgraded from the panel. New dependencies: `jsonschema` and `rfc3339-validator`.
- **Also:** save warnings now say whether they block running (`blocking` on each warning); an invalid Extract schema or example is `extract_config` and refuses run, publish, promote, invoke and resume with 422. An upgraded Extract step refuses an admin-disabled model before running. The AI Builder knows the document Extract step.

### Fixed — a question to the AI Builder redrew and re-saved the canvas (2026-12-23)

- Asking the builder a question ("what does this workflow do?") answered it but also reported "Added to canvas", re-laid out every step (discarding a hand-arranged layout), could start a repair round that edited the workflow, and saved the result. A turn whose tools change nothing now returns the workflow untouched and the route does not save it, so the answer cannot bump the workflow's timestamp or cause a "workflow changed" conflict for someone else. Turns that change the workflow behave as before.

### Fixed — a JSON schema without a top-level `title` failed every Claude call (2026-12-23)

- An Extract step's or Agent step's JSON schema without a top-level `title` failed before any request with `ValueError: Unsupported function … must have a top-level 'title' key`: LangChain names the structured-output function after the title. The model now gets a copy titled `structured_output` when the schema has none; the schema itself, and the check of results against it, are unchanged. Found by the post-deploy smoke test of the document Extract step, whose own schema placeholder has no title.

### Fixed — `structured_invoke` JSON mode returned reply blocks (2026-12-22)

- `structured_invoke`'s JSON mode returned Claude 5.x reply blocks instead of the parsed JSON. This also affects old Extract steps and Agent JSON output when Claude replies in content blocks: they now return the parsed JSON.

### Added — PDF page markers for document inputs and file triggers (2026-12-22, opt-in)

- **Why:** a PDF reached a workflow as one string. Page boundaries were gone, and on the Run-page upload blank pages were dropped too. A workflow that must say which page a fact came from (for example a course-list extractor that cites the page of every row) could not.
- **What:** with page markers on, every page of the PDF, blank or unreadable ones included, arrives under its own `=== PAGE n OF N ===` line. `n` is the page's position in the file and `N` the page count (`src/conversion/pdf_pages.py`). It is off by default, so existing workflows see no change. Where to switch it on:
  - a `document` Start input: "Keep PDF page markers" (`pageMarkers` on the input variable), which calls `POST /uploads/extract-text?page_markers=true`;
  - the `file-trigger` node: `pageMarkers`, read by the Google Drive poller;
  - `composer watch`: `--page-markers`.
  Other file types are unaffected. `docs/designer-guide.md` describes the format.
- **Tests:** a real three-page PDF with a blank middle page, used across the helper, the upload endpoint, the shared trigger extractor, the CLI watcher and the Drive poller. On the frontend: the upload client, the input schema, the document field and both panels.

### Fixed — AI Builder chat showed the raw reply blocks instead of the answer (2026-12-22)

- **Why:** since the builder's default model became `claude-sonnet-5-5`, the model answers with content blocks (a thinking block, then the text). `_extract_text` in `src/builder/builder_agent.py` passed any non-string content through `str()`, so the chat showed the Python repr of the blocks (signature included). The plan JSON was then not recognised either, so no plan card appeared.
- **What:** the builder now takes the text blocks only, through the Agent step's `unwrap_message_content`. The thinking blocks still go back to the model during tool use, as the API requires. Two tests in `tests/unit/builder/test_builder_agent.py` replay a thinking-then-text reply for a planning turn and a build turn.

### Removed — the unimplemented `IEP_JWKS_URL` setting (2026-12-18, architect decision Q13)

- **Why:** embedded mode accepted `IEP_JWKS_URL` as configuration, and the startup check even took it *instead of* `IEP_SHARED_SECRET`, but JWKS/RS256 verification was never built. A deployment configured that way started cleanly and then refused every embedded token. The setting advertised a capability that did not exist.
- **What:**
  - The field is gone from `Settings`, the configuration reference and the active docs. Embedded mode now requires `IEP_SHARED_SECRET`, its only verification method.
  - Because `Settings` silently ignores unknown variables, startup now **refuses** a non-blank `IEP_JWKS_URL` from the environment or `.env` (any letter case, either deployment mode) with a message saying it was removed (`RETIRED_SETTINGS` in `src/config.py`). A blank value is treated as unset.
  - `tests/unit/test_iep_jwks_removed.py` pins the behaviour.
  - JWKS support was not implemented speculatively; a future IEP integration that needs it is a new, reviewed feature.
- **Kept:** `IEP_SHARED_SECRET` and embedded mode. The mode is implemented and covered by unit and integration tests, but production runs `standalone` (`deploy/cloudrun/backend.toml`); the architect decides whether embedded mode stays (Q14).
- **Migration:** any environment that sets `IEP_JWKS_URL` must unset it before deploying this change, or the new revision will not start (Cloud Run keeps the previous one). The repository's deploy configuration does not set it.

### Security — PyJWT replaces python-jose; JWT_ALGORITHM limited to HS256/HS384/HS512; legacy Azure SSO removed (2026-12-18)

- **Why:** python-jose 3.5.0 has CVE-2026-85394 (PYSEC-2026-4298: HMAC verification accepts a DER-encoded public key as the secret, the algorithm-confusion shape) with no fixed release, and it pulls in `ecdsa` (CVE-2024-23342, no fix), `rsa` and `pyasn1`. Composer was not exploitable (every decode pins its algorithms and the HMAC keys are random secrets), but the two audit exceptions only deferred the problem.
- **What:** every JWT path now uses `PyJWT` 2.15 (plain, without the `crypto` extra, since nothing verifies an asymmetric JWT any more; see the Azure removal below). Composer's HMAC decodes (session, password-change and approval-email tokens, embedded IEP tokens, the embedded `/auth/me` claims echo) go through one helper, `decode_hmac_jwt` in `src/security/jwt.py`, which accepts only an HS256/HS384/HS512 allowlist, so a genuine RS256 token, or an HS256 token keyed with a public key, is refused on every path. `JWT_ALGORITHM` must be exactly `HS256`, `HS384` or `HS512`; any other value (`RS256`, `none`, lower case) fails settings validation and the backend refuses to start. `python-jose`, `ecdsa` and `rsa` left `uv.lock`, and their two audit-allowlist entries are gone; `pyasn1`/`pyasn1-modules` stay because `google-auth` needs them. New `tests/unit/security/test_jwt_hardening.py` covers algorithm confusion (PEM, DER and JWK as the HMAC key), `alg=none`, wrong or missing audience and issuer, expired, not-yet-valid, malformed, tampered and wrong-algorithm tokens on every path.
- **Behaviour kept on purpose:** Composer's HMAC decoders still refuse any `aud` claim (python-jose refused it; PyJWT alone accepts an empty one) and any `at_hash` claim (python-jose refused it because no access token is given to check it against). Failures map to the same exceptions (`TokenVerificationError`, `TokenExpiredError`, `AuthError`), the same 401 responses and the same message prefixes as before.
- **Behaviour that changed (stricter, intentional — architect Q10):** these are accepted security changes, not regressions, and `tests/unit/security/test_jwt_hardening.py` pins each one on the session, standalone and embedded/IEP paths (section "Intentional stricter-than-python-jose behaviour (architect Q10)") so a future dependency change cannot loosen them silently. Also refused: an empty or key-shaped HMAC secret (PEM, SSH public key, JWK JSON, DER bytes) and an RFC 7797 `b64: false` token. Review finding M-3: the public-key-as-HMAC-secret test now keys the session decoder with the public key itself, so it fails if the key-shape refusal goes away. Details: an `iat` in the future is refused; a token expires at `exp` rather than up to a second after it; non-numeric `exp`/`nbf`/`iat` are a 401 instead of a possible 500; a `crit` header naming an extension PyJWT does not support is refused (python-jose ignored `crit`). PyJWT warns (does not fail) when an HMAC secret is shorter than the hash: 32 bytes for HS256; production startup now refuses such a secret (next item).
- **JWT_SECRET strength at startup (architect Q9):** an empty or whitespace-only `JWT_SECRET` refuses to start in every environment. With `ENVIRONMENT=production` (which every Cloud Run revision must be) the secret must be at least 32 bytes for `HS256`, 48 for `HS384` and 64 for `HS512`, counted as UTF-8 bytes; a shorter one stops the lifespan before the database starts or the port is bound. The error names `JWT_SECRET`, the algorithm and the minimum, never the value or its length. Development and CI's unit job keep short throwaway secrets, so the length rule is production-only. **Before merge:** the operator must confirm the production secret's byte length through an approved local procedure (nobody prints or logs it); if it is short, rotating it needs a separately authorised session-invalidation plan.
- **Removed: legacy Azure AD SSO (architect decision; migration note).** Removed `POST /auth/sso-exchange` and its `SsoExchangeRequest` schema, `src/security/sso_azure.py` (Azure token verification and its 24-hour JWKS cache), the `SSO_ENABLED`, `SSO_AZURE_AD_TENANT_ID` and `SSO_AZURE_AD_EXPECTED_AUDIENCE` settings, the NextAuth Azure AD provider and its sign-in callback (`frontend/auth.ts`), the "Continue with Azure" button and `NEXT_PUBLIC_AZURE_SSO_ENABLED` (`/login`), `composerSsoExchange` (`frontend/lib/composer-api.ts`), the regenerated API types, the `AZURE_AD_*` and `SSO_*` example variables, `docs/operations/azure-sso.md` and its manifest entry, and the Azure-only tests. **Why:** the path was legacy and unused. No production configuration ever enabled it: `deploy/cloudrun/backend.toml` and `frontend.toml` (which every release applies whole, refusing a live service that carries settings they do not list) set no `SSO_*` or `AZURE_AD_*` variable and reference no Azure secret, and the Cloud Run frontend build never received `NEXT_PUBLIC_AZURE_SSO_ENABLED`, so the button could not appear. Keeping dormant verification code is attack surface (an unknown-`kid` JWKS refresh was about to be added to it), so the architect withdrew that work (Q11) and asked for removal instead. **Migration:** none for a deployment that never set `SSO_ENABLED=true`. A deployment that did: unset the `SSO_*` and `AZURE_AD_*` variables (they are now ignored); users the exchange provisioned have no password (`User.passwordHash` stays nullable and password login refuses them with the usual generic 401), so an admin gives each one a temporary password (Admin → Users → reset password) or they register again under another email. **Future Azure or other SSO integration must be designed and reviewed as a new feature**, not restored from history. `tests/unit/test_no_azure_sso.py` and `frontend/auth.test.ts` fail if a route, OpenAPI path or schema, setting, module, provider or sign-in button for it comes back. Standalone password sign-in, the embedded/IEP HMAC path, API keys and Google Drive are unchanged.

### Changed — architect-notes-only pull-request pushes skip the heavy CI jobs (2026-12-18)

- **Why:** each follow-up commit to a pull request that only updated a builder-architect note (`docs/architect/`) re-ran the whole CI (about 20 minutes of runners, mostly the backend suite) for text that ships nowhere.
- **What:**
  - **New first job, "Classify changes"** (`src/ci/changes.py`). It marks a run docs-only only for a `pull_request` *synchronize* whose newly pushed range (`before..after`, diffed with `--no-renames`) touches nothing but Markdown under `docs/architect/`.
  - **Everything else runs full CI:** pushes to `main` (what `deploy-gcp.yml` releases), opened and reopened pull requests, other actions, malformed or missing SHAs, an empty or unreadable diff, and any other path, including `.github/`, `docs/manifest.json` and the in-app documentation elsewhere in `docs/`.
  - **What a docs-only run skips:** backend tests, frontend, E2E, both dependency audits and the container scan.
  - **What still runs on every commit:** gitleaks, plus a new "Architect documents" check (`src/ci/architect_docs.py`: Markdown only, UTF-8, `# ` title, relative links resolve).
  - **A new always-running "CI required" job** judges every job's result. It fails if classification failed, if any job failed or was cancelled, or if a heavy job was skipped for a change that needed full CI. This makes it the one stable check for branch protection.
  - Superseded pull-request runs were already cancelled by the existing concurrency group; runs on `main` are never cancelled. There are no `docs/**` or `*.md` path filters.

### Security — patched frontend tooling, and CI now audits dev dependencies too (2026-12-18)

- **Why:** 9 of 11 open Dependabot alerts were in frontend build and test tooling: Vite (critical, dev-server remote code execution), cross-spawn (critical and two high, Windows command injection), brace-expansion, minimatch and postcss-selector-parser. CI never flagged them, because its npm audit runs with `--omit=dev`. None of them ships in the runtime image, and Vite never runs as a server here (only inside Vitest), but the tooling runs on developer machines and CI runners. Separately, the audit gate turned a report it could not read into a pass: an npm registry error (`{"error": ...}`) parsed as "no findings". Exception policy: "Dependency vulnerabilities and audit exceptions" in `docs/operations/threat-model.md`.
- **What:**
  - **Upgrades, all within the same major version:** Vite to 8.4.4, cross-spawn to 7.1.2, brace-expansion, minimatch and semver. An npm `overrides` entry lifts the copy of postcss-selector-parser that `@tailwindcss/typography` pins at 6.0.10 to the patched 6.x line; `npm audit fix` would have downgraded the plugin instead.
  - **New CI job "Tooling audit (npm full tree, incl. dev)":** it audits the whole npm tree through the same gate and allowlist, fails on critical and high, and uploads its report as the `tooling-audit-report` artifact. The production-only audit is unchanged.
  - **The gate fails closed:** an npm error object, an unknown report format, a summary that counts advisories the parser cannot find, or a pip-audit report with no dependencies now exits 2 instead of passing. Severities other than info, low and moderate gate, so an unrecognised one is not dropped.
  - **Every allowlist exception now needs a `compensating_control`.**
  - **Still open:** zod (high; the fix is zod 4, a separate change) and python-jose/ecdsa (no fixed release; replaced by PyJWT in a separate change).

### Fixed — releases deploy and verify the image's runtime digest; failed candidates lose their tag (2026-12-18)

- **Why:** the first keyless production release (run 50285930277) was refused by its own digest check and rolled back with no traffic moved. Buildx pushes an OCI image index (image plus SBOM/provenance attestations); Cloud Run ran the index's `linux/amd64` image and recorded that image's digest, which never equals the index digest the release deployed by. The rollback also left the candidate's `c-<sha12>` tag URL behind, because the candidate was registered for cleanup only after that check.
- **What:** the `build` job resolves each pushed index with `src/release/digest.py` (index bytes must hash to the built digest; exactly one `linux/amd64` image; attestations ignored; anything else fails closed), then scans, deploys and verifies that runtime digest by exact equality, and records the index digest beside it everywhere. The release registers the candidate tag before deploying, removes it from the live service on any failure, restores only services whose traffic moved and re-reads them, and reports `traffic_restored` and `cleanup_complete` separately (new outcomes `rolled_back_cleanup_incomplete`, `rollback_interrupted`, and `not_started` for a refusal before anything deployed). Cloud Run's `status.imageDigest` must be present and equal; cancel signals are ignored once a rollback starts.

### Security — keyless, approved, canary production releases (2026-12-17)

- **Why:** the deploy path held the same kind of risk as the stolen key. A long-lived JSON key (`GCP_SA_KEY`) with project-wide run and secret roles, both services running as the Editor-level default account, deploys racing CI on every push, a second image build, `latest` tags, an all-at-once traffic move, and no rollback if the smoke test failed. See ADR-0045.
- **What:** `deploy-gcp.yml` now runs after CI succeeds on `main` (or by dispatching a tested SHA): verify, build once and scan the digest, approve (protected `production` environment), migrate, release. Authentication is GitHub OIDC through Workload Identity Federation, one least-privilege identity per job. `deploy/cloudrun/*.toml` declare each revision with version-pinned secrets and dedicated runtime service accounts. `src/release/cloudrun.py` deploys a no-traffic candidate, smoke-tests it (including a login as a non-admin smoke account), shifts 5% to 25% to 100% while observing the public URL, restores both services on any failure, and writes `release-evidence.json`. Migrations hold an advisory lock with bounded waits, must be expand-only (`CONTRACT_STEP` marks the exceptions), and are never downgraded in production. A manual rollback onto a newer schema is refused before anything deploys if a revision between the target's head and the database declares `CONTRACT_STEP`, or if the revision history is not provably linear (`src/db/rollback_guard.py`, no override); `0006_drop_legacy_tables` now declares the marker. Every revision after `0008` must declare exactly one of `EXPAND_ONLY = True` or `CONTRACT_STEP` (CI fails otherwise), and a rollback across an unclassified revision is refused. The backend refuses to start on Cloud Run unless `ENVIRONMENT=production`. CI got per-job timeouts and permissions, a gitleaks self-test with synthetic secrets, and a check that no test secret reaches logs, artifacts or the client bundle; the live provider tests use the `live-providers` environment; `CODEOWNERS` added. Runbooks rewritten (`gcp-cloud-run-setup.md` keyless bootstrap, `production-deployment.md` deploy flow and rollback, `incident-response.md`, `secrets.md` inventory and rotation).
- **Before the next deploy:** an operator runs `scripts/gcp-keyless-bootstrap.sh` phases 1 to 4 and creates the smoke account. Phases 5 and 6 (delete the JSON key, strip the old roles) run only after one keyless release has succeeded.

### Fixed — pull-request CI no longer calls Anthropic, and the image scan picks up new Debian fixes (2026-12-11)

- **Why:** every CI run since 2026-12-09 failed. `tests/integration/test_guardrails.py` calls the real Anthropic API but was never marked `live`, so it ran on every pull request and failed once the CI key was rotated after the key theft. Separately, Trivy found fixed Debian packages (glibc CVE-2026-136270, OpenSSL CVE-2026-107494 and CVE-2026-124709) that the cached upgrade layer had not picked up.
- **What:** the guardrails test is now marked `live`, so it runs on the `live-provider-smoke.yml` schedule with the other provider tests. The Dockerfile's `SECURITY_REFRESH` is bumped to 2026-12-11 so the image build runs `apt-get upgrade` again. The PR job no longer receives any provider API key; only the weekly live smoke reads them, and the app itself takes keys from the admin UI. orjson 3.11.8 (three advisories, no fixed release yet) has a time-boxed allowlist exception expiring 2027-01-15: its `dumps()` overflow is reachable only through LangSmith tracing, which is off by default and must stay off while the exception stands.

### Security — safeguards after a stolen API key (2026-12-10)

- **Why:** a Gemini API key that had been in a developer's local `.env` was stolen and abused on 2026-12-09. It was never committed, baked into an image or shipped to the browser, so the path is unknown and every layer has to hold on its own. See ADR-0044.
- **What:** a gitleaks pre-commit hook (`.githooks/pre-commit`, same rules as CI; enable with `git config core.hooksPath .githooks`); `frontend/.dockerignore` now excludes every `.env*` file, since Next.js would bake one into public JavaScript; `tests/unit/test_secret_hygiene.py` pins the allowed `NEXT_PUBLIC_*` variables and the `.env` exclusions; GitHub secret scanning, push protection and Dependabot security updates are on; new runbook `docs/operations/secrets.md`. Cloud-side work (keyless Gemini, quotas, alerts, keyless CI) follows in later changes.
- **Billing hard cap:** `security/billing-cap/` is the Cloud Function behind the account's monthly budget; it detaches billing from every project when cost after credits reaches the budget, with `DRY_RUN` and `PROTECTED_PROJECTS` settings, and logs each decision's cost and budget at WARNING. `docs/operations/secrets.md` covers how it works and how to restore billing after it fires (discard the queued budget reports first, or re-linking is undone).

### Changed — assignees see "Open in Designer" on a workflow's Documents page (2026-12-03)

- **Why:** the button showed only to admins and the owner, but `PUT /workflows/{id}` also lets a user the workflow is assigned to edit it.
- **What:** `GET /documents/workflows/{id}` returns `canEdit`, computed by the new `can_edit_workflow` helper in `src/api/workflows.py`, the same rule `PUT` now calls (admin, owner, or assignee). The page uses `canEdit` instead of comparing the session id with `ownerId`. A viewer of a public workflow who cannot edit still gets `false`.

### Changed — task-named navigation, pinned shell and dark theme (2026-12-03)

- **Why:** the sidebar had grown role-named sections with duplicate Insights, three admin pages per job, account actions in the main list and a header that scrolled away; the app was light-only.
- **What:** one task-named sidebar (Workflows, Run, History, Insights, Documents, Admin) with remembered tuck-ins and an icon rail; a pinned sidebar and header; an account menu (API keys, Change password, theme, Sign out); merged admin pages `/admin/models` (Models, API keys) and `/admin/tools` (Built-in tools, MCP servers) with the old URLs redirecting, including the MCP OAuth return; Light / Dark / System theme per browser with WCAG AA palettes and a contrast test; print stays light. Visual review fixed the Agent node icon in dark, the React Flow attribution box, the stretched tab strip and the canvas height. No backend change. See ADR-0043. Printing from dark mode prints the light look (code and diagrams included).

### Fixed — the AI Builder's default model had been retired (2026-12-02)

- **Why:** Anthropic retired `claude-sonnet-4-5` on 2026-11-30, and it was the code default for "Build with AI" (`DEFAULT_BUILDER_MODEL`). Where no admin had chosen a builder model, every builder request failed with a 404 from Anthropic. The live provider smoke run after PR #70 found it.
- **What:** the default is now `anthropic/claude-sonnet-5-5`. An admin-chosen default (Admin → LLM models → "Build with AI" models) still takes precedence. The three new Decision live tests also wired their decision exits properly (one labelled edge per outcome); the API had refused the unlabelled edge with 422.

### Changed — Documents inline code and current test counts (2026-12-02)

- **Why:** inline code in Documents showed the typography plugin's literal backticks, and the README, `CLAUDE.md` and overview still quoted the 2026-11-28 test counts.
- **What:** inline code in Documents renders on a light grey background with no backticks; the test counts read 3,835 backend (2,794 unit, 1,041 integration-marked) and 503 frontend.

## Live in production — `main` at `d97e4a3` (deployed 2026-12-02)

Everything below this heading is running in production. Recent deploys:

| PR | Merge commit | Deployed | What it carried |
|---|---|---|---|
| #70 | `d97e4a3` | 2026-12-02 | Anthropic SDK 2.x (ADR-0042: no sampling parameters to Claude, native structured output on Claude 5.x, guardrails no-verdict fails the step), Node 24, Next.js 16 (`proxy.ts`), Tailwind 4, dark-mode and shadcn style fixes |
| #68 | `41a4d67` | 2026-12-02 | Every step reached by parallel paths waits for all of them (ADR-0040), in-app Documents (ADR-0041), OpenTelemetry export removed (ADR-0039), ESLint in CI, collapsible AI panel, revision `0008_drop_workflow_id_idx`, frontend OpenSSL 3.5.10 |
| #59 | `455b9d6` | 2026-11-30 | In-app Insights (revision `0007_llm_usage`, ADR-0038), documentation audit and configuration reference, AI Builder `transform` description fix, Composer logo |
| #58 | `882cdb1` | 2026-11-28 | SQLAlchemy phase 7 (revision `0006`), Dependabot catch-up, frontend on Node 22, `composer watch` back-off, test-isolation fixes |
| #57 | `6ce5495` | 2026-11-27 | Telemetry phase 5 (`execution_attempts`, revision `0005`), required-branch and Join validation, Join barrier, claim-lock fix, safe log fields, email From fallback |
| #56 | `98d0a1f` | 2026-11-27 | SQLAlchemy phase 6: Prisma, asyncpg and Node.js removed from the backend |
| #55 | `58d2829` | 2026-11-26 | Startup-hang fix |
| #54 | `9d49dab` | 2026-11-25 | SQLAlchemy phase 5: official LangGraph checkpointer (revision `0004`) |

Production database schema: Alembic head `0008_drop_workflow_id_idx`.

### Changed — Anthropic API 2026-10-21; Claude uses default sampling (2026-12-02)

- **Why:** `langchain-anthropic` was capped below 1.7 because SDK 2.x rejects `temperature`, `top_p` and `top_k`. The owner approved the upgrade.
- **What:** `langchain-anthropic` 1.6.1 to 1.7.13 and `anthropic` 0.125.0 to 2.16.0 (only these two changed in `uv.lock`). `build_chat_model` no longer sends sampling parameters to Anthropic models (debug log only); other providers keep `temperature`. Claude answers for Decision and Guardrails may now vary slightly between runs.
- **Structured output:** Claude models that reject forced `tool_choice` (Sonnet 5.5, Opus 5.5, Fable 5.x) now use Anthropic's native `json_schema` structured outputs, so Decision, Extract and Agent output schemas no longer depend on an unforced tool call; Claude 4.x and other providers are unchanged.
- **Fixed — Guardrails:** a check whose reply has no YES/NO verdict (empty, thinking blocks only, prose) used to count as a pass. It now fails the node with `Guardrail check returned no verdict` in both `warn` and `block` modes; text is read from content blocks (thinking ignored) and the token limit is 64.
- **Tests:** the no-sampling payload test covers every default model with and without the guardrails call shape; a test fails if any `src/` call passes `temperature`, `top_p` or `top_k` at call time; new `live` tests (`tests/integration/test_anthropic_live.py`) run Decision on Haiku 4.5 and Sonnet 5.5 and a guardrails PII check.
- **Docs:** ADR-0042, designer guide (guardrails).
### Changed — frontend on Node 24 LTS, Next.js 16 and Tailwind CSS 4 (2026-12-02)

- **Why:** Node 22 is leaving active LTS, and the PostCSS advisories in the audit allowlist could only be fixed by Next 16 (Next 15 bundles its own old PostCSS).
- **What:** the frontend image is `node:24-alpine` (re-pinned by digest, OpenSSL floor unchanged at 3.5.10-r0), CI uses Node 24, `@types/node` is `^24`, and Next.js is 16.4.6. `middleware.ts` is now `proxy.ts` (Next 16 renamed the convention); the NextAuth `auth()` wrapper and matcher are unchanged. `next build` now uses Turbopack and needed no config change. `tsconfig.json` got the two edits Next 16 makes itself (`jsx: react-jsx`, `.next/dev/types`).
- **Audit:** the two PostCSS allowlist entries (GHSA-6G55-P6WH-862Q, GHSA-R28C-9Q8G-F849) are removed; `npm audit --omit=dev` now reports only the zod advisory, which stays allowlisted.
- **Not changed:** ESLint stays on 9 (the plugins bundled with eslint-config-next 16.4.6 do not yet declare ESLint 10 support). Supersedes Dependabot PRs for Node 25 and `@types/node` 26.
- **Tailwind CSS 4:** `tailwind.config.ts` is gone; the theme is CSS-first in `app/globals.css` (`@import "tailwindcss"`, `@plugin "@tailwindcss/typography"`, `@import "tw-animate-css"`, an `@theme` block for the shadcn tokens and radii), and PostCSS uses `@tailwindcss/postcss`. A base-layer rule keeps the v3 default border colour (gray-200). The brand font variable is now `--font-jakarta` (inlined into `font-sans` with `@theme inline`; a self-referencing `--font-sans` would not resolve). The upgrade tool renamed utilities (`outline-none` to `outline-hidden`, `shadow-sm` to `shadow-xs`, `break-words` to `wrap-break-word`, `bg-gradient-*` to `bg-linear-*`, `[@media(pointer:coarse)]:` to `pointer-coarse:`, variant order); it also wrongly rewrote `variant="outline"` props and the `start-1` / `end-1` node ids, which were restored by hand. `prettier-plugin-tailwindcss` now reads `app/globals.css` (`tailwindStylesheet`), so class lists were re-sorted once. `components.json` no longer points at a Tailwind config. `tw-animate-css` was installed but never imported; it is now, so the shadcn open/close animations actually run. Dark mode: see the decision below.
- **Now active because v4 reads the shadcn classes the v3 build ignored:** opacity colours on CSS variables (`bg-primary/90` and other button hover states, `bg-muted/NN`), card ring borders, `focus-visible` and `aria-invalid` rings, `data-*` state styling on tabs, separators and menu items, the dialog backdrop blur, and the open/close animations. Menu and select popups are now as wide as their trigger with a minimum width (`w-(--anchor-width)`), so the workflow card menu got an explicit `w-auto min-w-40`.
- **Restored after review:** the pointer cursor on enabled buttons and the muted placeholder colour (both v3 defaults that v4 preflight dropped), and the upstream variant order in `components/ui` (the upgrade tool had reversed several stacks, which changed which elements they style). A test (`lib/globals-css.test.ts`) guards the `globals.css` rules.
- **Dark mode decision:** the app has no `ThemeProvider`, so it is light-only. `dark:` is now bound to a `.dark` class that is never set (`@custom-variant dark` in `globals.css`); before, `dark:` followed the OS setting and OS-dark users saw light text on a light page in Documents and the AI panel. The sonner toaster defaults to light. A real dark theme is in the deferred backlog.
- **Also:** minor and patch updates (lucide-react 1.86, @axe-core/playwright 4.14.1, postcss 8.5.34, shadcn 4.23.1).
- **Docs:** Next.js 16, Node 24 and Tailwind 4 in the READMEs, getting-started, architecture, operations and Vercel setup pages.

### Added — in-app Documents (2026-12-02)

- **Why:** the guides, runbooks and API reference were only readable in the repository, and nothing in the app explained what a step does or what a workflow is made of.
- **What:** a **Documents** section (`/docs`) for every signed-in user. It shows every page listed in `docs/manifest.json` with Markdown rendering, a table of contents, highlighted code, Mermaid diagrams, prev/next links and last-updated dates; **Ctrl+K** search across every page and step; a generated **Flow definitions** step reference (one page per node type, built from the AI Builder catalog and node models); and a generated page per workflow (steps in order, inputs, warnings and a read-only diagram, with secrets masked). The list shows a user's own and assigned workflows (all of them for admins); a page by id follows `GET /workflows/{id}`.
- **How:** new `src/documents/` package and `GET /documents/*` routes (sign-in, 120 / min per user, ETag and 304 on the search index, `nosniff` and a sandbox CSP on SVG assets). The workflow visibility rule is now shared by `/workflows` and the docs pages. The frontend does not bundle the content; the code highlighter uses Shiki's JavaScript regex engine so it works without `'unsafe-eval'`. The backend image ships only the manifest's files (`.dockerignore` allow-list, guarded by `tests/unit/documents/test_dockerignore.py`), and `scripts/record_doc_dates.py` records page dates at build (CI and deploy). A Playwright spec (`frontend/e2e/docs.spec.ts`) is in the CI smoke set. No schema change.
- **Adding a page** takes a manifest entry and a `.dockerignore` re-include; the tests fail if either is missing.
- **Docs:** ADR-0041; `docs/README.md` (manifest format and how to add a page), a Documents section in the getting-started, Designer and admin guides, the `/documents` routes in `docs/api-reference.md`, `docs/architecture.md`.

### Changed — ESLint runs in CI; React Compiler lint rules re-enabled (2026-12-01)

- **Why:** the lint gate was local only, and three React Compiler rules (`react-hooks/set-state-in-effect`, `refs`, `incompatible-library`) had been switched off to land the eslint-config-next 16 upgrade.
- **What:** the rules are back on and the 23 flagged spots are fixed without `eslint-disable`: state that mirrors props or query data is synced during render, ref writes in `useAutosave` moved into an effect, and react-hook-form `watch()` replaced by `useWatch`. `run-draft-dialog` lost a `useMemo` that was recomputed every render anyway. The frontend CI job gained a `Lint (ESLint)` step after the format check (job name unchanged).
- **Also fixed:** `frontend/e2e/admin.spec.ts` waited for `/runs` after sign-in but admins land on `/admin`; the shared `loginAs` helper is now `frontend/e2e/fixtures/login.ts`, used by the admin and insights specs (not run in CI; they need seeded data).
- **Docs:** `docs/deferred-backlog.md` (two entries resolved), README, `docs/getting-started.md` and `frontend/README.md` list the new CI step.

### Changed — Build with AI panel is collapsible and has its own look

- **Why:** the assistant was a permanent 24 rem column that crowded the canvas and looked like every other panel.
- **What:** the panel collapses to a slim violet rail on the right edge and expands again with one click. The choice is remembered per browser (`composer.builder.collapsed`) and defaults to expanded. Collapsing keeps the conversation, your unsent draft and any request in flight, and the rail shows a dot when a run has failed. The panel also gets a violet-to-fuchsia colour scheme (header, message bubbles, suggestion chips, send button) with dark-mode variants, and the width animation respects reduced-motion settings. Frontend only; no API or schema change.

### Removed — the OpenTelemetry export (2026-11-30)

- **Why:** the export was switched off in production, emitted only six metrics and one span, and in-app Insights (ADR-0038) now covers the product need from Postgres. Removing it means fewer dependencies, less attack surface and no collector cost. Decision and consequences: ADR-0039.
- **Removed:** `src/telemetry/runtime.py`, `providers.py`, `attributes.py` and `propagation.py`; the HTTP server span; the provider-call wrappers in the agent executor and MCP client; the WebSocket counters; `traceparent` propagation through Cloud Tasks; the `telemetry` field of `GET /ready`; the `TELEMETRY_ENABLED`, `OTEL_*`, `TELEMETRY_EXPORT_TIMEOUT_SECONDS`, `TELEMETRY_MAX_ATTRIBUTE_BYTES` and `TELEMETRY_SERVICE_NAMESPACE` settings; the six `opentelemetry-*` dependencies; `deploy/otel-collector/`; the telemetry staging workflow; the collector sidecar, image build and Telemetry API grants in `scripts/gcp-bootstrap.ps1`; and `deploy/monitoring/` (the dashboard and both alert policies read only OTel custom metrics).
- **Kept:** JSON logs with redaction and safe exception fields, request correlation IDs (now without `trace_id` and `span_id`), Insights, execution observability and failure codes.
- **No behaviour change** at the instrumented call sites beyond telemetry; `GET /ready` simply has three components instead of four.
- **No distributed traces any more.** To bring them back, restore from git history at the commit before this change.
- **Docs:** the telemetry, monitoring, SLO, incident-response and deployment docs were rewritten for what remains; the telemetry staging runbook was deleted; the 2026-11-20 telemetry roadmap is marked superseded.

### Changed — database hygiene and test hardening (2026-12-01)

- **Redundant index dropped (revision `0008_drop_workflow_id_idx`).** `workflow_executions_workflow_id_idx` is gone: 0007's `(workflow_id, started_at)` index leads with `workflow_id` and serves every workflow-scoped lookup, so the old one only added write amplification on a hot table. EXPLAIN on a seeded 50,000-row table with the old index dropped used the composite index (run list) or the idempotency unique index (counts, deletes). Production stays at 0007 until this deploys; the downgrade recreates the index.
- **`test_legacy_tables_gone` allow-list is per line.** It used to exempt whole files; each allowed line is now listed with a count, so a new mention of a dropped table or the old saver in an allowed file fails.
- **Two flaky integration tests investigated, not fixed.** Neither reproduced in isolation; the findings are in `docs/deferred-backlog.md` (entry stays open).

### Changed — every step reached by parallel paths waits for all of them (2026-12-01)

- **Why:** only a Join waited for parallel paths. Any other step that two parallel paths both reached ran once per arrival, and so did everything after it; the stopgap was a set of refusals (`join_collision`, and an End reachable by parallel paths).
- **Rule (ADR-0040):** when two or more paths lead into the same step, that step waits until it has received an input from every path that runs in parallel, then runs exactly once. This applies to every executable step, End steps included. Inputs that are alternatives (if/else branches meeting, approval outcomes, a loop re-entering) still do not wait. A Join is now an optional, visible merge point.
- **How:** `analyze_barriers` / `plan_step` in `src/engine/graph_builder.py` replace the Join-only `analyze_joins` / `plan_join`. Steps are planned in topological order (loop re-entry edges removed), the inputs are nested into a tree of any-of and all-of groups (the cotree of the co-fire graph), and each all-of becomes one LangGraph barrier. Mixed inputs get an internal hidden wait node (`__join_lane__<step>__all<hash>`), which, like lane relays, never appears in run history, events or node results. This also fixes a Join placed after an inner Join plus further steps, which was planned as a merge and ran twice.
- **Problem codes:** `join_collision` is removed. `join_lane_escapes` is now a save-time warning only, for any waiting step, and no longer refuses run, publish, promote, invoke or resume (a run whose waiting step is never reached completes with the output of the End that did run). `join_mixed_inputs` still refuses, but only for shapes that cannot be nested. The End refusal for parallel paths is gone; an End with no incoming edge, or with two inputs that are neither parallel nor alternatives, is still refused. The frontend treats `missing_branch` and `join_mixed_inputs` as blocking; the file-trigger poller skips only canvases with blocking warnings.
- **Paused runs:** `LangGraphExecutor._assert_barriers_carry_over` checks a run paused before this change on resume. If a step that now waits for all of its paths was mid-wait (some of its paths had reached it and others had not, or all had but it was still about to run again), the resume fails before anything runs with `checkpoint_incompatible` and asks for a new run; otherwise it resumes (a step no path had reached waits and runs once; a step that already ran is done).
- **Loops:** going round a loop is not a parallel path, so it is never waited for. A step fed from a path a loop sends out on every iteration and from another input (such as the loop's exit) runs once per iteration plus once after the loop, and a single-input End reached that way finishes once per iteration (as before ADR-0040); both save with the advisory warning `loop_repeats`, which also reaches the AI Builder as advice and is listed in the pre-deploy report. An End with several inputs reached once per loop iteration is refused, as before ADR-0040.
- **No End finished:** if a lane escapes to a step that is not an End, the run completes with the last step's result as its output, and the warning says so.
- **Pre-deploy report:** `python -m scripts.report_step_barriers` (read-only, needs `DATABASE_URL`) lists per workflow which steps now wait, lane-escape warnings, steps still refused, and "RUNNABLE BEFORE, REFUSED NOW" cases, against a frozen copy of the earlier rules (`scripts/_pre_adr0040_rules.py`). Run it against production before deploying.
- **AI Builder:** the `join` catalog purpose now says a Join is an explicit merge point and that any step reached by parallel paths also waits; the orchestration prompt no longer requires one incoming edge on an End or a Join before it.
- **Docs:** ADR-0040, designer guide, architecture, API reference, product capabilities, overview, incident response and production deployment runbooks; the backlog item "Non-Join steps reached by two parallel paths still run twice" is resolved.

### Added — in-app Insights (2026-11-29)

- **Why:** the only way to see workflow health was OpenTelemetry export, which needs a collector, samples traces, is off in production and carries no run outcomes or token counts. Run status, failures, timings and approvals were already in Postgres, and LLM token counts were stored nowhere.
- **What:** an Insights page for admins (`/admin/insights`, with an "Only my workflows" switch) and designers (`/designer/insights`), backed by `GET /insights?range=24h|7d|30d|90d&mine=` (ADR-0038). It shows runs, success rate (completed / (completed + failed); canceled runs are excluded and shown as their own daily bucket), median run time, daily volume, failures by code with guidance, the slowest workflows and steps, approval wait (from `execution_attempts`, which records from 2026-11-27) and LLM tokens by day and workflow. Charts are plain accessible SVG; no new dependency.
- **Scope and privacy:** scope is decided on the server. Admins see every workflow, or their own with `mine=true`; everyone else sees workflows they own and `mine` is ignored. A run another user made on your workflow is counted but carries no execution id, link or error text. JWT only: `ck_` API keys are rejected. Rate-limited to 30 per minute per user (`rate_limit_insights_per_minute`).
- **New table and revision:** `0007_llm_usage` adds `llm_usage` (execution, workflow and node ids, provider, model, input and output token counts; never prompt or response text) and indexes on `workflow_executions(started_at)` and `(workflow_id, started_at)`. A callback attached in `build_chat_model` writes one row per model response inside a workflow run; AI Builder chats are not counted. The callback never fails a run and adds at most 2 s to a model call when the database is slow; under heavy load some usage rows may be dropped (logged), so token counts can undercount. The downgrade refuses while `llm_usage` has rows (export, `TRUNCATE llm_usage`, then downgrade). Token counts start when this ships.
- **Performance bounds:** each request runs under a 10 second statement timeout (a database error returns 500); slowest steps are sampled over the 2,000 most recent runs in range; speed tables and failure lists are capped (20 workflows, 10 steps, 10 recent failures).
- **Also fixed:** the role navigation no longer highlights an item when a more specific sibling matches (Insights under Designer and Admin).
- **Load guards:** the route has a 15 second request deadline and allows two concurrent requests per process; past either it answers 503 (with `Retry-After: 5` when busy) instead of holding pooled connections that live runs need. The page caches results for 60 seconds and does not refetch on window focus.
- **Tests:** unit and integration tests for scope, queries (including another owner's runs staying hidden from the admin "only mine" view), the route (auth, ranges, 422, rate limit), the usage callback (timeout and failure paths) and the migration (including the downgrade guard); frontend tests for the Insights rules, chart and nav highlighting.
- **Docs:** ADR-0038, the API reference, admin and designer guides, architecture, privacy and the runbooks (head is now `0007_llm_usage`).

### Fixed — the AI Builder was told `transform` runs Python (2026-11-28)

- **What happened:** the node catalog in the Builder's system prompt (`src/builder/node_catalog.py`) described `transform` as "run sandboxed Python (E2B) to transform state". The node actually evaluates one `simpleeval` expression over `variables` / `lastOutput` / `node_results`; no node calls E2B. A model that believed the catalog could write Python statements into `transformScript`, producing a flow that fails at run time. Found by the documentation audit.
- **Fix:** `transform` is now described as one safe expression (no statements, imports or loops), with where its result goes. `join` now says it waits for every parallel path and runs once, and passes alternative branches straight through, instead of just "converge multiple branches". The stale "E2B Python SDK" section comment in `src/engine/workflow.py` was corrected.
- **Tests:** `tests/unit/builder/test_node_catalog.py` asserts the `transform` purpose names an expression and never Python, E2B or a sandbox, and that the `join` purpose says it waits for parallel paths and runs once. Both failed before the fix.

### Changed — documentation audit against the live system (2026-11-28)

- Every current-state document was re-checked against the code at `882cdb1`: the guides, operations runbooks, API reference, SaaS and telemetry docs, and the docs index. Remaining Prisma-era instructions were replaced with their Alembic and SQLAlchemy equivalents, along with descriptions of the old checkpoint tables and old version numbers. Behaviour shipped since the previous audit (the Join barrier, warn-on-save and block-on-run validation, failure codes, the email From fallback, the `composer watch` back-off) is now documented where users and operators look for it.
- **Corrected claims that were wrong, not just out of date:**
  - the README and overview advertised "E2B sandboxed code execution", but no node calls E2B;
  - rate limiting was described as in memory, but it has been in Postgres since ADR-0033, and the API reference listed only 10 of the 15 limits;
  - the backend SSO variables were given as `AUTH_AZURE_AD_*`, but the code reads `SSO_*`;
  - the access-token TTL was given as 1 h, but it is 8 h;
  - the `telemetry-slos.md` alert import command could not work;
  - observability docs said no JSON log formatter or OpenTelemetry exists;
  - LLM-key docs listed 11 providers, but there are 14;
  - the Arcade key was said to be set in the admin UI, but it is the `ARCADE_API_KEY` env var;
  - the designer guide had no `join` entry.
- **New [docs/operations/configuration-reference.md](docs/operations/configuration-reference.md):** all 110 backend settings, generated from `src/config.py` with defaults and purpose, plus the variables read outside `Settings` and the frontend's. 52 settings were documented nowhere before. `tests/unit/test_configuration_reference.py` fails when a setting is added or removed without updating the page.
- Decision records, backlogs, and dated specs and plans keep their original text. Each gained a dated status line, and ADR-0031 (stay on Prisma) is marked superseded by ADR-0035.
- **Code and configuration issues found** (recorded in the audit report): Azure SSO cannot be enabled on a Cloud Run frontend build (accepted; SSO is not used); re-running `gcp-bootstrap.ps1` against the live service would replace its environment (kept as the from-zero rebuild record, never run against live); the AI Builder described `transform` as Python (fixed, see above); CI does not run ESLint; `deploy-gcp.yml` never updates the collector sidecar.
- The full per-document checklist is in [docs/archive/audit-history/documentation-audit-2026-11-28.md](docs/archive/audit-history/documentation-audit-2026-11-28.md).
- This CHANGELOG now separates unreleased work from what is live, fills in two `2026-11-xx` dates, and records the frontend image's move to Node 22, which shipped in PR #58 without an entry.

### Changed — the frontend image runs on Node 22 (2026-11-28)

- `frontend/Dockerfile` moved all three stages from `node:20-alpine` to `node:22-alpine`, pinned by digest (`sha256:1314fb30…`), in commit `63113d5` (PR #58). Node 20 is past upstream end of life. CI and local development already used Node 22, and jest-dom 8 and Vitest 5 declare Node 22 or later. This resolves the Node 20 notes in the Dependabot entry below and in the 2026-11-02 security entry.

### Removed — SQLAlchemy migration phase 7: old checkpoint tables, `_prisma_migrations` and the checkpoint bridge (2026-11-28)

- **Revision `0006_drop_legacy_tables`** drops `langgraph_checkpoints`, `langgraph_checkpoint_writes` and `_prisma_migrations` (the last with `IF EXISTS`: databases built by Alembic alone never had it). It runs in the migration's single transaction with `lock_timeout` 5 s and `statement_timeout` 60 s, locks the two old tables, and refuses (nothing is dropped, the deploy stops before `gcloud run deploy`) while a `queued`, `running` or `waiting_approval` execution has a newest old-table checkpoint that is missing from, or newer than, the official saver's. The message names up to 20 execution ids with their statuses (never thread ids or contents) and the copy command at commit `6ce5495`. It prints `0006: active runs queued=<n> running=<n> waiting_approval=<n>` first, replacing the deploy guard's log line.
- **Downgrade** recreates the two checkpoint tables empty with 0001's exact DDL (a unit test checks the copy is verbatim) so an older image keeps working; their rows are not restored. It does not recreate `_prisma_migrations`: only 0001 reads it, on a database without `alembic_version`; an empty ledger would make a pre-phase-6 `prisma migrate deploy` re-apply its migrations, and invented rows would be fabricated history.
- **Code removed:** `src/checkpoints/{legacy,copy,versions,sync}.py` (`LegacyCheckpointSaver`, the copy tool, version conversion, the deploy guard and copy-on-resume `bring_forward`), the `composer checkpoints` CLI, the `LangGraphCheckpoint` / `LangGraphCheckpointWrite` models and their repo SQL, and the guard step in `deploy-gcp.yml`. `delete_threads` now clears only the three saver tables, still in the caller's transaction. `_prisma_migrations` is no longer ignored by the schema filter.
- **`checkpoint_sync_failed` re-scoped:** the wire value (and its telemetry vocabulary and catalog entries) is kept, but it now means reading the run's saved state failed at the start of a resume; the graph did not run and the state is intact. The exception is renamed `CheckpointSyncFailed` to `CheckpointReadFailed`; the guidance reads "Execution state could not be read. Contact an administrator."
- **Tests:** the bridge tests were deleted (`tests/integration/db/checkpoints/`, the sync-failure and versions tests, the checkpoints CLI test); tests that seeded the old tables now seed the saver tables. New: 0006 round trip, refusal matrix, lock-timeout and orphan tests, head/adoption/downgrade-parity schema tests, a guard that no reference to the dropped tables remains outside the frozen revisions, and a test that `composer checkpoints` no longer exists.
- **Rollback:** downgrade first (`uv run alembic downgrade 0005_execution_attempts`, direct `DATABASE_URL`), then swap the image; see "Rolling back across the phase 7 cleanup" in `docs/operations/production-deployment.md`. A pre-phase-6 deploy workflow can no longer be re-run (it already could not since 0005).

### Changed — Dependabot backlog caught up in one pass (2026-11-28)

- **Why:** twelve Dependabot PRs were closed unmerged (#40-#44, #46-#52). Rather than rebase each, the lot was applied together, each package taken to the latest compatible release (not the version the PR named), one commit per group, with every check run after each.
- **Python (#52 supersedes #43, #44):** fastapi 0.163.1 -> 0.165.0, pydantic 2.14.3 -> 2.14.4, langgraph 1.2.22 -> 1.2.24, langchain 1.5.0 -> 1.5.2, langchain-core 1.8.3 -> 1.8.5, langchain-openai 1.8.0 -> 1.8.5, langchain-google-genai 4.5.0 -> 4.5.3, langchain-groq 1.2.0 -> 1.2.1, langsmith 0.15.0 -> 0.16.2, ruff 0.17.5 -> 0.17.6, pypdf 6.21.4 -> 7.2.0. Pulled along: starlette 1.3.1 -> 1.10.0, pydantic-core 2.50.5, langgraph-prebuilt 1.1.3, langchain-protocol 0.0.22. `pyproject.toml` floors raised to match.
- **GitHub Actions (#46):** checkout v4 -> v7.0.1, setup-python v5 -> v7.1.0, setup-uv v4 -> v10.4.0, setup-node v4 -> v7.1.0, docker/setup-buildx-action v3 -> v4.4.1, docker/build-push-action v6 -> v7.4.0, google-github-actions/auth v2 -> v3.0.0, setup-gcloud v2 -> v3.0.1. Still SHA-pinned. actionlint clean apart from the existing SC2086 notes.
- **Frontend minor/patch (#47 supersedes #40):** @tanstack/react-query 5.107.1 -> 5.108.4, lucide-react 1.73.0 -> 1.83.0, tailwind-merge 3.7.0 -> 3.7.1.
- **Frontend majors applied:** @hookform/resolvers 3.10.0 -> 7.0.9 (#41); @testing-library/jest-dom 6.9.1 -> 8.0.0 (#48) with vitest 4.1.5 -> 5.1.2 and @types/node ^20 -> ^22 (jest-dom 8 peers vitest 5, vitest 5 peers @types/node 22+); react and react-dom 18 -> 19.3.1 with @types/react 19.3.x and @types/react-dom 19.3.x (#50; the PR alone could not resolve against react 18), the only code change being `useRef<T | undefined>(undefined)` for two refs in the execution page; eslint 8.57.1 -> 9.39.5 and eslint-config-next 15.5.28 -> 16.4.6 (#49), which moves `.eslintrc.json` to a flat `eslint.config.mjs` and the `lint` script from `next lint` to `eslint .`. eslint-plugin-react-hooks 7's new React Compiler rules (`set-state-in-effect`, `refs`, `incompatible-library`) are switched off to keep the lint gate where it was.
- **Held back:**
  - **typescript 7.0.2 (#51):** stays on 5.9.3 (latest 5.x). TS 7 is the native compiler with no JS API: Next.js 15.5 `next build` stops resolving the `@/*` path alias ("Can't resolve '@/components/ui/card'"), `tsc` rejects the CSS side-effect imports, and openapi-typescript (`^5.x`) and typescript-eslint (`<6.1`) peer-conflict. Revisit with a Next.js major that supports it.
  - **eslint 10.15.0 (#42):** stays on 9.39.5. eslint-plugin-react, eslint-plugin-jsx-a11y and eslint-plugin-import, all dependencies of eslint-config-next 16, peer `eslint <=9`.
  - **langchain-anthropic 1.7.12 (in #52):** stays 1.6.1 (cap `<1.7`): 1.7+ pulls the anthropic SDK 2.x and API version 2026-10-21, which rejects temperature/top_p/top_k. The Anthropic API stays on 2023-06-01 until the deliberate migration.
  - **python 3.15-slim (#15):** Python stays 3.12.
- **Dockerfile:** `SECURITY_REFRESH` bumped to 2026-11-28 to refresh the apt layer; mechanics unchanged.
- **Note:** at the time of this entry the frontend Dockerfile still built on node:20. jest-dom 8 and vitest 5 declare Node >=22; they are dev/test-only and not run in that image (CI and local use Node 22), so the image was moved to Node 22 in the same PR (see "the frontend image runs on Node 22" above).

### Changed — `composer watch` backs off per workflow after a 422 (2026-11-28)

- **Why:** since the 422 fix the watcher leaves a file in place when its workflow cannot run, but it still re-read, re-extracted (big PDFs) and re-POSTed every pending file on every poll, burning bandwidth, CPU and the API rate limit until the workflow was fixed.
- **Back-off:** after a 422 the slug's files are skipped (not read, extracted or POSTed) until a window expires. The window starts at the poll interval, doubles on each consecutive 422 and is capped at 900 s (`BACKOFF_MAX_SECONDS`), so a workflow fixed in the Designer is picked up within 15 minutes (or one poll interval, if that is longer). The first poll after the window retries. Files stay in place; the listing still runs so the stability check stays current. It is per slug, so other workflows are unaffected.
- **Resets:** any answer from the server other than 422 (success, other 4xx, 5xx) clears the back-off; an extraction failure or an unreachable server (no answer) leaves it unchanged. One info line is logged when a slug enters back-off and one when it recovers; neither contains file contents, and the existing throttled warning is unchanged.
- **Server-side poller needs no change:** `poll_file_triggers` checks `runnable_warnings` before any Drive call, so an unrunnable workflow costs no listing or download per poll (and it logs once per 15 min).
- **Tests:** `tests/unit/cli/test_watch.py` with an injected clock: no read or POST inside the window, retry after it, doubling to the cap, reset on success and on a 5xx, per-slug isolation, entering/recovered logs.

### Fixed — an approved resume could be stranded by a losing concurrent resume (2026-11-27)

- **What happened:** when several resumes of one paused run raced (a double-click, two reviewers, API plus email link), each loser inserted its `approvals` row before its guarded `UPDATE` lost, and held that transaction open until it rolled back. The insert's foreign-key check takes `FOR KEY SHARE` on the `workflow_executions` row. The winner's claim (`executions_repo.claim`) locked the row with `FOR UPDATE SKIP LOCKED`, which conflicts with `KEY SHARE`, so if it ran inside that window it skipped the row and answered `already_claimed`. The row stayed `running` with no lease and no resume attempt, the graph never resumed, and the orphan sweeper later failed the approved run. Seen as the flaky `test_six_concurrent_resume_requests_after_restart_run_the_graph_once` (row `running` after the 200); a lock snapshot taken at the failing claim showed two `Key Share` lockers on the row and the losers' transactions still open.
- **Fix:** the claim locks with `FOR NO KEY UPDATE SKIP LOCKED`. It changes no key column, `KEY SHARE` does not block it, and it still conflicts with every row write, so concurrent claims, cancels and sweeps keep excluding each other. Regression tests in `tests/integration/sqla_phase4a/test_claim.py`: a claim with an open, uncommitted approval insert on the row now claims it (it answered `already_claimed` before the fix), and an uncommitted `UPDATE` of the row still makes the claim skip it.

### Fixed — review-gate findings on the Join barrier (2026-11-27)

- **Editing a paused workflow no longer loses the Join's progress.** The barrier channel was named after the incoming edges in list order and relay ids after a lane index, so reordering edges of a paused workflow (reconnecting a React Flow handle, a Builder rewrite) renamed the channel; the resumed run then never ran the Join or End yet was recorded as completed. Lanes, edges and members are now sorted and a relay id is `__join_lane__<join>__<8-hex hash of the lane's edges>`, so the same canvas in any edge order has identical channel and node names.
- **A resume whose saved Join progress cannot carry over now fails closed.** If an edit changed which paths feed a Join while the run was paused (a path added or removed), the resume fails with the new `failure_code` `checkpoint_incompatible` (no schema change; fenced by the attempt id like `checkpoint_missing`) and tells the user to start a new run, instead of completing without running the Join. Guidance for the code is in `src/api/execution_observability.py`; it is in the telemetry allow-list, `docs/api-reference.md` and the signal catalog.
- **Compatibility:** relay ids change from `__join_lane__<join>__<index>` to the hashed form. A run paused with a relay lane on the previous build of this branch (never released) resumes with `checkpoint_incompatible`.
- **Join analysis is fast enough for autosave.** A save analysed the Joins twice and `build_graph` three times, and the pairwise co-fire loop recomputed lane sets each time: about 1.1 s of blocked event loop for 96 parallel lanes at the 100-node / 200-edge cap. Lane sets are memoised and one analysis is shared per canvas through a small LRU (32 entries, keyed by node ids/types/labels and the de-duplicated edges). Worst case is now about 25 ms for the shape checks and 220-370 ms for `build_graph`.
- **A refused End now names the Join that causes it.** A Join with a problem clears nothing, so Join, If / Else, both exits into one End was refused with only the End message; it now appends the Join's message (the End-rule prefix is unchanged).
- **Tests:** canonical names across edge permutations for every accepted topology; the reviewer's reorder scenario on `MemorySaver`; lane add/remove while paused on `MemorySaver` and on the real Postgres saver (`tests/integration/sqla_phase5/test_barrier_edit_while_paused.py`); a decision node as a relayed lane source with each option; save warnings equal run-gate refusals for every shape in the Join and End tables; coarse performance guard.

### Fixed — a Join waits for every parallel path, once (2026-11-27)

- **What happened:** a Join fed by parallel paths of different lengths (`p -> a -> a2 -> j` and `p -> b -> j`) ran twice, and so did everything after it, including the End. `src/executors/join.py` assumed branches "arrive in the same superstep"; they do not. In LangGraph 1.2.22 every plain `add_edge(src, join)` writes the Join's trigger channel, so the Join fires in every superstep in which any predecessor finishes. A balanced fan-out hid the bug.
- **Fix: `plan_join` in `src/engine/graph_builder.py`, shared by validation and `build_graph`.** Per Join it works out which incoming edges can both carry a token in one run (a fan-out sends tokens down several successors; edges leaving different branches of one conditional never co-fire). If none co-fire, the Join is a **merge** (if/else branches meeting, a loop re-entering): plain edges, exactly as before. Otherwise it is a **barrier**: the incoming edges are grouped into lanes (edges that never both fire share a lane) and wired as one `add_edge([lanes...], join)` with no plain edge into the Join, so it fires once, when every lane has arrived. A lane that is a single plain edge uses its source step; any other lane (several exclusive edges, or one conditional branch) gets a no-op relay step `__join_lane__<join>__<n>`. `add_node(defer=True)` was rejected: it breaks nested Joins and waits for unrelated lanes. `JoinExecutor` is unchanged (docstring corrected).
- **Three Join shapes that cannot wait correctly are now warnings on save and refusals at run** (the same rule as a missing branch: `WorkflowRead.warnings`, with node badges and the "can't run yet" summary in the Designer; refused by run, publish, admin promote, external invoke, API resume and email resume through `validate_workflow_runnable`; `build_graph` also refuses them rather than deadlock; the AI Builder treats them as issues to repair): `join_mixed_inputs` (parallel paths and an alternative path into one Join, so wait-for-all is ambiguous; merge the parallel paths with their own Join first), `join_lane_escapes` (a parallel path can finish at an End without reaching the Join, so it would wait forever; the usual case is an approval whose `rejected` exit goes to its own End) and `join_collision` (two parallel paths meet at a plain step before the Join, so it would run twice). A separate parallel path that never reaches the Join is fine.
- **End rule:** a fan-out whose every path is merged by a valid barrier Join no longer makes a later End "reachable by parallel paths". Fan-out, Join, If / Else, both exits into one End is now accepted, and the End runs once. Fan-out, Join, fan-out again into one End, and the Join-bypass shape, are still refused. The refusal now ends "Give each parallel path its own End step, or merge them with a Join first." (this reverses the earlier wording that withheld a Join as the fix, which was true only while a Join was not a barrier).
- **Compatibility:**
  - A Join with unbalanced parallel paths now runs once instead of once per arrival, and so do all steps after it. Workflows that relied on the repeated runs change.
  - A saved canvas with a J1/J2/J3 Join (shapes the old wiring happened to run) still saves, with a warning, and is refused at run, publish and resume until fixed.
  - Relay steps `__join_lane__*` appear in `astream` and `snapshot.tasks`, and each adds one superstep toward `recursion_limit`. They write no state and have no events wrapper, so there are no `node_started`/`node_completed` events, node results or final outputs for them, and no consumer in the API enumerates graph nodes. A LangSmith trace does list them.
  - A run paused before this deploy keeps the old wiring's early Join firing at most once on resume and never produces a second End (checked by pausing a run on the old wiring and resuming it on the new one, on the in-memory saver: the Join and End each started once in both pause shapes; the Postgres pause test covers a run started and resumed on the new wiring).
  - Not addressed (follow-up): an ordinary step reached by parallel paths outside any Join region still runs once per arrival.
- **Tests:** `tests/unit/engine/test_join_barrier.py` compiles AND runs every accepted topology (Join and End each exactly once, every lane's output in state): unbalanced paths, fan-out/Join/If both-to-End, lanes with an If, an inner Join, a third lane with its own End, nested Joins, nested fan-out, fan-out straight into the Join, Start fanning out, a note edge into the Join, loops (Join per iteration, loop inside a lane, loop re-entering a plain Join), approval in a lane (approved, rejected, barrier partly filled at the pause); the four refusals with their messages and save-warns-run-blocks; wiring (merge has no `join:` channel, barrier has exactly one, relays only where needed); and a relay lane emits no events and no node result. Integration: save warns and run/publish are refused with no execution row (`tests/integration/test_join_problems.py`), a paused run edited into a lane-escape is refused on resume with the pause kept, and one real `AsyncPostgresSaver` pause/resume with the approval in one lane while the other is already in the barrier.

### Fixed — review-gate findings on PR #57 (2026-11-27)

- **Resume, run and publish now enforce every structural rule, not just missing branches.** `validate_workflow_runnable` runs `collect_workflow_violations` first, so a paused workflow edited into an End-rule violation (or any other shape error) is refused with 422 (and the `unrunnable` email redirect) before a decision is recorded, instead of failing inside `build_graph` with a developer message. Save still only warns.
- **Saving a published workflow warns about undeclared `{{variables}}`.** The publish gate only checks when a save makes a workflow public, so a later edit could add one silently. `warnings` now includes non-blocking `unknown_variable` entries (`branch` null) for published workflows; the Designer summary no longer says "can't run yet" when only those are present.
- **End could run twice behind a parallel fan-out.** The "several edges into one End" rule proved two branches exclusive from the if-else/approval branches alone, which is wrong when an earlier step fans out (a non-conditional step with two or more outgoing edges runs them in parallel, so one path can bypass the conditional). Four shapes the previous commit newly accepted, and one older hole, ran End twice. `collect_workflow_violations` now allows several edges into an End only when no ancestor of that End (walking executable edges backwards) is a fan-out; otherwise it is the strict one-edge rule, with a message that says the End can be reached by parallel paths and to give each path its own End step (a Join is not offered as the fix: it is not a barrier for unbalanced paths, and a Join followed by a conditional into one End is still refused). **Compatibility:** an existing saved workflow that fans out and has several edges into one End now fails this check on save (and on run) until each path has its own End. Accepted (single user). Tests: five refused topologies, six accepted shapes, and a run-it test that asserts End executes exactly once.
- **Saving a published workflow no longer 422s while a branch is unconnected.** The Designer autosave and the settings page send `isProduction` and the slug on every save, and the publish gate ran on each, so rewiring or renaming a published workflow was refused instead of saved with a warning. The gate (and the undeclared-variable check) now runs on `PUT /workflows/{id}` only when that save makes the workflow publicly reachable: it becomes production, or its slug changes (a new public URL). `/api/run` still refuses to run a published workflow that is unrunnable, and the admin promote is unchanged.
- **`POST /api/run/{slug}`: an idempotent replay returns the original run.** The runnable gate ran before the replay lookup, so retrying a request that had already started a run got a 422 if the workflow was edited in between. It now runs only when no existing run is replayed.
- **Resuming a paused run is refused when its workflow became unrunnable.** If the workflow was edited into a canvas with an unconnected branch while a run waited for approval, the decision was recorded and the resume enqueued, and the run then failed with a developer-facing "branches mismatch". `POST /executions/{id}/resume` and the emailed approval link now check first and answer 422 (email: a new `status=unrunnable` result page) BEFORE recording anything, so the pause survives: fix the workflow, then approve again.
- **AI Builder repair round now shows the settings of a node with an unconnected branch even when its label differs from its id** (the issue reads `"Label" (node-id)`, which the quote-based match missed); matching is now structural.
- **File triggers: one behaviour for an unrunnable workflow, and no log spam.** `composer watch` moved the file to the error folder on HTTP 422 while the server poller left it in place and warned on every poll. Both now leave the file where it is (nothing lost, and it is picked up by itself once the workflow is fixed), and the warning is logged once per workflow per 15 minutes per process (`src/warn_throttle.py`).
- **Logs: `exception.root_frames`.** `exception.frames` covers only the outermost exception's traceback, so `raise HTTPException(...) from exc` lost the cause's location. The new `exception.root_frames` carries up to 10 innermost frames of the innermost exception in the chain (same format and sanitising; omitted when there is no chain). The 4096-byte cap trims outer frames first, then root frames, then the chain. Catalog (`docs/telemetry/signal-catalog.md`) and its pinned test updated.
- **Docs:** the designer guide now says a From that renders empty after substitution also uses the platform sender.
### Fixed — an approval wired to only one exit saved, was handed back by the AI Builder, then failed at run time (2026-11-27)

- **What happened:** a User Approval node with only its `approved` edge connected saved fine, the AI Builder returned it as valid, and the run failed with `user-approval node 'approval-1' branches mismatch: missing=['rejected'], got=['approved']`. The save validator (`collect_workflow_violations`) only checked that connected edges were labelled; the check that every required exit is connected lived only in the graph compiler (`_branch_mapping`).
- **Rule: warn on save, refuse to run.** `required_branches(node)` in `src/engine/graph_builder.py` is now the single definition of a conditional node's exits (if-else `true`/`false`, while `body`/`exit`, user-approval `approved`/`rejected`, decision binary `true`/`false` or its option labels); the compiler and the new `collect_missing_branches` both use it. Saving still succeeds (a half-built canvas must save) and the workflow response carries `warnings`. Starting an execution, `POST /api/run/{slug}`, publish (`PUT isProduction`) and admin promote (`admin-flags`) answer `422` with the message before any execution row exists; the Drive file-trigger poller skips the workflow and leaves its files in place. `validate_workflow_shape` is deliberately unchanged (it runs on every save); the run/publish gate is the separate `validate_workflow_runnable`.
- **AI Builder:** a missing exit is an issue in its repair rounds, so it connects it before handing the workflow back; `validation_errors` in the builder response includes it too.
- **Designer:** an amber badge on the offending node (message on hover), a "N problems: this workflow can't run yet" summary by Save/Run, and the server's refusal kept on screen in the Run draft and Publish dialogs. `frontend/lib/api/generated/schema.ts` was edited by hand for `WorkflowRead.warnings` / `WorkflowWarning` (the file was already behind the server's OpenAPI; a full regeneration would pull in unrelated changes).
- **Also fixed (same user, same workflow):** connecting the approval's `rejected` handle straight to the End node that the `approved` path also reaches was refused on save with "End node must have exactly one incoming edge ... (found 2)". The End rule compared the markers of each incoming edge's source node, which never contain the branch the edge itself leaves by. It now compares per-edge markers, so mutually exclusive branches of one node (directly or through steps) can share an End. Two sequential steps, or two edges from the same branch, into one End are still refused.
- **Tests:** unit (rule, agreement with `_branch_mapping`, End rule, Builder repair round, poller), integration (save warns, run/publish/promote/external invoke refused with no execution row, complete workflow still runs, shared End runs to completion on approve and reject), vitest (node badge, save summary, Run and Publish refusals).
- **Also fixed (email node sender, same branch):** a workflow's email node had a From on `flowcomposer.com`, which is not verified in the platform's Resend account, and the run failed with a raw `Resend API error 403 ... domain is not verified`. An empty or whitespace-only From (after substitution) now sends from `settings.resend_from_email`, the sender approval and transactional emails already use; a non-empty value is validated as before, and both empty still raises. A Resend 403 `validation_error` saying a domain is not verified now raises an `EmailNodeError` that names the domain and says to verify it in Resend (Domains) or clear the node's From (status code kept, no key or headers; other Resend errors unchanged; `ResendEmailProviderError` now carries `status_code`/`body`). The AI Builder prompt tells it to leave `emailFrom` empty unless the user gives an address (completeness never flagged an empty From). The Designer's From field says an empty value uses the platform's verified sender (generic wording; no endpoint exposes the address). Tests: executor unit tests, builder prompt and completeness tests, vitest for the panel.

### Removed — SQLAlchemy migration phase 6: Prisma, asyncpg and Node.js (2026-11-27, PR #56)

- **Packages out:** `prisma`, `asyncpg` and `asyncpg-stubs` leave `pyproject.toml` and `uv.lock`, together with the two transitive packages only Prisma needed (`jinja2`, `tomlkit`). No other locked version moved. `tests/unit/db/test_prisma_import_boundary.py` now scans `src`, `tests`, `scripts` and `frontend/scripts`, and fails if either package is importable or if a test assigns `app.state.db`.
- **`prisma/` deleted** (the schema and the 20 migrations), with the two tests that pinned it (`test_prisma_frozen.py`, `test_prisma_execution_schema.py`). The history stays in git.
- **`0001_baseline` now creates the base schema.** It inlines the exact SQL of Prisma's 20 migrations, so `alembic upgrade head` alone builds a fresh database (CI and the E2E job now do exactly that). A fingerprint test freezes the SQL, and golden catalogs of a database built by Prisma are compared with a fresh Alembic build at revisions 0001 and 0004. A database that only Prisma built (no `alembic_version`) is adopted without running DDL when all 20 Prisma migrations are recorded as finished; a partial or unknown history, or tables with no Prisma history, are refused with a message naming the problem. `alembic downgrade` below 0001 is refused. `env.py` pins `search_path` to `public` for the whole migration session (`SET LOCAL`).
- **No revision id changed and production's database is untouched.** Production is already past 0001 (at `0004_langgraph_saver_tables`), so the first phase 6 deploy's `alembic upgrade head` is a no-op there (or applies only a newer revision that is pending). No `alembic stamp` is needed anywhere. `_prisma_migrations` and the two old checkpoint tables stay until phase 7. Rollback is a Cloud Run revision swap with no database action (runbook updated).
- **Build, CI and deploy are Alembic-only.** The Dockerfile no longer installs Node.js, the Prisma CLI or the generated client; CI, the E2E job, the live-provider smoke workflow and the deploy workflow run `alembic upgrade head` only. The deploy keeps its order: checkpoint guard, `alembic upgrade head`, `alembic current`, then `gcloud run deploy`; its migration step now allows a 15 s database connect timeout because the guard is the first connection to Neon. `tests/unit/test_build_files.py` keeps Prisma and Node.js out of the build files. Image size before and after: measured at release (not recorded in this entry).
- **Scripts:** `scripts/seed_templates.py` and `frontend/scripts/promote_admin.py` run on `one_shot_session` and the repos, with integration tests (`promote_admin.py` is what the Playwright admin spec calls). The Prisma row-lock proof of concept (`scripts/poc_persistence_row_lock.py`, ADR-0031) is deleted.
- **Tests:** the integration modules that used the Prisma-backed test client now use a small ORM-based `Rows` helper; the dead `app.state.db` mocks in the unit tests are gone; `tests/_rate_limit_reset.py` and `tests/_checkpoint_reset.py` use psycopg.
- **Docs:** ADR-0037; runbooks (`production-deployment.md`, `postgres-setup.md`, `gcp-cloud-run-setup.md`, `disaster-recovery.md`, `incident-response.md`, `scaling.md`), README, getting-started, architecture, CLAUDE.md (stack table, dev commands, Phase 0 gotchas) and `alembic.ini` no longer refer to Prisma commands. The incident-response sweep snippet now builds a one-shot SQLAlchemy engine instead of `Prisma(...)`. The production runbook also records that the image ships no `alembic.ini`, so migrations run only from a repository checkout.
- **Kept on purpose:** the Prisma-only `DATABASE_URL` query-parameter stripping in `src/db/url.py` (cleaning the secret is a separate ops change); historical "as Prisma did" comments in `src/db`; comment cleanups in files the telemetry work also edits (`src/api/executions.py`, `src/api/internal.py` and four test files) are left for a follow-up after that work merges.

### Fixed — startup could hang until Cloud Run's 240 s startup probe killed the instance (2026-11-26)

- **What happened:** on 2026-11-26 at 00:00 UTC one new instance of revision `composer-backend-00391-6tl` (phase 5) never finished its FastAPI lifespan, so uvicorn never bound port 8080 and the TCP startup probe failed after 240 s (a scheduled `POST /internal/sweep` routed to it got a 503). Startup had awaits with no upper bound: the checkpointer's schema-check query (new in phase 5; the pool's checkout timeout does not cover its liveness check on the connection, and the query had none) and the LLM key sync query. A connection the database stopped answering (TCP open, nothing returned) held either one for the kernel's retransmission timeout, about 15 minutes. Reproduced with a proxy that goes silent mid-conversation (`tests/integration/startup/`): before the fix both cases hung past the 45 s test guard. Which step hung in production is not known: production logs carry no message text (below).
- **Fix:** the schema check (checkout, liveness check and query) is bounded by `CHECKPOINTER_POOL_TIMEOUT_SECONDS`; every database-facing startup step runs under a new overall deadline, `STARTUP_TIMEOUT_SECONDS` (default 60 s), and a breach raises `TimeoutError` naming the stuck step, so Cloud Run starts another instance; every connection (SQLAlchemy, checkpointer pool, LISTEN) carries libpq `connect_timeout`, TCP keepalives and `tcp_user_timeout` (`src/db/libpq.py`). Startup logs one INFO line per step (`startup: sqlalchemy ready`, `startup: checkpointer ready`, `startup: notifications ready`, `startup: llm key sync done`, `startup: complete`).
- **Known gap (telemetry, not fixed here):** `src/telemetry/logging.py`'s `JSONFormatter` drops every message that is not an allow-listed template, and every traceback, so these startup lines and uvicorn's "Application startup failed" reach Cloud Logging as `{"level", "logger"}` only. Handed to the telemetry work.

### Changed — SQLAlchemy migration phase 5: official LangGraph checkpointer and psycopg notifications (2026-11-25)

- **Official saver:** graphs now checkpoint with `langgraph-checkpoint-postgres` on its own `psycopg_pool` (separate from the SQLAlchemy pool, so a long run cannot starve request handlers). The saver's tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) are Alembic revision `0004_langgraph_saver_tables`; `setup()` is never run, and startup checks the saver schema version. The old `langgraph_checkpoints` and `langgraph_checkpoint_writes` tables are kept until phase 7.
- **Copy tool and deploy guard:** `composer checkpoints copy --to postgres|legacy (--execution <id> | --all-waiting) [--force]` copies a run's snapshots between the two savers, converting channel versions both ways. `composer checkpoints guard` runs in `deploy-gcp.yml` and fails the deploy while an active run has checkpoints only in the old tables (fail closed). Runbook and rollback procedure: `docs/operations/production-deployment.md` "Checkpointer cutover".
- **Copy-on-resume:** resuming a run first copies its thread from the old tables when they are ahead, so a run that paused on an old instance during the traffic switch still resumes.
- **Fail closed instead of restarting from scratch (deliberate change):** a resume that finds no checkpoint now fails the run with the new failure code `checkpoint_missing`; a copy-forward or read failure during a resume fails it with `checkpoint_sync_failed` (old-table rows intact, recoverable). Both are new `failure_code` values in the telemetry catalog (`src/telemetry/attributes.py`, `docs/telemetry/signal-catalog.md`); the Codex telemetry work must treat them as known values.
- **Deletes cover both table sets** (all five checkpoint tables) in the same transaction as the execution delete; newest checkpoint is chosen by id.
- **LISTEN/NOTIFY on psycopg:** one lazy listener per process on the direct (non-pooler) endpoint, opened while at least one WebSocket watches and closed 30 s after the last leaves; NOTIFY goes through the SQLAlchemy pool. This should fix live updates in production: the asyncpg listener ran on `DATABASE_URL`, which is Neon's pooler host, where Neon documents that LISTEN is not delivered, so the WebSocket was probably falling back to its 15 s poll (not yet confirmed against production). A WebSocket now wakes only for its own execution.
- **Removed from `src`:** `asyncpg`, `prisma` and `src/storage` (`PrismaCheckpointSaver`, `get_db`, `prisma_lifespan`); `tests/unit/db/test_prisma_import_boundary.py` now scans all of `src`. The packages leave the dependencies in phase 6. A test-only shim, `NEEDS_LEGACY_PRISMA`, keeps the few remaining Prisma-shaped fixtures working until phase 6 removes it.
- **New settings:** `CHECKPOINTER_POOL_MIN_SIZE`, `CHECKPOINTER_POOL_MAX_SIZE`, `CHECKPOINTER_POOL_TIMEOUT_SECONDS`, `CHECKPOINTER_USE_DIRECT_ENDPOINT`, `DATABASE_DIRECT_URL` (optional; derived by stripping `-pooler`), `EVENT_LISTENER_IDLE_CLOSE_SECONDS`.
- **Tests:** cleanup of every test that runs a graph now clears all five checkpoint tables, so the Alembic down-revision tests no longer see leftover saver rows when the whole suite shares one database.

### Changed — telemetry phase 5 completion: execution observability, hardened attempt history, fail-fast decision-less resume (2026-11-27, PR #57)

- **Observability API and UI.** Two read-only endpoints, `GET /executions/{id}/observability` and `GET /executions/{id}/attempts`, expose an execution's lifecycle and attempt history. The runner and admins can read them; everyone else gets 404. Owners get a safe projection (status, timing, attempt count, results, fixed failure guidance); admins add thread ID, failure code, delivery attempts and lease detail. Failed executions are `assessment_required` and canceled ones `ineligible_canceled`; there is no recovery action. The run-history page gains a status filter, and the execution page shows a lifecycle summary, an attempt timeline and (admins only) diagnostics, refreshed by its one progress socket (workflow and approval events, 300 ms debounce) with polling as a fallback. The timeline says "Showing N of M attempts" when history exceeds one page.
- **Behaviour change: a resume claim without `_resume_decision` now fails the row at once.** `POST /internal/claim-and-run` (kind `resume`) used to answer 422 and leave the row running and leased, with its attempt open, until the lease sweeper failed it minutes later. It now marks the row failed (`failure_code` `execution_error`, attempt closed) and then returns the same 422; a failed write there is logged and never masks the 422. This closes the phase 4a "D9 (kept)" parity pin and the phase 4b "4a D9 leftover" follow-up.
- **Fixed during the rebase onto phase 6:** resume's `checkpoint_missing` and `checkpoint_sync_failed` failures did not carry the attempt ID, so the fenced transition refused them and the run stayed `running` with its attempt open. They now pass it (regression test added).
- **Production logs now say where an exception happened (privacy unchanged).** `JSONFormatter` adds `exception.type` (`module.QualName`), `exception.chain` (class names, at most 5) and `exception.frames` (the 15 innermost `module:function:lineno`, no source lines, locals, arguments or paths) to any record with `exc_info`, on every logger including `uvicorn.error`. The exception message and the log message stay out of the output; the line keeps its `redact(...)` pass and 4096-byte cap, dropping outermost frames first. Two production failures (a `WorkflowValidationError` run failure, a 500 from `POST /builder/{id}/message`) could not be diagnosed from bare `{"level","logger"}` lines. Closes the "known gap" in the startup-hang entry below. Documented in the signal catalog (`Log exception fields`).
- **Fixed:** rows paused before the `_pending_approval_since` stamp existed are resumable again (status-only guard) instead of answering 500.
- **`0005_execution_attempts` downgrade refuses while history exists** (any `execution_attempts` row or any `pending_attempt_approval_id`), naming the counts and the export-then-`TRUNCATE` path. The pending-approval foreign key is added `NOT VALID` then validated, with a partial index so deleting an approval does not scan `workflow_executions`; the migration docstring states that the split does not reduce locking inside env.py's single transaction.
- **Rollback repair:** `POST /internal/sweep` closes attempts left open under terminal executions by an older image (`failure_code` `closed_by_reconciliation`). Runbook: `docs/operations/production-deployment.md`, "Rolling back across the execution-attempts migration".
- **Skipped on purpose:** concurrent blocked-update race tests (including for the reconciliation `UPDATE`), merging `has_history` and the count into one query, a cosmetic `approval_id` gap on attempts opened during the deploy window, and a possible deadlock between the 0005 migration and a concurrent resume during the deploy (opposite lock order on `workflow_executions` and `approvals`; pre-dates this work). Details: the plan Outcome sections.
- **Docs:** signal catalog, API reference, roadmap Phase 5 status, plan outcomes. Final full-suite counts and the PR number are not recorded yet.

### Changed — durable execution attempt history (2026-11-25)

- A successful worker claim creates an opaque `attempt_id` and an immutable history row in the same transaction as the lease. The first real post-migration claim starts at ordinal 1; later resume claims append a new ordinal and retain the exact approval reference.
- Attempts record paused, completed, failed, and canceled outcomes. A paused attempt remains unchanged when its execution is later canceled or an approval expires.
- Executions with no persisted attempts expose empty history; delivery counters and summary timestamps do not synthesize rows. An empty history page is distinct from a missing execution.
- Real-Postgres integration coverage verifies claim → pause → approval → resume claim → complete and observes the committed claim from a separate session before graph execution.
- Owner/admin history APIs and UI are Tasks 5.2/5.3. Recovery eligibility and recovery transitions remain deferred to Task 7.2.

### Changed — SQLAlchemy migration phase 4: executions, events, rate limits, approvals and resume (2026-11-25)

- **What moved (4a and 4b ship as one change):** every read and write of `workflow_executions`, plus `execution_events`, `rate_limit_buckets` and `approvals`, now go through repository modules in `src/db/repos/` (`executions.py`, `events.py`, `rate_limits.py`, `approvals.py`, `checkpoints.py`). That covers the execution routes (create, list, get, delete, bulk delete, cancel, resume), external invoke, the executor and cooperative stop, the work claim, the stuck-execution and lease sweepers, the event WebSocket, the builder's failed-run diagnosis, the in-app resume and the emailed approval link (4b); and the migration CLI and reconcile. The checkpointer and LISTEN/NOTIFY stay as they are until phase 5. No Alembic migration.
- **Proof:** the behaviour was pinned first, on the unchanged Prisma code, by `tests/integration/sqla_phase4a` and `tests/integration/sqla_phase4b` (behaviour oracles), then the same tests passed on the ported code. Oracle tests that pinned bugs were deliberately flipped (below).
- **Event sequence numbers (both bugs fixed):** sequence numbers used to be `count(*) + 1`. (a) Parallel graph branches appended at once, one insert hit the unique `(execution_id, seq)` index and the event was silently dropped. (b) After the retention sweep deleted an execution's oldest events, `count + 1` equalled an existing number, so every later event of that run was dropped. An append now takes a per-execution advisory lock and inserts `MAX(seq) + 1`, committed before the NOTIFY is sent.
- **Rate limiter is atomic:** same algorithm, but the bucket is read `FOR UPDATE`, so concurrent requests can no longer over-admit; N concurrent checks on a bucket with k tokens admit exactly k.
- **Work claim is one statement:** `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED) RETURNING`, with a lock timeout, a statement timeout and an overall 10 s bound, committed before any graph run starts. The resume decision comes from the row the claim returned instead of a second read.
- **Guarded status changes:** each (cancel, fail, complete, wait for approval, the three sweeper writes) is one `UPDATE ... WHERE <guard> RETURNING id`, so there is exactly one winner when writers race.
- **Delete is atomic:** deleting one or many executions removes the rows, their checkpoints and their events in one transaction (previously four separate statements). A single delete that loses a race against another delete now answers 204, as the bulk delete does, instead of 500.
- **Short sessions:** no database session is held across a graph run, an LLM call, the Cloud Tasks enqueue, an approval email, the sync-invoke poll (each poll is its own read) or a WebSocket wait.
- **Bulk deletes of more than 65,535 ids** no longer fail: id lists are bound as one array parameter rather than one parameter per id.
- **Reconcile is atomic** across workflows, executions and MCP servers (one transaction, committed by the caller).
- **Small behaviour notes:** `_to_execution_read` maps a null `node_results` or `variables` to `{}`. `/internal/sweep` and `/internal/claim-and-run` answer 503 `database unavailable` when the app has no sessionmaker (only in database-less test apps; production always has one). The event WebSocket closes with 4500 before authenticating when there is no sessionmaker.
- **Builder diagnosis scoping** (reading only your own run of the workflow being built) shipped separately as the security fix in PR #37 and is ported here unchanged.
- **Kept as-is (pinned by the oracle, listed as follow-ups):** cancel's response carries the pre-update row, so `completedAt` is `null` in it; a resume-kind claim without a stored decision answers 422 and leaves its lease for the sweeper; `POST /api/run/{slug}` leaves a row `queued` when the enqueue raises; `list_executions` has no tiebreak; `sweep_expired_approvals` filters in Python and compares the whole `variables` document.
- **Approval resume is one transaction (4b, DB1):** `POST /executions/{id}/resume` and the emailed-link confirm each run one guarded `UPDATE ... WHERE status = 'waiting_approval' RETURNING` that moves the row to `running`, clears the lease and stamps `_resume_decision` in the same statement, and write the `approvals` row in the same transaction. The task is enqueued only after the commit. This closes two windows: a redelivered task claiming a row that was `running` with no decision yet (it answered 422 and left a lease), and a resumed run with no approval audit row. Exactly one of two racing resumes wins (200 and 409).
- **Stale emailed link cannot resolve a later pause (4b, DB2):** the confirm's guarded statement also requires the row to still be paused at the same node and `_pending_approval_since` the token was minted for. Before, a link from an earlier pause of a re-pausing node could approve the new pause; it now answers "invalid" and writes nothing.
- **Malformed decision claim is invalid (4b, DB6):** a signed token whose `decision` is neither approve nor reject used to 500 after the claim; it is now "invalid" before any write.
- **503 without a database (4b):** resume, the emailed-link preview and confirm answer 503 `database unavailable` when the app has no sessionmaker (database-less test apps only).
- **Kept as-is, listed as follow-ups (4b):** the approval token stays in the frontend query string (DB3); an enqueue failure after a resume is left to the orphan sweeper (DB4); resume's response carries the pre-transition row (DB5).
- **Rate-limit lock wait is bounded:** the limiter transaction starts with `SET LOCAL lock_timeout = '2s'`; a timeout on a bucket's row lock is a deny (retry after 1 s), never a 500, and consumes no token.
- **Pool sized for phase 4 traffic:** `db_pool_size` and `db_max_overflow` default to 5 and 5 (were 2 and 3), since SQLAlchemy now carries all execution traffic behind Neon's `-pooler` host (3 instances x 10 = 30 connections).
- **Follow-ups:** pool raised to 5+5 in this PR; revisit after the production soak with real checkout-wait numbers.

### Changed — Dependabot version updates run monthly (2026-11-25)

- **Why:** Dependabot pull requests get no repository secrets, so their CI cannot pass, and weekly runs mostly produced noise. Version updates are now monthly. Security alerts and their pull requests are unchanged.

### Added — warn before overwriting someone else's workflow changes (2026-11-24)

- **Before:** two people editing the same workflow meant the last save silently won, including a builder (Build with AI) message that finished after someone else had saved.
- **Now:** `PUT /workflows/{id}` and `POST /builder/{id}/message` take an optional `expectedUpdatedAt`, the `updatedAt` the client last saw. If the workflow changed since, nothing is written and the answer is `409` with `{"detail": {"code": "workflow_changed", "message": "workflow changed since you loaded it", "currentUpdatedAt": ...}}`. Optional, so existing scripts behave exactly as before; a workflow deleted meanwhile is still 404.
- **Atomic:** the repository's `update` takes `expected_updated_at` and issues one `UPDATE ... WHERE id = :id AND updated_at = :expected RETURNING`, raising `StalePrecondition` (new, in `src/db/errors.py`) when no row matches but the workflow exists. No read-then-write window, so of two concurrent saves with the same precondition exactly one succeeds.
- **Builder:** checked once before the model turn (no wasted turn on an outdated canvas) and again under the existing row lock when saving. The response carries the new `workflow.updatedAt` for the next message.
- **Precision:** `updated_at` is `timestamp(3)` (milliseconds) and is truncated to milliseconds on write, so the `updatedAt` a response returns round-trips into the next precondition exactly. Two saves within the same millisecond share a timestamp and cannot be told apart by it; acceptable for human edits.
- **Designer:** always sends the last-seen `updatedAt` (from load and from each save or builder response, not from background refetches the canvas does not show). On `409` a dialog, "This workflow changed", says when and offers **Reload** (discard unsaved changes, fetch the latest) or **Overwrite** (resend without the precondition). Workflow settings (save and unpublish) do the same. The publish dialog is unchanged: it re-fetches immediately before saving, and it reads any 409 as a slug clash.
- **Sub-millisecond stamps:** `expectedUpdatedAt` is truncated to milliseconds (`truncate_to_millis`, next to `ensure_utc`) before it is compared, in `PUT` and in the builder's pre-check, so a client echoing `.123456Z` matches the stored `.123`.
- **No false conflicts with yourself:** the Designer's saves are now serialized (`useAutosave`): a save requested while another is in flight waits for it and then reads the stamp its response returned; several waiting requests coalesce into one. The builder waits for an in-flight save before it reads the stamp, and Overwrite applies to its own save only. The dialog is titled "This workflow was saved elsewhere" because the other save may be the user's own second tab.
- **Unmount flush:** a debounced save flushed when leaving the page that gets a 409 is dropped rather than overwriting the other save.
- **Follow-up (not done):** the workflow settings page still reseeds its form whenever the workflow query refetches, as before; a refetch can therefore discard form edits that were not yet saved.
- No Alembic migration. The "concurrent edits are last-write-wins" follow-up from the SQLAlchemy phase 3 plan is done.

### Changed — workflow assignments now have foreign keys to users (2026-11-24)

- **Before:** `workflow_assignments.user_id` and `assigned_by_id` were plain text with no foreign key, so an assignment could point at a deleted user, and a grant to a user deleted mid-request succeeded.
- **Now:** `user_id` references `users.id` ON DELETE CASCADE (deleting the assignee deletes their assignments); `assigned_by_id` references `users.id` ON DELETE SET NULL (deleting the granter keeps the assignment, with no granter).
- **API contract change:** `assignedById` in the assignments responses is now nullable (`string | null`); the frontend type is updated (nothing in the UI reads it).
- **Grant errors:** a grant that loses a race with the target user's deletion returns 404 "user ... not found". A granter who has no `users` row (the dev-mode identity `dev`, or an embedded-mode JWT subject, which nothing provisions) now gets 409 "your account has no user record; sign in through SSO before granting access" instead of a misleading 404 naming the target. Dev mode no longer seeds a `dev` row, so grants made as `dev` fail until a row exists.
- **Migration (runs on deploy):** Alembic `0003_assignment_user_fks` first cleans existing orphans, deleting assignments whose assignee no longer exists and setting `assigned_by_id` to NULL where the granter no longer exists, and logs only the counts. It then drops NOT NULL on `assigned_by_id`, adds `workflow_assignments_user_id_fkey` and `workflow_assignments_assigned_by_id_fkey`, and adds an index on `assigned_by_id` (so the SET NULL cascade does not scan the table when a user is deleted).
- **Locks during deploy:** it locks `workflow_assignments` (ACCESS EXCLUSIVE: all reads and writes of assignments wait) and `users` (SHARE ROW EXCLUSIVE: user writes wait, reads continue) up front in that fixed order, briefly, bounded by a 5 s `lock_timeout` (and 60 s `statement_timeout`) in both directions; a busy table fails the deploy fast and it can be retried.
- **Rollback:** `alembic downgrade` drops the constraints and index and restores NOT NULL, which FAILS (and changes nothing) once any assignment has a NULL granter. Reassign or delete those rows first; the migration does not invent a granter.
- **Cleanup code:** `DELETE /internal/test-users/me` still deletes the test user's assignments explicitly, including ones it granted to other users (throwaway data), though the database would now keep those with a NULL granter.

### Security - builder diagnosis only reads your own runs of the workflow being built (2026-11-24)

- **Before:** a user with access to any workflow could send a builder message naming another user's execution id (on any workflow) and have that run's status, error, node results and some variables (only secret-looking keys were redacted) added to their builder chat, where the model could repeat them.
- **Now:** the builder diagnoses an execution only if it belongs to the workflow being built and the caller started it (admins: any user's run, but still only of that workflow). This is the same owner-or-admin rule as `GET /executions/{id}`. Otherwise it behaves as if the execution does not exist: no diagnosis, no error, nothing revealed.

### Fixed — `/ready` tolerates a Neon cold start (2026-11-24)

- **Before:** the readiness database check made one 1.0 s attempt. On 2026-11-23 at 16:55:53Z, after about 10 minutes idle, one `/ready` returned 503 `database: unavailable` after 1.25 s while Neon woke from scale-to-zero; the next request 7 s later returned 200 in 0.4 s.
- **Now:** if the first attempt finds the database unreachable, `/ready` waits 0.1 s and tries once more with a 0.8 s timeout. The worst case is 1.9 s, under Cloud Run's planned 2 s startup-probe timeout. A reachable database with a schema mismatch is not retried. The response still carries only the bounded component states, never exception text.

### Changed — production deploys queue instead of running in parallel (2026-11-24)

- `.github/workflows/deploy-gcp.yml` now has a `concurrency` group (`deploy-gcp-production`, `cancel-in-progress: false`). Before, two merges close together ran two production deploys at once: two `alembic upgrade head` and two `gcloud run deploy` racing. Now the second waits for the first. A running deploy is never cancelled, since stopping one mid-migration is worse than waiting. GitHub keeps one pending run per group, so a third queued run replaces the second; that is fine because the newest pending run deploys the newest `main`.
- `tests/unit/test_deploy_workflow.py` asserts the group and `cancel-in-progress: false`.

### Changed — assignees can start runs of workflows they're assigned to (2026-11-23)

- `POST /executions` now accepts an assignee of the workflow, alongside the owner, an admin, and anyone for a public workflow. Before, an assignee could open and edit a workflow (and use the builder) but got 404 when they pressed Run. Anyone else still gets the same 404 as a missing workflow. The assignment is read in the same short session as the workflow, and only when the owner, public and admin checks fail.
- External invoke (`POST /api/run/{slug}`) is unchanged: it still needs a production workflow and a public workflow, the owner's key, or an admin key; an assignee's key is refused.

### Security — idempotency keys are scoped per user (2026-11-23)

- **Before:** the idempotency key was unique per workflow, not per user. On a public workflow (or one shared with assignees) a second user who sent the same `idempotencyKey` as an earlier caller got that caller's execution back from `POST /executions` or `POST /api/run/{slug}`, including its input and output (and, with `sync`, the result). Even after that was closed with a 409, anyone able to start runs could still claim a key before the real caller (who then got 409) or probe whether a key had been used.
- **Now:** keys are unique per `(workflow, user)`. Another user's use of a key is invisible: a second user sending the same key gets their own new execution (202 on `/executions`), and each caller's retry replays their own. The lookup includes the caller's id on the fast path and the lost-race path of both endpoints. `require_same_caller` stays as a fail-closed 409 backstop that should now be unreachable.
- **Migration:** Alembic `0002_idempotency_per_user` creates the unique index `workflow_executions_workflow_id_user_id_idempotency_key_key` on `(workflow_id, user_id, idempotency_key)`, then drops `workflow_executions_workflow_id_idempotency_key_key`, in one transaction. It runs automatically on deploy (`alembic upgrade head`). The new index is strictly looser than the old, so it cannot fail on existing data. Downgrade fails if two users now share a key on a workflow, which is expected. Prisma's frozen schema still declares the old compound unique; the code no longer uses `workflowId_idempotencyKey` for lookups.
- **Not `NULLS NOT DISTINCT`:** that option applies to every column of the index, so rows with a NULL `idempotency_key` (almost all of them) would collide. The index is a plain unique index; rows with a NULL `user_id` are not covered by it. If the code is deployed before the migration has run, a key that another user holds returns 409 "idempotency key already used for this workflow" rather than a 500.
- **Lock safety:** the migration sets a 5 s `lock_timeout` and 60 s `statement_timeout` (`SET LOCAL`), in both directions, so a busy `workflow_executions` table fails the deploy fast instead of queueing every execution read and write behind its locks. Re-run the deploy when traffic is quieter.
- **Rollback:** do not roll Cloud Run back to a revision before this release once two users share a key on a workflow; the old code would replay an arbitrary one of those executions. Roll code back only together with `alembic downgrade`, which fails in that case by design.

### Changed — SQLAlchemy migration phase 3: workflows (2026-11-23)

- **Repositories:** `workflows` and `workflow_assignments` now go through `src/db/repos/workflows.py` and `workflow_assignments.py`. This covers the workflow routes, assignments and owner reassignment, the builder's load and save, external invoke, execution start, `poll_file_triggers`, the executor's workflow read, test cleanup, and the OAB migration writer, runner and reconcile. The Prisma import boundary test now also covers `src/api/workflows.py` and `src/api/test_cleanup.py`; nothing in `src` calls `db.workflow` or `db.workflowassignment` any more.
- **Behaviour is proven:** the tests in `tests/integration/sqla_phase3/` were written first against the Prisma code and pass unchanged after the move.
- **Deliberate behaviour changes:**
  - Owner assignment and grant are one transaction each (user lookup, write, one commit).
  - Grant and revoke take a row lock (FOR NO KEY UPDATE) for the owner check, so a concurrent owner change cannot slip between check and write.
  - A grant that loses a race with a deletion gives 404 instead of 500; the detail names the user when a user constraint was hit.
  - The builder re-checks access when saving: if the assignment was revoked during the LLM turn, the save gives 404 and commits nothing. A save after the workflow vanished also gives 404.
  - No database session is open across the builder's LLM loop, external invoke's enqueue and sync wait, execution start, `poll_file_triggers`' Drive calls, or the executor's run. Unit tests pin the ordering.
  - The executor fails the execution with a clear error when no sessionmaker is registered.
  - The workflow routes, builder and external invoke answer 503 without a database.
  - The migration writer is strict about its input and inserts per row with its own commit; logs carry only the exception class and row id.
- **Kept as-is on purpose:** workflow search does not escape `_` and `%`, as before; concurrent edits stay last-write-wins; revoking a missing assignment is still 404; non-list `nodes` or `edges` in a migrated row open as an empty canvas.
- **Follow-ups (not in this phase):** optimistic locking on update and builder save; `poll_file_triggers` still loads every production workflow; a redacted secret echoed for a new node id stores `None` instead of a 422. (The missing `workflow_assignments` user foreign keys were added in Alembic `0003`, below.)

### Fixed — MCP custom headers sent; refresh tokens kept on re-grant; concurrent token refreshes serialized (2026-11-22)

- **MCP custom headers are now sent.** Before, headers saved on an MCP server (a tenant or gateway header, say) were stored and shown redacted but never put on a request, so servers that needed them rejected calls. Now every MCP request (initialize, tools/list, tools/call) carries them, with sensitive values decrypted just before use. The client's own headers (Content-Type, Accept, session id, protocol version) and the auth header from the server's auth type always win over a custom header of the same name.
- **Re-granting OAuth keeps the stored refresh token.** Before, a re-consent where Google (or an MCP IdP) omitted the refresh token overwrote the stored one with nothing, so the user had to reconnect once the access token expired. Now the stored refresh token is kept when the new grant has none (and a stored MCP scope when the grant and its state carry none); a new one still replaces it. The first grant is unaffected.
- **Concurrent refreshes of the same token are serialized.** Before, two callers that found the same token expired both posted the same refresh token, which IdPs that detect refresh-token reuse may revoke. Now a transaction-scoped Postgres advisory lock (keyed on the token's natural key) lets one caller refresh while the others wait WITHOUT holding a connection: they poll with `pg_try_advisory_xact_lock`, re-read the row and use the fresh token without posting. The refresh POST is bounded at 30 s and a waiter gives up after 35 s with a clear refresh error. The OAuth code exchange and the Drive re-grant take the same lock, so a re-authorization cannot be overwritten by an in-flight refresh.
- **Header secrets stay out of error text.** Before, an API key pasted with a trailing newline made the HTTP stack raise an error quoting the key, which was stored as the server's `last_error` and returned to every user of a shared server. Now create rejects CR/LF/NUL in tokens and header values (422 naming the field, never the value), strips surrounding whitespace, and rejects Host, Content-Length and other hop-by-hop headers; the MCP client no longer forwards that error text; and stored rows that predate the validation are filtered at send time, logging only the header name. A custom header that cannot be decrypted fails with a clear error.
- **Google Drive stores the requested scopes** when Google omits `scope` from a grant (RFC 6749 section 5.1), instead of NULL or an older value.
- **Shared MCP servers send the OWNER's custom headers for every user** who can use the server, mirroring the owner-token fallback (fix #5).
- **Short-session rule exception:** the winner of a refresh holds one database connection open across the token POST (the lock lives as long as the transaction). The fast path, where the token is still valid, takes no lock and keeps the short read session; waiters hold no connection. Documented in `docs/architecture.md`.

### Changed — SQLAlchemy migration phase 2: integrations (2026-11-22)

- **Repositories:** `mcp_servers`, `mcp_oauth_tokens`, `mcp_oauth_states` and `cloud_storage_connections` now go through repository modules in `src/db/repos/`. The Prisma import boundary test covers the MCP code, the Google Drive OAuth helpers, the MCP and cloud-storage routes, the tool registry and the mcp and download-pdf executors.
- **Behaviour is proven:** the 63 tests in `tests/integration/sqla_phase2/` were written first against the Prisma code and pass unchanged after the move. They use fake MCP servers and fake OAuth and Google endpoints at the HTTP layer, and check on the wire MCP fix #1 (RFC 8707 `resource`) and fix #5 (shared-server token fallback).
- **Short-session rule:** no database session is open across MCP, OAuth or Drive network calls. The executors, the MCP resolver, the OAuth helpers and the Drive helpers open one short session per database step. Unit tests pin the ordering.
- **Deliberate behaviour changes:**
  - OAuth state is consumed atomically (`DELETE ... RETURNING`), so a concurrent replay of the same state loses.
  - The MCP and cloud-storage routes return 503 when no database is attached.
  - A server deleted between the read and the update gives 404 instead of an error.
  - Test-connection returns its result with "(result not saved)" if saving it fails.
  - The Drive token helper raises `DriveConnectionMissingError` (404 from the picker-token route) when the connection vanishes mid-refresh, instead of returning an expired token.
  - The Drive OAuth popup gets its close page with an error when the database is unavailable, instead of a JSON 503 that left the popup hanging.
  - An ownerless shared MCP server gets "No OAuth token found".
  - The migration writer accepts `lastTested` and `expiresAt` as epoch milliseconds and treats naive timestamps as UTC. The migration runner logs only the exception class and row id.
- **Kept as-is, with follow-ups (all three since fixed, see the Fixed entry above):**
  - A Drive re-grant without a refresh token clears the stored one.
  - MCP custom headers are stored but never sent.
  - Concurrent refreshes of the same token can both POST the same refresh token.
- **Cleanup:** one shared `require_sessionmaker` in `src/db/runtime.py` replaces three copies of the 503 check. The Drive code exchange and refresh share one token-endpoint helper. The phase 1 test `test_api_keys_list_newest_first` leaves 50 ms between keys, so Windows' coarse clock cannot tie two timestamps.

### Security — MCP test-connection and OAuth authorize check server visibility (2026-11-21)

- **Before:** any authenticated member who knew another member's private MCP server id could call `POST /mcp-servers/{id}/test-connection` (server called with the owner's stored credential, reachability/tool count/error text returned, owner's connection status and tools overwritten) and `POST /mcp-servers/{id}/oauth/authorize` (authorize URL, client id, scopes and resource returned, state rows created).
- **Now:** both routes apply the resolver's rule (owner or shared) right after loading the server, before any MCP call or state write; otherwise they return 404 `MCP server '<id>' not found.`, identical to an unknown id. No admin bypass.
- The rule is exposed as `user_can_use_server` in `src/mcp/resolver.py` (renamed from the private `_user_can_use`, behaviour unchanged).

### Changed — SQLAlchemy migration phase 1: settings and admin (2026-11-21)

- **Repositories:** `deployment_settings`, `llm_models`, `llm_api_keys`, `users` and `api_keys` now go through repository modules in `src/db/repos/`. `src/db/runtime.py` gives sessions to code outside requests. Behaviour is unchanged except for the items below, proven by 21 API behaviour tests (`tests/integration/sqla_phase1/`) that ran against the Prisma code first and pass unchanged after the move.
- **Deliberate behaviour changes:**
  - Creating an LLM model gives 409 only for a real duplicate; other errors are 500 and no longer disguised as 409.
  - Concurrent registration with the same email gives 409 instead of 500.
  - A concurrent first SSO login re-reads the user instead of returning 500.
  - User deactivation (revoke keys and mark inactive) is one transaction.
  - The live user checks behind JWT routes and the `ck_` API-key auth fail closed when the database is not attached, except in `ENVIRONMENT=development`.
  - The agent's model-availability pre-flight fails open on a database error.
  - A failed API-key `last_used_at` update is logged (exception class name only).
- **Connection handling:** routes release their pooled connection before slow work (the builder LLM turn, provider probes, the password-reset email). API-key auth for `POST /api/run/{slug}` uses a short session that is closed before the workflow runs.
- **Kept as-is on purpose:** user search does not escape `_` and `%`, matching Prisma's behaviour.
- **New:** `check_database()` and `alembic_head_revision()` in `src/db/health.py` for the readiness probe. They read `src/db/migrations`, not `alembic.ini`, so they work inside the Docker image.
- **Testing:** tests run on the selector event loop on Windows so the SQLAlchemy integration tests work locally. The Prisma import boundary test now covers the migrated API, security, builder and CLI files.

### Fixed — Build with AI repair rounds can see what they are fixing (2026-11-20)

Follow-ups to the completeness work below.

- **Repair rounds now show node settings.** The canvas listing in the system prompt carries only each node's id, type and label, so a repair round was asked to fix a node it could not read (which guardrail checks were off, what instructions it had already written). The "Automatic check" message now ends with a "Current settings of those nodes" block: the `data` of every node an issue names, with credential and connection-identity fields removed (`_flagged_node_settings` in `src/builder/builder_agent.py`).
- **Jira and Confluence `domain` / `email` left out of the field guide.** They identify the Atlassian account that owns the API token, so listing them invited the model to invent values such as `acme.atlassian.net`. They are now hidden like `apiToken`, through one shared rule (`is_hidden_from_builder` in `src/builder/node_catalog.py`) that both the guide and the repair prompt use. Only these exact field names are hidden: `emailTo`, `approverEmail` and other email fields are real settings and stay in the guide.

### Changed — SQLAlchemy foundation, migration phase 0 (of phases 0–7) (2026-11-20)

- **Why:** Prisma Client Python, Composer's ORM, is archived upstream. This starts the move to SQLAlchemy 2.x + Alembic on psycopg 3 (ADR-0035).
- **What:** models for all 17 tables, mapped onto the existing schema; an empty Alembic baseline; a schema-parity test; the SQLAlchemy engine starts alongside Prisma. No behaviour change, and no route uses SQLAlchemy yet.
- **Rules from now on:** schema changes are Alembic revisions only (`prisma/` is frozen and a test enforces it). The deploy runs `alembic upgrade head` after `prisma migrate deploy`.
- **Local development:** run uvicorn with `--reload` on Windows, and set `DB_CONNECT_TIMEOUT_SECONDS=10` locally if you're far from the database (see CLAUDE.md gotchas 6–7).

### Added — Build with AI fills in nodes completely (2026-11-20)

Builder output often left nodes empty (an agent with no instructions, a guardrails node with every check off, a model that is not enabled), and an empty node does nothing at run time. The builder now checks its own work and fixes it before handing the canvas back.

- **Content checks** (`src/builder/completeness.py`, `collect_completeness_issues`): agent, mcp and jira nodes without instructions; decision nodes without an instruction; gamma-ai nodes without a prompt; guardrails with every check off; mcp nodes with no `mcpServerId` (unless the builder called `request_credential` for that node); agent or mcp nodes whose model is unset or not in the admin-enabled catalog; and `{{name}}` references that do not resolve (see "Shared variable rules" below). These checks are deliberately separate from structural validation and never block a save or a run: a half-built canvas must still save.
- **Shared variable rules:** the content check no longer has its own variable logic; it calls `find_unknown_variable_references` (`src/variable_validation.py`), the same checker publish uses. That checker now also accepts names that resolve at run time: set-state `stateKey`, transform `outputKey`, vector-db `vectorDbOutputVariable` (default `vectorDbResults`), the eval roots `variables` / `node_results`, and a data-transform node's own `itemVar` (default `item`) and `acc`. Publish validation accepts these too. Jira `extract` and single-tool MCP nodes (no LLM) are not asked for instructions or a model.
- **Prompt:** the system prompt now carries a per-node-type field guide generated from the Pydantic node models (`build_field_guide` in `src/builder/node_catalog.py`), the admin-enabled model list (`enabled_model_catalog` in `model_policy.py`), and "fill every node" rules. Credential fields (`apiToken`, `vectorDbApiKey`, ...) are left out of the guide, so the model asks for credentials instead of inventing them.
- **Repair rounds** (`src/builder/builder_agent.py`): after a build turn, structural violations plus content issues go back to the model as an "Automatic check" message, up to `MAX_REPAIR_ROUNDS = 2` times. Each repair round gets at most `REPAIR_ROUND_ITERATIONS = 4` tool iterations, and repairing stops early when a round leaves the issue list unchanged. Empty closing replies are stored as `(done)`, credential requests are deduplicated per `(kind, node_id)`, and approved patches have duplicate edges collapsed. Content issues cover only nodes the builder created or changed in that turn, so a node the user deliberately left unfinished is never touched. Anything still unfixed is shown in the chat as a "Remaining issues: ..." notice listing up to 5.
- **Duplicate edges are collapsed, not rejected:** `dedupe_edges` (`src/engine/graph_builder.py`) keeps the first edge per `(source, target, branch)`. It runs in `POST`/`PUT /workflows`, in `build_graph`, and on every builder turn (`src/builder/normalize.py`). Rejecting duplicates would be wrong because `validate_workflow_shape` runs on every autosave and before every run, so workflows that already contain duplicates would become unsaveable and unrunnable.
- **Tests:** misbehaving-model turn tests in `tests/unit/builder/test_builder_agent.py`; a weekly live check against the real default model (`tests/integration/test_builder_live.py`, `@pytest.mark.live`, run by `live-provider-smoke.yml`, not per PR); and a Playwright race test (`frontend/e2e/builder-race.spec.ts`) in CI's e2e smoke list.

### Changed — dependency refresh, minor and patch only (2026-11-20)

- **Python:** FastAPI 0.163, Pydantic 2.14, LangGraph 1.2.22, LangChain 1.5 and its provider packages, LangSmith 0.15, uvicorn 0.54 and 21 other packages (Dependabot #17), plus raised floors for uvicorn (#14) and python-jose 3.5 (#13).
- **Frontend:** 14 minor and patch updates, including React Query, react-hook-form, Base UI, Playwright and shadcn (#16).
- **Compatibility fixes:** FastAPI now nests included routers in `app.routes`, so route-listing tests read `app.openapi()` instead. Context-manager lifespans are annotated `AsyncGenerator`. A Pydantic `create_model` typing change is handled. ruff 0.17 formatting is applied.
- **Held back on purpose:** `langchain-anthropic` stays on 1.6.1 (capped `<1.7` in `pyproject.toml`) and the `anthropic` SDK on 0.125. Dependabot's 1.7.10 pulled in `anthropic` 2.x, which moves every Claude call to API version `2026-10-21`. That version rejects `temperature`, `top_p` and `top_k` with a 400, which broke guardrails in CI. Moving to the new API version is a separate decision: those calls lose `temperature=0.0` on Haiku 4.5 and the 4.6 models.
- **Not included (needs review):** Python 3.15 image (#15, outside the locked `<3.13` stack), Node 26 image (#5), zod 4 (#10), @hookform/resolvers 6 (#9), eslint 10 (#11), @types/node 26 (#8) and the GitHub Actions major-version group (#6).

### Fixed — run history and new runs failing in production after a deploy without its migration (2026-11-20)

- **Symptom:** `/runs/history` showed "Could not load history", and starting runs failed. Every `GET`/`POST /executions` returned 500 from 2026-11-19 11:30 UTC: `column workflow_executions.running_since does not exist`.
- **Cause:** the auto-deploy pipeline shipped the backend for `20261117000000_execution_attempt_timing` but never applies migrations. That step was manual, and it was missed. Prisma's client selects every schema column, so even plain list reads failed.
- **Fix:** applied the pending migration to the production database (now 20/20 applied; verified the endpoint's list query against production). `deploy-gcp.yml` now runs `prisma migrate deploy` before `gcloud run deploy`, so code can no longer reach production ahead of its schema.

### Fixed — "Build with AI" duplicate edges that reappeared after deletion (2026-11-19)

- **Lost manual edits:** the builder reads the workflow from the database and saves its result back, but canvas edits autosave on a 3-second debounce. Deleting edges and messaging the builder inside that window made it build on (and save over) the stale graph, so deleted edges came back. The panel now saves pending canvas edits before every builder request. If that save fails, the request does not run and the user is told why.
- **Duplicate edges:** `connect_nodes` added a new edge under a fresh id even when that `source → target (branch)` edge already existed. It is now idempotent. Every build turn also collapses any duplicates already stored, keeping the first, so affected workflows repair themselves on their next turn.
- **No way to remove an edge:** added a `disconnect_nodes` tool, so the builder no longer has to delete a whole node to drop one edge.

### Fixed — bounded processing attempts and durable execution lifecycle (2026-11-18)

- Active attempts default to 29 minutes (`EXECUTION_MAX_RUNTIME_SECONDS=1740`) plus a 30-second shutdown grace (`EXECUTION_SHUTDOWN_GRACE_SECONDS`, allowed 1–60 seconds). Their sum must be at most 1800 seconds and supplies both the Cloud Tasks dispatch deadline and processing lease. `ORPHANED_RUNNING_GRACE_SECONDS=120` is positive claim grace for a running attempt without a lease, measured from the new `runningSince` field. The durable thread can span months; each approval resume starts a fresh processing attempt.
- Cancellation is terminal and cooperative: the executor checks persisted state before and after each node; a running node, including its internal agent model/tool loop, may finish before stopping. Already-started external side effects may finish. Guarded completion/failure/pause writes cannot overwrite cancellation or emit losing outcome events/approval emails. Checkpoints, pending writes, variables, results, and events remain subject to retention or explicit deletion; ordinary approval resume rejects canceled executions.
- Failed attempts expose `failureCode`: `execution_timeout`, `lease_expired`, `orphaned_running`, or `execution_error`. Sweep responses use `orphaned_running` and `leases_expired`. **Removed automatic lease replay** so maintenance cannot repeat workflow side effects.
- Worker deliveries claim only unowned `queued` rows for a fresh run or unowned `running` rows for an authorized approval resume. Duplicate original tasks cannot claim an approval pause or the resume's running row, and expired ownership is left to the failure sweeper. Only expiry of Composer's own graph timeout produces `execution_timeout`; provider, preparation, and checkpoint timeouts remain `execution_error`.
- Approval expiration defaults to **disabled** (`APPROVAL_WAIT_TIMEOUT_HOURS=0`); operators may opt into a positive deployment-wide timeout. Emailed-link expiration remains separate.
- **Rollout order:** apply `20261117000000_execution_attempt_timing` before new backend code/workers/sweeps. It adds nullable `running_since` and `failure_code` without rewriting historical rows. Claims/resumes populate attempt timing; inspect legacy running rows with null timestamps separately.
- Added real-Postgres cancel/completion, cancel/failure, and cancel/approval-pause CAS races, covering both ordered winners and simultaneous contention, plus sequential pause-then-cancel behavior. **Live database validation is pending:** Task 7's configured test credentials rejected authentication, and the Task 8 integration attempt timed out during startup. Collection and offline checks do not establish passing database races; use valid credentials and the migrated schema before release.

### Added — admin-controlled model choice for "Build with AI" (2026-11-04)

- Users pick the chat model from a dropdown in the panel (remembered per browser); a single allowed model is shown as plain text. The choice is sent as `model` on `POST /builder/{id}/message`.
- Admins choose the default and the allow-list under **Admin → LLM models → Build with AI models**. Only models enabled in the catalog can be offered, so disabling one there also removes it from the chat. Stored in `deployment_settings` (`builder_model`, `builder_allowed_models`) — no migration.
- Enforced server-side: a model outside the approved set returns 400, whatever the client sends. Until an admin configures it, only the default (`anthropic/claude-sonnet-4-5`) is allowed, so cost cannot widen by accident.
- New endpoints: `GET /builder/models` (any signed-in user), `GET`/`PUT /admin/builder-models` (admin).

### Fixed / Changed — "Build with AI" orchestration and chat UX (2026-11-04)

Reported from a real session: the builder added a **second Start node** next to the default Start → End, left End disconnected, and the new nodes unreachable; the chat was plain unbounded text.

- **Orchestration is now repaired in code** (`src/builder/normalize.py`, run after every build turn): extra Start nodes are merged into the existing one (input variables carried over), a missing Start/End is created, chain heads are wired from Start, chain tails into End, and a leftover direct Start → End shortcut is dropped. Branch nodes and several sinks into one End are deliberately left for the validator to report.
- **The model now sees the canvas** (existing nodes/edges are in the system prompt) and is told to reuse Start/End, chain start → steps → end, declare inputs with `set_start_inputs` and reference them with `{{name}}` / `{{lastOutput}}`.
- **Tool errors are specific**: `create_node` / `update_node` return the Pydantic field error, the valid node types, or the node-id rule, so the model can self-correct instead of seeing "check type and fields".
- **Plan parsing tolerates code fences / surrounding prose**, so a plan wrapped in ```json still renders as a plan card.
- **Chat UI**: user / assistant message bubbles, example prompts on an empty chat, typing indicator, auto-scroll, multi-line input (Enter sends, Shift+Enter newline) with a Send button, "Added to canvas · N nodes, M connections" summaries, validation notices and failed-request messages shown inline, plan / patch cards lock after being used, wider panel (w-96).
- Frontend CI no longer fetches Google Fonts at build time (Plus Jakarta Sans is self-hosted; the fetch had failed on a runner).

### Security — system-audit remediation, P0-1 through P2-10 (2026-11-02)

Work through `docs/archive/audit-history/claude-system-audit-fix-list.md`, done on branch `audit/p0-p2-hardening` (nothing pushed: every push to `main` deploys). Each item below was re-verified against the branch before editing; three audit claims turned out wrong and are noted. Details per item follow; the P0-1 entry is the one directly below this summary.

**Final verification on the branch:** `ruff check` / `ruff format --check` clean, `pyright` strict 0 errors / 0 warnings, `pytest -m "not integration"` **1535 passed** (was 1302), overall coverage **87.4%** (was 81%) with 13 per-module floors passing, Postgres-backed integration tests **36 passed, 1 skipped** (Jira credentials) against a throwaway Postgres on the upgraded dependency set, frontend `tsc` clean / Prettier clean / Vitest **181 passed**, both Docker images built and scanned by the exact Trivy command CI uses (0 unreviewed HIGH/CRITICAL), backend container verified as uid 10001 and frontend container as uid 1001 serving requests, Playwright smoke **6/6** against a real backend + production `next start`.

- **P0-2 dependencies.** Python: `pip-audit` on the locked production set went from 164 advisories in 20 packages to 3 in 2 (`ecdsa`, `python-jose`; no upstream fix; not reachable — see `security/audit-allowlist.json`). Upgrades are capped just above each fixed version, so unrelated majors (e.g. `anthropic`) did not move; `cryptography` 46→50 and `pillow` 12→13 were the two major jumps and the suite is green on them. Frontend: Next.js **14.2.35 → 15.5.28** (14.2.35 is the last 14.x and every critical advisory is fixed only in 15.5.28+; React stays 18; Next 16 not needed), `next-auth` beta.31 → beta.32, `shadcn` moved to devDependencies, four client pages switched from a `params` prop to `useParams()`, and `images: { unoptimized: true }` so the `/_next/image` optimizer (the source of the critical RCEs; exposed by default even though the app uses no `next/image`) is gone — verified 200 before, 404 after. `npm audit --omit=dev`: 27 (4 critical) → 3 (0 critical), all reviewed and time-boxed in the allowlist (Next-bundled PostCSS 8.4.31 ×2, `zod` 3.x; the fixes need Next 16 / zod 4 and are deferred).
- **P1-3 frontend CI.** New `frontend` job (Prettier, `tsc`, Vitest, production build) and an `e2e-smoke` job (real Postgres + uvicorn + `next start` + Playwright `auth.spec.ts` + `security-headers.spec.ts`). The 102-file formatting drift was fixed in its own mechanical commit; `package-lock.json` and Playwright output are now excluded from Prettier. Two stale selectors in `e2e/auth.spec.ts` (an `h2` that is now an `h3`; a duplicated "Sign out" button) were fixed — the UI files were untouched on this branch.
- **P1-4 scanning.** New CI jobs: `dependency-audit` (`pip-audit` + `npm audit` through `src/security/dependency_audit.py`: unreviewed advisories fail; allowlist entries need owner, rationale, surface and an expiry ≤ 365 days; expired entries fail again), `secret-scan` (gitleaks over full history, pinned by digest; 646 commits clean with a narrow allowlist of reviewed placeholder strings in `.gitleaks.toml`), `container-scan` (both images built, Trivy pinned by digest, fixable HIGH/CRITICAL fail, exceptions in `.trivyignore.yaml` with `expired_at`). Reports are kept as artifacts. The gate is proven by tests with deliberately vulnerable fixtures, and by running it on the pre-upgrade reports (it fails: 18 and 47 unreviewed) and the post-upgrade ones (it passes).
- **P1-5 supply chain.** Every GitHub Action pinned to a commit SHA (version in a comment); base images and the uv binary pinned by multi-arch digest (uv `latest` → 0.8.15); `.github/dependabot.yml` proposes SHA/digest/lockfile bumps as reviewed PRs; pushed images carry BuildKit SBOM + SLSA provenance attestations (`docker buildx imagetools inspect <image> --format '{{ json .SBOM }}'`).
- **P1-6 containers and proxy trust.** *Audit claim corrected:* the frontend image **already** ran as non-root (`USER nextjs`); only the backend did not. Backend now runs as uid 10001 with `/app` read-only to it. The frontend runtime stage now also patches Alpine packages at build time (the digest pin froze vulnerable OpenSSL) and removes npm/corepack/yarn, which the runtime never uses and which carried the image's other scanner findings. **Forwarded headers:** `--forwarded-allow-ips '*'` made uvicorn take the *leftmost* `X-Forwarded-For` entry — whatever the caller sent — so the login / registration / approval-email rate limiters could be bypassed by rotating that header. Replaced with `TrustedProxyHeadersMiddleware` (`src/security/proxy_headers.py`), which trusts only the proxy-appended entry counted from the right (`TRUSTED_PROXY_HOPS`, default 1: production is a Cloud Run domain mapping with no load balancer in front), ignores non-IP values and short headers, and restores `https` from `X-Forwarded-Proto`; uvicorn runs with `--no-proxy-headers`.
- **P1-7 browser headers.** Enforced: `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` (camera/mic/geolocation/payment/usb denied; nothing uses them), HSTS (production only). The full CSP ships as **Report-Only** because the Google Drive Picker's exact origins cannot be discovered blind; promote it after watching real traffic. Unit-tested (builder) and asserted over HTTP on `/`, `/login` and `/designer` against a production build.
- **P2-8 coverage.** 165 new behavioral tests (authorization failures, upstream timeouts / malformed responses, secret redaction, partial-batch failures, idempotency, migration dry-run / per-row failure isolation / token re-encryption). Per-module floors in `coverage-floors.json`, enforced by `tests/coverage_floors.py` right after the unit tests so an 87% aggregate can no longer hide a critical module. *Audit claim corrected:* `src/mcp/resolver.py` was already at 100%, not 62%. **Bugs found by the new tests and fixed in Composer:** (1) Qdrant's UUID namespace literal had 14 hex digits in its last group, so *every* `qdrant.upsert` with a non-empty batch raised `ValueError` — Qdrant ingestion could never have worked (same malformed-literal bug as the Weaviate fix below); (2) Milvus/Zilliz report failures as HTTP 200 with a non-zero `code`, which upsert ignored and reported as success — silent data loss — and query returned `[]`; both now raise `VectorDbProviderError`; (3) the OAB→Composer migration runner only discovered a missing `OAB_MCP_OAUTH_ENCRYPTION_KEY` *after* writing workflows/executions/servers, leaving a half-applied one-way migration — it now fails fast before any write. Each has a regression test written first and watched fail.
- **P2-9 integration vs live.** *Audit claim corrected:* CI already ran the Postgres-backed integration tests. The real gap was that it also ran credentialed live-provider tests on every push. Those are now marked `live`; PR CI runs `integration and not live` (37 tests), and `.github/workflows/live-provider-smoke.yml` runs the 12 live tests weekly and on demand with a 20-minute cap, lists every skip with its reason, and fails if nothing passed. The Highspot test is explicitly quarantined with an owner and a 2027-01-31 review date.
- **P2-10 deprecations.** `class Config` → `ConfigDict` and the deprecated 422/413 status aliases replaced; pytest now turns application-owned `DeprecationWarning` and `PydanticDeprecatedSince20` into errors (third-party warnings unaffected; proven by re-introducing one alias and watching the suite fail).

**Not verified — check these after the first push / deploy:**
- None of the new GitHub Actions jobs has run on GitHub-hosted runners; each step was reproduced locally (Postgres in Docker, real builds, the same Trivy / gitleaks / pip-audit / npm-audit commands), but runner differences (Python 3.12 vs the local 3.11, apt-installed Playwright dependencies, Trivy DB download) can still surface.
- `TRUSTED_PROXY_HOPS=1` rests on Cloud Run's documented behavior and the domain-mapping topology; after deploying, confirm that `request.client.host` in a rate-limited route is the real client address and that two different clients are not collapsing into one rate-limit bucket.
- The full Playwright suite beyond the 6-test smoke set, authenticated sessions through the Next 15 middleware, and the report-only CSP in a real browser (Drive Picker most likely to report violations) were not exercised.
- SBOM/provenance attestations on pushed images and Cloud Run's handling of them were not exercised (BuildKit already attached provenance by default, so the mechanism is not new).
- Node 20 is past end-of-life upstream; the images stay on `node:20-alpine` (the major was out of scope) and should move to a supported LTS. *(Resolved 2026-11-28: the frontend image runs on `node:22-alpine` (PR #58); the backend image no longer contains Node.js since phase 6.)*

### Security — `/internal/*` authentication now fails closed (audit P0-1, 2026-11-02)

Finding 1 of `docs/archive/audit-history/claude-system-audit-fix-list.md`. `_verify_internal_oidc` (`src/api/internal.py`) returned without authenticating whenever `CLOUD_TASKS_SERVICE_ACCOUNT` was empty, in **any** environment — so a production deployment whose service-account variable was missing or cleared exposed `/internal/claim-and-run`, `/internal/sweep` and `/internal/poll-file-triggers` (claim/run executions, run maintenance, poll Drive) to unauthenticated callers. The deploy workflow compounded it: an unset repo variable resolved to an empty string and was written over the live Cloud Run value on every push, documented as a "safe default". Production was not exposed at the time of the audit (the variable is set on `composer-backend` and in the repo), but nothing prevented it.

- **Runtime:** the no-auth path is allowed only when `ENVIRONMENT == "development"`; any other value (production, staging, a typo, empty) with no service account now returns 401 and logs an error. Valid-token, wrong-email, invalid-token and missing-header behavior is unchanged.
- **Startup:** `validate_production_config` (`src/config_validation.py`) refuses to boot production without `CLOUD_TASKS_SERVICE_ACCOUNT`.
- **Deploy:** `.github/workflows/deploy-gcp.yml` gains a preflight step before the build/deploy, and the env-var step itself, that fail when `vars.CLOUD_TASKS_SERVICE_ACCOUNT` is empty, so a deploy can no longer blank the live value. The variable is now documented as **required**, not optional.

Regression tests (`tests/unit/api/test_internal_fail_closed.py`, plus a case in `tests/unit/test_config_validation.py`): every `/internal/*` route returns 401 for production/staging/`prod`/empty environments with no service account, including when a junk `Authorization` header is sent; wrong-audience tokens are rejected and the audience handed to Google's verifier is derived from the request path; explicit development still skips the check. Written first and watched fail — the unauthenticated `POST /internal/sweep` in production ran the sweeps and returned 200. The shared `_settings()` fixture in `test_config_validation.py` now sets the service account, as a valid production config requires it.

**Operational note:** any non-development deployment that previously relied on the empty-variable bypass (e.g. a staging Cloud Run service) must now set `CLOUD_TASKS_SERVICE_ACCOUNT` or it will fail to start (production) / reject internal calls (other environments).

### Fixed — Neon compute never suspended: scheduler + in-process sweeper kept it awake 24/7 (2026-10-18)

Production hit Neon's monthly compute allowance (2026-10-17, "Limit reached" banner) with a flat, always-active compute graph and near-zero CPU — i.e. nothing doing real work, just something holding the endpoint open. Root cause: two Cloud Scheduler jobs on `composer-497608` each fired every 5 minutes (`composer-sweep` → `/internal/sweep`, `composer-poll-file-triggers` → `/internal/poll-file-triggers`), and both query the DB. Neon suspends compute after 5 idle minutes, so a query every 5 minutes means it never suspends. The in-process sweeper (`EXECUTION_SWEEPER_INTERVAL_SECONDS=300` on `composer-backend`) duplicated the scheduler's sweep and queried on the same cadence.

**Production changes (GCP only — no code change, no rebuild; new Cloud Run revision `composer-backend-00256-9g8`):**

- `composer-sweep`: `*/5` → `*/30 * * * *`. The stuck-execution threshold is 15 minutes, so a stuck run is still marked failed within 15–45 minutes of sticking.
- `composer-poll-file-triggers`: `*/5` → `*/15 * * * *`. Drive file-trigger latency is now up to 15 minutes. The sweep ticks (:00/:30) coincide with poll ticks, so both share one wake-up.
- `EXECUTION_SWEEPER_INTERVAL_SECONDS=300` → `0` on `composer-backend`, disabling the in-process sweeper (the scheduler endpoint is the replacement, per Task 11 of the durable-execution plan).

**These cadences live only in GCP, not in the repo — re-apply them if the scheduler jobs are ever recreated or the service is redeployed from scratch** (the deploy workflow's `--update-env-vars` calls don't touch the sweeper interval, so day-to-day pushes preserve it). Compute still wakes briefly at each tick; expect gaps in the Neon "active time" graph, not zero usage.

**Follow-on outage (2026-10-27):** with the allowance exhausted, a fresh Cloud Run instance could not connect at startup (`prisma.engine.errors.EngineConnectionError: Could not connect to the query engine` from `_connect_with_retry`), exited with code 3, and logins failed. Not caused by the changes above; resolved once the DB was reachable again (confirmed `/health` 200 and login working 2026-11-02).

**Still open, unrelated:** `/internal/poll-file-triggers` logs `TokenRefreshError: Google token refresh failed (HTTP 400)` on every run (`src/integrations/google_drive/oauth.py`), most likely a revoked/expired Drive authorization needing re-auth. Drive file triggers do not fire until that connection is re-authorized.

### Chore — pyright strict-mode warning cleanup, project-wide: 552 → 0 (2026-09-23)

A full-project `pyright src tests` audit (the exact command CI runs) found 552 strict-mode warnings split across 43 test files (147) and 46 production `src/` files (405) — dominated by `Any`/untyped JSON payloads (Prisma `Json` columns, raw HTTP responses, third-party SDK returns) cascading `Unknown` types through downstream `.get()`/iteration/argument-passing once pyright loses the concrete type. Scoped as: fix the mechanical, low-risk test-file warnings first; treat production files as a separate pass given the higher blast radius. Four commits, all type-annotation-only — no behavior change intended anywhere:

- `cc7923d` — added `asyncpg-stubs` (matches pinned `asyncpg==0.31.0` exactly) as a dev dependency, eliminating the zero-stubs cascade through every `asyncpg.Connection` call site; removed 3 now-redundant `cast("asyncpg.Connection", ...)` calls this made unnecessary (2 in `src/`, 1 in `tests/_rate_limit_reset.py`).
- `dfbced5` — fixed all remaining warnings in the 42 other test files (143 → 0): bare lambdas in `monkeypatch.setattr(...)` converted to named functions with typed signatures; `pytest.approx(...)` (ships no stubs) given a narrow inline ignore; Prisma/`Any`-cascade values given explicit `cast()`/annotations at first use; a couple of genuinely stub-less third-party calls (LangGraph `.ainvoke()`, LangChain's `@tool` decorator, `xhtml2pdf`) given narrow ignores as last resort.
- `0cf784c` — vectordb-provider batch: all 7 files (Chroma/Qdrant/Pinecone/Weaviate/Milvus + `embedding.py` + `providers/base.py`), 130 → 0 warnings, entirely via `cast()`/annotations at the SDK-response boundary — no ignores needed.
- `7fb853a` — final batch: the remaining 37 production files (API routes, engine, executors, MCP client/OAuth, tools, variable substitution/validation), 266 → 0 warnings. Same `cast()`-after-`isinstance()` treatment applied identically to all four secret-redaction helpers in `src/api/workflows.py` and to the OAuth token/scope handling in `src/mcp/oauth.py` — both security-sensitive, both diff-reviewed to confirm zero logic change, annotations only. Remaining warnings that were genuine third-party stub gaps (not our code) fell back to narrow `# pyright: ignore[...]`: `langgraph.graph`, `xhtml2pdf`, `google-auth`, `google-cloud-tasks`, and several LangChain `bind_tools`/`ainvoke`/`.content` call sites.

`pyright src tests` now reports **0 errors, 0 warnings project-wide**. Full offline suite (`pytest tests -m "not integration"`) stayed at the same 1300 passed / 49 deselected throughout all four commits — independently re-run and confirmed after each batch, not just taken on the implementing agent's word.

### Fixed — Weaviate upsert reported wrong ids on partial batch failure, and crashed unconditionally (2026-09-23)

Follow-up to the pyright cleanup above, which surfaced this while adding type annotations to `src/vectordb/providers/weaviate.py` — a file with zero upsert tests before now (only `query` was tested), so neither bug had ever been caught:

1. `upsert()`'s `UpsertResult` sliced `out_ids[:successful]` on partial batch failure — the *first* N ids by position, not the ids of the objects that actually succeeded. Weaviate's batch endpoint returns one result per submitted object in request order, each with its own success/failure status; a failure anywhere but the tail silently returned wrong/missing ids. Fixed by matching each result to its object by position and collecting only the ids whose result had no errors.
2. The stable namespace UUID literal (`_NS = uuid.UUID("00000000-0000-0000-0000-00636f6d706f73")`) was malformed — 14 hex digits in the last segment instead of 12 — which made every single call to `upsert()` raise `ValueError` before it ever reached the batch request. Fixed to the valid 32-hex-digit form.

Regression tests added: `test_weaviate_upsert_all_success` and `test_weaviate_upsert_partial_failure_matches_ids_by_position` (the latter reproduces the exact non-tail-failure scenario — middle object fails, asserts the surviving ids are correctly `["doc-a", "doc-c"]`, not the `["doc-a", "doc-b"]` the old slice-by-count logic would have returned).

### Added — Decision node + TypeSafe Jev provider (2026-09-22)

A new `decision` node type: branches a workflow on a judgment call instead of a deterministic formula — the LLM/judgment-provider counterpart to `if-else`'s `simpleeval` condition. Two modes: **binary** (`true`/`false` handles) and **choice** (one handle per configured option, no condition string to write). Built as a `JudgmentProvider` abstraction (`src/llm/judgment.py`, mirroring `src/executors/base.py`'s `Executor`/`register_executor` pattern one layer down) with two implementations: `LLMJudgmentProvider` (wraps the existing `build_chat_model`/`structured_invoke` stack) and `TypeSafeJudgmentProvider` (raw `httpx` against TypeSafe's `jev` model's `/v1/systemone` API — no LangChain, since Jev isn't a chat model).

**Hard isolation boundary, by design**: TypeSafe is reachable only from the `decision` node, never from any other node's `model` field or the shared `build_chat_model` dispatcher — enforced by omission (no `"typesafe"` branch in `src/llm/providers.py`, no `"typesafe"` entry in any other panel's `PROVIDER_OPTIONS`) and locked by a permanent regression test (`tests/unit/llm/test_providers_isolation.py`). TypeSafe otherwise gets full admin-catalog parity with the four existing LLM providers — key CRUD, test-connection probe, per-model verify probe, and both admin frontend pages — since none of that grants execution-path reachability by itself.

`DecisionNode`/`DecisionNodeData` (`src/engine/workflow.py`), `DecisionExecutor` (`src/executors/decision.py`), routing via `_route_decision` in `src/engine/graph_builder.py` (choice mode required generalizing the existing fixed `{true,false}`/`{body,exit}`/`{approved,rejected}` branch-key machinery to a dynamic per-node set), full Designer UI (palette entry, dynamic per-option branching handles on the canvas, a configuration panel with mode/provider toggles, an examples/options list editor), and Template 21 (`scripts/seed_templates.py`) as the reference workflow.

Built via a 15-task TDD plan (`docs/superpowers/plans/2026-09-22-decision-node.md`, spec at `docs/superpowers/specs/2026-09-22-decision-node-design.md`), each task independently reviewed; final whole-branch review clean, zero Critical/Important findings. Backend +42 tests (1256 → 1298), frontend +9 (164 → 173), full e2e smoke test (`frontend/e2e/decision-node.spec.ts`) run twice green against live servers — not a mocked skeleton. No DB migration anywhere in the feature (`Workflow.nodes`/`edges` are `Json` columns; provider columns are free strings, not enums).

One real, pre-existing bug surfaced along the way, confirmed out of scope for this feature and not fixed here: React Flow's click-to-connect reliably fails when the source is a *labeled* branch handle, reproduced on both the new `decision` node and the existing `if-else` node — a general `BranchingNode` interaction issue, not something this feature introduced. The e2e test works around it with a direct mouse drag (`locator.dragTo()`) rather than click-to-connect.

### Fixed — TypeSafe judgment calls 422'd with no explicit model set (2026-09-23)

User-reported, caught testing the just-shipped feature above: clicking "Test connection" on a saved TypeSafe key returned `HTTP 422: {"detail":[{"type":"missing","loc":["body","model"] ...}]}`. Root cause: TypeSafe's live `/v1/systemone` rejects a request with no `model` field outright — the docs' claim that it defaults to `jev-latest` server-side turned out to be a client-side-only default in TypeSafe's own Python SDK, not something the raw HTTP API does. `TypeSafeJudgmentProvider.decide_binary`/`decide_choice` (`src/llm/judgment.py`) only sent `model` when a `decision` node explicitly configured one, so **every** node using the TypeSafe provider without an explicit model was failing 100% of the time in production, not just the admin test probe that happened to surface it first.

Both methods now always send `model or "jev-latest"` (`_DEFAULT_TYPESAFE_MODEL`); same fix applied to the admin key-test probe (`src/api/admin_llm_keys_test.py`), which had the identical gap. `_verify_typesafe` was already unaffected — it always operates on a specific `model_id`. Regression tests added reproducing the exact failure (missing-field body → `model` defaults correctly).

### Fixed — Admin Add-Model empty-state message misleading for TypeSafe (2026-09-23)

User-reported, same testing session: selecting "TypeSafe (Jev)" in the Add-Model dialog with no rows yet configured showed *"No new typesafe models to add — everything the provider exposes is already in the table"* — accurate for a provider with a live catalog (Anthropic, OpenAI, etc.) fully covered by existing rows, actively misleading for TypeSafe, which has no live discovery at all and had nothing in the table yet. `frontend/app/admin/llm-models/page.tsx` gains a frontend-only `DB_ONLY_PROVIDERS` mirror of the backend's `_DB_ONLY_PROVIDERS` (`src/api/llm_models_live.py`) purely to word this one message correctly — the backend already enforced the real DB-only-fallback behavior regardless.

### Fixed — CI's full-project pyright scan caught 7 errors a scoped check missed (2026-09-23)

`tests/unit/engine/test_workflow_decision.py` (Task 1 of the Decision node plan, above) passed every pyright check run *during* that plan's task-by-task review — but those were all narrow, 1-2-file invocations (e.g. `pyright src/engine/workflow.py tests/unit/engine/test_workflow_decision.py`). The push that shipped Template 21 (above) triggered CI's actual check, `pyright src tests` over the whole project, which failed with 7 real errors in that same file: two untyped `**data_overrides` kwargs and three unguarded reads of `Optional` fields (`data.options`, `data.examples`) with no narrowing `assert`. Fixed directly on `main`. Process note for future verification: a scoped pyright pair is not a substitute for the exact command CI runs — confirmed separately that the GCP Cloud Run deploy workflow does **not** gate on CI passing (it ran and succeeded on the broken commit independently), so a red CI silently doesn't block production either; worth revisiting as a CI/CD hygiene gap, not fixed here.

### Added — Test-only hard-delete for Playwright e2e accounts (2026-07-21)

User-reported (again): Playwright test users/workflows left behind in the shared dev Neon database. Investigation found the root cause: `frontend/e2e/fixtures/test-user.ts`'s `createTestUser()` registers a fresh `pw-*@example.com` account via `POST /auth/register` for every e2e run, but nothing ever deleted it afterward — none of the five specs using it (`date-field`, `designer`, `admin`, `end-user`, `auth`) or the sixth spec with its own inline registration (`external-invoke`) had teardown. There was also no way to fix this after the fact: `DELETE /admin/users/{id}` (`src/api/admin_users.py`) is a deliberate soft-delete that preserves workflows for audit trail, by design, for real users. 21 accounts (and 14 owned workflows, cascading to their executions/approvals) had accumulated between 2026-07-10 and 2026-07-20 before this was caught; cleaned up by hand via a one-off DB script.

Adds `DELETE /internal/test-users/me` (`src/api/test_cleanup.py`), a narrowly-scoped self-service hard-delete: registered only when `settings.environment != "production"` (never reachable in prod, checked both at router-inclusion time in `src/main.py` and again inside the handler), authenticated via the normal `get_current_user_id` dependency so a caller can only ever delete the account whose own token they hold (no target-user-id parameter), and additionally gated on the calling account's email matching the exact `pw-<token>@example.com` shape the e2e fixtures generate — even a real developer's dev-mode session can't be deleted through it. `frontend/e2e/fixtures/test-user.ts` now tracks every user `createTestUser()` registers and exposes `cleanupTestUsers()`; all six specs call it from a `test.afterEach`. `external-invoke.spec.ts` also switched from its own inline `/auth/register` call to the shared fixture, removing the duplication.

6 new backend unit tests (`tests/unit/api/test_test_cleanup.py`) covering the happy path, the email-pattern guard, missing-user 404, the production kill-switch, the auth requirement, and that the route can never target another account. Full ruff + pyright (strict) + `tsc --noEmit` + eslint + prettier clean.

### Added — Calendar pickers for Start-node `date`/`datetime` field types (2026-07-20)

Start-node input fields (e.g. `report_date`, `extract_timestamp` in a customer's Jira weekly delivery tracking workflow) previously only had `text`/`number`/`boolean`/`json`/`document` types, forcing end-users to type dates by hand. Adds `date` and `datetime` as two new field types, each rendering a calendar picker instead of a plain text box, everywhere a Start field's value is entered.

`StartInputVariable.type` (`src/engine/workflow.py`) needed no change — it's already a free-form string, so `date`/`datetime` are new accepted values, purely a frontend rendering hint; submitted execution values stay plain ISO-8601 text (`YYYY-MM-DD` / `YYYY-MM-DDTHH:mm:ss`) exactly like a `text` field. New frontend primitives: `components/ui/calendar.tsx` (a hand-rolled month-grid — no `react-day-picker`/`date-fns` dependency, since the repo's shadcn-derived UI kit is built on Base UI, not Radix) and `components/ui/popover.tsx` (the repo's first Popover, wrapping `@base-ui/react/popover`, mirroring `dropdown-menu.tsx`'s composition pattern). `components/composer/date-field.tsx` composes these into `DatePickerButton`/`DateTimePickerButton` (controlled widgets) and `DatePickerInput`/`DateTimePickerInput` (react-hook-form wrappers matching `DocumentField`'s register/setValue convention), wired into all three Start-field editing surfaces: the Designer panel's default-value editor, the production run form, and the "Run draft" dialog.

Full TDD; unit tests for the date-formatting helpers, the `Calendar` primitive, the composed picker widgets, and each of the three wiring sites; Playwright e2e test drives the real calendar popover against live servers (the one interaction jsdom couldn't reliably cover — see `native-select.tsx`'s comment on why `Select` was replaced with a native `<select>` for the same reason).

### Added — `download-pdf` node, `file-write` gains an `html` format (2026-07-20)

A new `download-pdf` node type: renders HTML or Markdown content directly to a PDF and writes it via a storage provider (`local` or `google-drive`) — broken out from `file-write` as its own node rather than another format option on that one, since PDF rendering needs an explicit input-format choice (`inputFormat: html | markdown`) up front. Shares `file-write`'s SSRF-blocking PDF-rendering guarantee (`src/conversion/_pdf_security.py`) rather than a second copy, since that's the security-critical piece where drift would matter; destination/filename validation is intentionally duplicated locally (small, ~10 lines) to keep the two node types' modules decoupled. Google Drive write support resolves an OAuth access token at execution time via the same `get_current_db()`/`get_valid_drive_access_token()` mechanism `mcp.py` and the Drive file-trigger polling endpoint already use — no new plumbing, no token ever transits through the client.

`file-write`'s `format` field also gained `html` (alongside existing `md`/`docx`/`pdf`) — written through as-is like `md`, no Markdown parsing.

`DownloadPdfNodeData`/`DownloadPdfNode` (`src/engine/workflow.py`), `DownloadPdfExecutor` (`src/executors/download_pdf.py`), Designer property panel, wired through the executor registry, graph builder, tools palette, node visuals, and canvas type registry.

This entry was written retroactively (2026-07-21), alongside the equivalent fix for the Confluence node below — both features shipped with no CHANGELOG entry and no designer-guide.md node-reference coverage, caught during a full documentation audit. Both gaps are now closed (see `docs/designer-guide.md`'s `download-pdf` and `file-write` sections; node count corrected from the stale "23" to 24). No ADR was written for this feature either — see the note on the Confluence entry below for why one wasn't fabricated retroactively.

### Added — Confluence node (2026-07-19)

A new `confluence` node type, sibling to `jira`: deterministic (no LLM) Confluence Cloud page operations — create/update a page, get a page, get/set a page content-property — via REST API v1. Same per-node, per-workflow credential model as `jira` (domain/email/API token entered directly on the node, no shared MCP registration or admin-managed key), and the same encrypt-at-rest + redact-on-read pattern for the API token, though implemented via the newer generic `encrypt_marked`/`decrypt_marked` primitives (`src/security/encryption.py`, added for the 2026-07-13 credential-disclosure fix) rather than Jira's older bespoke helpers.

`ConfluenceNodeData`/`ConfluenceNode` (`src/engine/workflow.py`), `ConfluenceExecutor` (`src/executors/confluence.py`), Designer property panel (`frontend/components/composer/canvas/node-panels/confluence.tsx`), wired through the executor registry, graph builder, property panel, node visuals, and canvas type registry. `propertyValue` (used by `get_property`/`set_property`) is typed `Any` on the backend, so the panel round-trips it as parsed JSON in local component state rather than a raw string bind (the `arcade.tsx` stringify/parse pattern).

This entry was written retroactively (2026-07-21) — the feature shipped 2026-07-19 (`feature/confluence-node` branch, merged `dcfa0e6`) with no CHANGELOG entry and no designer-guide.md node-reference section, caught during a full documentation audit. Both gaps are now closed; see `docs/designer-guide.md`'s `confluence` section (node count corrected from the stale "22" to 23) and `docs/superpowers/plans/2026-07-19-confluence-node.md` for the full task-by-task implementation record. No ADR was written for this feature (unlike the comparable `jira`/file-storage/approval-email additions, each of which got one) — flagging that gap rather than fabricating retroactive design rationale for one now.

### Fixed — Agent node's Provider dropdown showed empty for already-configured nodes (2026-07-18)

User-reported: "I did not select a provider and yet it worked." Traced to `AgentNodeData` (`src/engine/workflow.py`) having no `provider` field at all — only a combined `model` string (e.g. `"anthropic/claude-haiku-4-5-20251001"`) that the executor (`src/executors/agent.py`) reads directly. The frontend's Provider dropdown (`agent.tsx`) is a UI-only convenience for filtering the Model dropdown, initialized from `data.provider` alone. Every seeded template (`scripts/seed_templates.py`) pre-populates `model` but never `provider`, so opening an already-configured Agent node showed a misleading blank "Select provider" placeholder — the node was fully valid and ran correctly (the backend never reads `provider`), but the UI looked unconfigured.

`agent.tsx` now derives its initial provider from the stored `model` string's `"<provider>/<modelId>"` prefix (`providerFromModel()`) whenever `data.provider` itself is unset, so opening a template-seeded or previously-saved node shows the correct Provider *and* Model selected instead of appearing empty. An explicitly-stored `provider` (only ever written by the dropdown's own `onChange`) still takes precedence. 4 new unit tests added.

### Added — Visible Processed/Error folder moves for the Google Drive file-trigger (2026-07-18)

Follow-up to the Google Drive OAuth file-trigger feature (below). A user reported that, unlike the local provider (which visibly moves files into `destPath`/`errorPath`), successfully-processed Drive files stayed put in the watched folder with no visible sign they'd been handled — the `appProperties` claim marker (§C of the design doc) is invisible in the Drive UI. Verified the underlying claim/never-reprocess mechanism was working correctly (direct Drive API check confirmed the marker was being set); the gap was purely a lack of user-visible feedback.

`FileTriggerNodeData` gains two new optional fields, `driveProcessedFolderId`/`driveErrorFolderId`, mirroring the local provider's `destPath`/`errorPath` semantics as Drive folder IDs. `GoogleDriveProvider.__init__` accepts them as keyword-only `processed_folder_id`/`error_folder_id`; `move_file()` still sets the `appProperties` marker first (unchanged, still the permanent claim mechanism), then — only if the matching folder ID is configured — additionally relocates the file there via `GET .../parents` + `PATCH ...addParents/removeParents`. Both fields are optional and independent; leaving either unset preserves the original marker-only behavior for existing node configs. `POST /internal/poll-file-triggers` now reads both fields off the node and passes them into the provider constructor. Frontend's `GoogleDriveConnect` gains two more Picker-backed folder selectors ("Processed folder", "Error folder") alongside the existing watch-folder picker.

Full TDD; `GoogleDriveProvider` unit tests, `FileTriggerNodeData` model tests, `poll_file_triggers` wiring test, and frontend component tests all added/passing.

### Fixed — Local dev/CI no longer requires real Cloud Tasks infra to run a workflow (2026-07-16)

Root cause of `500: Execution ... could not be enqueued for processing` / `400 service_account_email must be set`: ADR-0033's Cloud Tasks migration (previous entry) made `enqueue_execution()` unconditionally build a real Cloud Tasks task with an OIDC token, even when `CLOUD_TASKS_SERVICE_ACCOUNT`/`GCP_PROJECT_ID` aren't configured — true for any machine where the GCP infra (`scripts/gcp-bootstrap.ps1`) hasn't been provisioned, which was deliberately deferred (deploy paused pending go-ahead). Every execution/resume path (`POST /executions`, resume, external-invoke, approval-email confirm, lease-expiry re-enqueue) hit this with no fallback — unlike `_verify_internal_oidc` (src/api/internal.py), which already no-ops in this exact state (ADR-0015 pattern), `enqueue_execution` had no equivalent.

Factored the claim-and-run logic out of the `claim_and_run` HTTP handler into a standalone `claim_and_run_execution()` (src/api/internal.py) callable without a `Request`. `enqueue_execution()` (src/execution/cloud_tasks.py) now dispatches it in-process via `asyncio.create_task` (fire-and-forget, matching Cloud Tasks' own async-return semantics) whenever `CLOUD_TASKS_SERVICE_ACCOUNT` is unset, instead of attempting a real Cloud Tasks RPC. Production behavior (real GCP infra configured) is unchanged. Full TDD; all 5 production call sites and their test doubles updated; 1104 unit tests passing, full-repo ruff + pyright (strict) clean.

### Added — Google Drive OAuth file-trigger (server-side polling, no local agent) (2026-07-16)

Implements the design in `docs/archive/phase-history/specs/2026-07-15-google-drive-oauth-file-trigger-design.md`: a `file-trigger` node can now point at a Google Drive folder instead of a local one. New `CloudStorageConnection` model stores per-user OAuth tokens (mirrors `McpOAuthToken`'s encryption pattern); `src/integrations/google_drive/oauth.py` handles the OAuth dance via direct `httpx` calls (no SDK); `GoogleDriveProvider` implements the existing `FileStorageProvider` ABC, using a Drive `appProperties` marker as its claim mechanism instead of local's move-to-folder. `POST /internal/poll-file-triggers` — a fifth sibling to ADR-0033's `claim-and-run`/`sweep`, same OIDC auth — is the Cloud-Scheduler-triggered poll loop; a flat 5-minute cadence applies to all Drive triggers (per-node `pollIntervalSeconds` stays meaningful for the local/CLI case only). Frontend gains a "Connect Google Drive" + Google Picker folder-select flow in the `file-trigger` node's property panel. No new dependencies — OAuth and Drive API calls go through `httpx`, already a dependency, consistent with the MCP integration's manual-HTTP-over-SDK precedent.

Deliberately out of scope for this pass (see design doc's Non-goals): shared/service-account connections, Dropbox/OneDrive/S3 providers, native Google Docs export, Drive Changes API cursoring, per-node custom poll cadence for cloud triggers.

### Added — Example 20 template: File Watch to Summarize and Email (2026-07-15)

New reference template (`scripts/seed_templates.py`, `template-20-file-watch-summarizer`): `file-trigger` (visual-only) → Start → Agent (summarize) → Email → End. Demonstrates the `file-trigger` node alongside the existing `composer watch` CLI (`src/cli/watch.py`), which remains the only supported watcher today — it's a local process that has to run on whatever machine can see the folder, since the hosted backend has no visibility into a user's local disk (confirmed against `docs/archive/phase-history/specs/2026-07-11-file-storage-provider-framework-design.md` §B, which explicitly scopes it as "a long-lived local process on the operator's machine"). A server-side, OAuth-connected cloud-storage watcher (Drive/Dropbox/S3, polled via a Cloud-Scheduler-triggered endpoint following the `POST /internal/sweep` pattern from ADR-0033) is planned separately — this template is unaffected either way, since the workflow only consumes `file_content` regardless of which watcher produced it. No executor or schema changes; template-only addition, structurally validated against `Workflow`/`validate_workflow_shape`.

### Added — Durable execution via Cloud Tasks, Postgres-backed events + rate limits (2026-07-15)

Resolved P1-2 and P1-4 from `docs/deferred-backlog.md`. Root cause: Composer's execution model (`BackgroundTasks.add_task()`, bare `asyncio.create_task()`) and cross-cutting infrastructure (in-process event bus, in-memory rate limiter) were process-local, correct only for a single, continuously-running backend instance — verified against the live deploy config (`scripts/gcp-bootstrap.ps1`, `--min-instances=0`) that the execution risk was active today, not theoretical: Cloud Run can scale an instance to zero mid-flight the moment its HTTP response is sent, regardless of whether a detached background task is still running.

`POST /executions` now creates a `status='queued'` row and enqueues a Google Cloud Tasks task instead of a background task; Cloud Tasks delivers an OIDC-authenticated HTTP push to a new `POST /internal/claim-and-run`, which claims the row via `SELECT ... FOR UPDATE SKIP LOCKED` (the pattern validated in ADR-0031) before running it — because it's a real inbound request, Cloud Run keeps the instance alive for the execution's full duration. Approval resume and external-invoke route through the same mechanism. A lease/heartbeat on `WorkflowExecution` plus a new Cloud-Scheduler-triggered `POST /internal/sweep` (not an in-process loop) recovers executions whose worker died mid-run, letting `--no-cpu-throttling` be dropped from the Cloud Run deploy — the actual dominant cost driver uncovered mid-implementation (see ADR-0033's 2026-07-14 addendum).

Events moved from an in-process `ExecutionEventBus` to a durable, sequence-numbered `execution_events` table plus Postgres `LISTEN/NOTIFY` as a low-latency (non-durable) wake-up signal; `GET /executions/{id}/ws` replays from a reconnect cursor before subscribing live, closing the missed-event and no-cross-instance-visibility gaps the old bus had. Rate limiting moved from an in-memory token bucket to a Postgres-backed atomic bucket table, correct across Cloud Run's multiple instances.

Real-Postgres integration testing caught two genuine production bugs invisible to any mocked-DB unit test. First: the claim-and-run lease `UPDATE` sent a Python `datetime` as `text`, rejected by the `timestamp without time zone` column — fixed with an explicit `timestamptz` cast. Second, found during a final holistic review of the whole branch rather than any single task: `resume_execution` and the emailed-approval confirm endpoint flipped a paused execution back to `running` and enqueued a fresh Cloud Task without clearing the stale lease left over from the *original* claim — since that lease often hadn't expired yet, the fresh claim attempt silently found nothing to claim (`already_claimed`), and the resume stalled until `sweep_expired_leases` eventually noticed, up to an hour later. Both fixes are proven end-to-end against real Postgres, not just asserted against mocks; see ADR-0033's completion addendum for details.

Full TDD across all 16 tasks, 39 commits, 1101 tests passing. See ADR-0033 in `docs/decisions.md` for the complete design record (options considered, the cost-driven sweeper redesign, and the completion summary) and `docs/architecture.md`'s new "Durable execution, events, and rate limits" section for the resulting flow.

### Security — Close credential-disclosure gap for vector-DB/HTTP/MCP fields (2026-07-13)

Resolved the second item from `docs/deferred-backlog.md` (P0-5), split per user decision into "patch the live disclosure gap now, defer the full Credential/Connection model." Verified against the code (not just the audit) that `GET /workflows`, `/workflows/search`, `/workflows/{id}`, and `GET /mcp-servers` all returned vector-DB API keys, embedding API keys, HTTP node headers, and MCP server headers in plaintext — the only field with encryption/redaction was Jira's `apiToken` (ADR-0028). `McpServer.oauthConfig.clientSecret` was also stored as plaintext JSON at rest even though `McpOAuthToken` access/refresh tokens were already encrypted. Given `isShared` MCP servers are discoverable by any user, the headers gap meant one user's secret headers could be visible to every other user who could see that shared server.

Extended Jira's exact encrypt-at-rest + redact-on-read pattern to all three gaps via new generic, reusable primitives in `src/security/encryption.py` (`encrypt_marked`/`decrypt_marked`, wire-compatible with Jira's existing `enc:v1:` prefix; `redact_sensitive_headers`/`encrypt_sensitive_headers`/`decrypt_sensitive_headers` for header-dict fields, keyed off a `SENSITIVE_HEADER_NAMES` set mirroring the HTTP-node SSRF work's `_SENSITIVE_QUERY_PARAMS` convention) rather than four more copy-pasted implementations. `VectorDbExecutor` and `HttpExecutor` decrypt before `{{variable}}` substitution (decrypt-then-substitute is correct regardless of whether the original field held a literal secret or a template reference); `src/mcp/oauth.py`'s token-exchange and refresh flows decrypt `clientSecret` before building the outbound form. No schema migration — same JSON-column approach Jira already uses. Full TDD; 25 new/updated tests, full suite green (1038 passed). See ADR-0032 in `docs/decisions.md` for the complete design record.

### Docs — Persistence stack ADR: stay on Prisma Python (2026-07-13)

Resolved the first item from `docs/deferred-backlog.md` (P3-1). Verified the archived-repo risk directly (`gh api`: archived, no commits since 2025-04-10), then built and ran a proof-of-concept (`scripts/poc_persistence_row_lock.py`) against the real dev database to test the strongest technical case for migrating — durable-worker row-claiming via `SELECT ... FOR UPDATE SKIP LOCKED`. Result: two concurrent Prisma connections claimed two distinct rows with zero double-claims, confirming Prisma Python's raw-SQL escape hatch already supports this pattern. Decision (ADR-0031 in `docs/decisions.md`): stay on Prisma Python, don't migrate now — the risk is real but hasn't blocked anything concrete, and a 14-model/30-file rewrite isn't justified pre-emptively. Documents concrete trigger conditions for revisiting and an incremental (new-tables-first) migration path if one fires. Unblocks P1-2 (durable workers) to proceed on Prisma directly.

### Fixed — Codex audit remediation: security, correctness, execution-API semantics (2026-07-12)

Working through `docs/archive/audit-history/claude-improvement-backlog.md` (an independent Codex-authored audit of the codebase). Each item below was implemented test-first (RED/GREEN), verified against the full non-integration suite, and committed separately — see the referenced commits for full rationale and diffs.

#### Security
- **P0-1** — `{{variable}}` references are validated against the workflow's actual node outputs before publish; an unresolved placeholder used to render as literal text at runtime instead of failing fast (`f723efb`).
- **P0-2** — Jira tool calls now return structured outcomes (`ToolCallRecord`: `ok`, `resource_id`, summary) instead of a bare string, so a text-only LLM response with zero tool calls can no longer be mistaken for a successful create/comment. New `action_policy` (`require_tool_call` / `require_successful_tool_call`) makes the distinction enforceable per node (`8ccf91b`).
- **P0-4** — `validate_production_config()` runs at FastAPI startup and refuses to boot with an unsafe production configuration (e.g. missing JWT secret, dev-mode auth fallback enabled) rather than silently running insecurely (`311828f`).
- **P0-6** — SSRF guard (IP-literal + DNS-resolution + cloud-metadata-hostname blocking), a response-size cap, and URL redaction (credentials/sensitive query params stripped before appearing in errors or `node_results`) on the `http` node (`999c5ac`).
- **P0-7** — Jira credential precedence fixed: a `setdefault` bug meant a caller-supplied `variables.jira_api_token` could silently override the node's own configured token. Execution-input boundary hardened alongside it (`7b5c828`). `finalOutput`/`lastOutput` resolution changed from an `or`-fallback to a presence check, so a legitimately falsy `finalOutput` (`0`, `False`, `""`, `[]`, `{}`) isn't discarded in favor of `lastOutput` (`d9b0933`).
- **P0-8** — `_check_reachability`'s validation-time BFS now filters visual-only node types the same way `build_graph`'s compile-time edge projection does, closing a mismatch where a workflow could pass validation but fail to compile (`6697ac3`).
- **P1-1** — Email approval links are scanner-safe: `GET /approvals/email/{token}` now only validates and redirects to a confirmation page; the actual approve/reject decision requires a `POST` from a real form submission. Previously a bare `GET` mutated state, so an email-security scanner or link-preview service auto-following the link could silently resolve the approval before a human saw it. The in-app resume endpoint gained the same atomic conditional-transition guard against a double-click/race (`a8237ac`).
- **P1-3** — Optional `idempotencyKey` on `POST /executions` and `POST /api/run/{slug}`, scoped per workflow: a caller retrying after an HTTP timeout gets the original execution back instead of a duplicate that fires every side-effecting node a second time. Backed by a DB-level unique constraint on `(workflow_id, idempotency_key)`, not application-level check-then-act, so it also closes the race between two genuinely concurrent requests (`cf8f84c`).

#### Fixed
- **P0-3** — Applied outcome-aware routing to the live "BRD to Jira Tickets + Notification" production workflow: an `if-else` node now checks whether Jira actually created issues before sending the success notification, using P0-2's structured outcomes.
- **P1-5** — Every node's `node_results` entry and `node_completed`/`node_failed` WebSocket event now carry `startedAt`/`completedAt`/`durationMs`, added once in `wrap_executor_with_events` (the single wrapper every node type flows through) rather than per-executor. The API docs had already promised a `duration_ms` field that the code never actually produced (`73473ee`).
- **P1-6** — Four execution-API inconsistencies: sync `POST /api/run/{slug}` no longer polls uselessly to `timeoutSeconds` before reporting a hard-coded `running` status for a workflow actually paused at `waiting_approval`; both execution-input size checks now measure true UTF-8 byte length instead of the character length of `json.dumps()`'s escaped (`ensure_ascii=True`) output, which was over-counting non-ASCII payloads 2-6x; `DELETE /executions/{id}` and `POST /executions/delete-bulk` now reject/skip active (`running`/`waiting_approval`) executions instead of deleting live checkpoints out from under an in-flight background task; added `POST /executions/{id}/cancel` — the `canceled` status was always in the public vocabulary but nothing had ever written it (`b3e31a3`).

#### Deferred (require a design/product decision, not silently implemented)
- **P0-5** (credential centralization), **P1-2** (durable workers), **P1-4** (distributed rate limiting/events), **P2-1** (dry-run execution mode — needs a decision on how a fabricated preview outcome should flow into downstream `if-else` branching), **P2-2** (connection management), **P2-3** (module splits), **P2-4** (dependency reproducibility), **P3-1** (persistence-stack ADR).

### Added — File storage provider framework (2026-07-11)

Two new node types built on a shared, pluggable `FileStorageProvider` abstraction: `file-trigger` watches a folder and (via a separate CLI) kicks off a production workflow when a file lands; `file-write` writes generated content out to a file as Markdown, Word, or PDF. Only a local-filesystem provider is implemented today — S3/Google Drive/OneDrive are documented extension points behind the same interface.

#### Added
- `FileStorageProvider` ABC + `FileRef`/`HealthStatus` in [src/storage_providers/base.py](src/storage_providers/base.py), modeled on the existing `ToolProvider` pattern; `LocalFilesystemProvider` in [src/storage_providers/local.py](src/storage_providers/local.py) — polling-based, partial-write-safe (a file must be stable across two consecutive polls before it's claimed).
- `file-trigger` node type — `FileTriggerNodeData`/`FileTriggerNode` in [src/engine/workflow.py](src/engine/workflow.py) (fields: `provider`, `sourcePath`, `destPath`, `errorPath`, `targetInputVariable`, `pollIntervalSeconds`). Visual-only like `note` — never executes; `graph_builder.py`'s new `_VISUAL_ONLY_TYPES` set (`{"note", "file-trigger"}`) skips it during graph construction. Frontend: `node-panels/file-trigger.tsx` + the usual palette/visuals/canvas-type registries.
- `file-write` node type — `FileWriteNodeData`/`FileWriteNode` in [src/engine/workflow.py](src/engine/workflow.py) (fields: `provider`, `destinationPath`, `filename`, `format` — `md`/`docx`/`pdf`, default `md` — `content`) + `FileWriteExecutor` in [src/executors/file_write.py](src/executors/file_write.py), a real executing node. Writes via `LocalFilesystemProvider`; `lastOutput` is the full written path. Frontend: `node-panels/file-write.tsx` + registries.
- Markdown → DOCX renderer, [src/conversion/markdown_to_docx.py](src/conversion/markdown_to_docx.py) — hand-rolled `markdown-it-py` token-walker onto `python-docx`, covering headings/paragraphs/lists/tables/bold/italic/inline-code (table cells get full run-level formatting, not just plain text).
- Markdown → PDF renderer, [src/conversion/markdown_to_pdf.py](src/conversion/markdown_to_pdf.py) — `markdown-it-py` → HTML → `xhtml2pdf`.
- `composer watch` CLI subcommand — [src/cli/watch.py](src/cli/watch.py) + new `watch` parser in [src/cli/main.py](src/cli/main.py) (`--api-url`, `--slug`, `--api-key`, `--provider`, `--source`, `--dest`, `--error`, `--target-var`, `--interval`). Polls a folder, extracts text (`.txt`/`.md`/`.pdf`/`.docx`), triggers the target **production** workflow through the existing `POST /api/run/{slug}` external-invoke endpoint (no new backend endpoint), and moves each file to a dest or error folder based on outcome.
- Two new dependencies in `pyproject.toml`: `markdown-it-py`, `xhtml2pdf`.
- `docs/designer-guide.md` gained `file-trigger`/`file-write` node-reference sections (now 22 node types).

#### Security
- `file-write` rejects filenames containing `/`, `\`, or `..` (`InvalidFilenameError`) and rejects a blank/empty `destinationPath` (`InvalidDestinationError`) — both raise before any write happens. `filename`/`destinationPath` are populated via `{{variable}}` substitution from upstream node output, so an unchecked value could otherwise escape the intended output directory.
- The PDF export path blocks all external resource resolution — `markdown_to_pdf` passes a deny-all `link_callback` into `xhtml2pdf.pisa.CreatePDF` — preventing SSRF via a crafted Markdown image reference (mirrors the HTTP-node SSRF guard, commit `999c5ac`). Both the DOCX and PDF renderers construct their `MarkdownIt` parser with `html: False`, disabling CommonMark's raw-HTML passthrough, so bracket placeholders like `<Client Name>` render as literal text instead of being silently dropped.

#### Notes
- See ADR-0030 in [docs/decisions.md](docs/decisions.md) for the full design record, including why `file-trigger` is visual-only, why `composer watch` reuses the existing external-invoke endpoint rather than a new trigger endpoint, why conversion is pure-Python rather than pandoc-based, and why storage config is inline-per-node rather than a shared connection registry.

### Added — Approve-via-email + waiting-approval auto-expiry (2026-07-11)

A `user-approval` node can now also notify the reviewer by email: set **Approver email** (and optionally **Approver CC**) on the node, and the moment the graph pauses, the reviewer gets a message with two signed one-click links (Approve / Reject) — no Composer login required. Separately, a `waiting_approval` execution that sits with no decision at all (in-app or via email) for more than 7 days is now auto-failed by a background sweeper, purely to bound Postgres/checkpoint row growth; a paused execution costs zero compute while waiting (its full state is checkpointed to Postgres), so this is hygiene, not a resource necessity.

#### Added
- New `approval_email` JWT type — `create_approval_email_token`/`verify_approval_email_token` in [src/security/jwt.py](src/security/jwt.py); payload bakes in `sub` (execution id), `node_id`, `decision`, `approver_email`, `pending_since` so the decision itself is signed, not a mutable query parameter.
- `UserApprovalNodeData.approver_email`/`approver_cc` (aliases `approverEmail`/`approverCc`) in [src/engine/workflow.py](src/engine/workflow.py); `UserApprovalExecutor` (`src/executors/user_approval.py`) folds the substituted values into the `interrupt()` payload.
- `send_approval_email` in [src/engine/approval_email.py](src/engine/approval_email.py) — no-ops if `approverEmail` is empty; otherwise sends two signed approve/reject links via the existing Resend integration. Called only from the one-shot "just detected a fresh pause" branches in [src/engine/langgraph_executor.py](src/engine/langgraph_executor.py)'s `run()`/`.resume()` — never from inside the executor itself, since LangGraph replays a node's function body on resume and a send placed earlier would re-fire on every resume.
- Public, unauthenticated `GET /approvals/email/{token}` in [src/api/approval_email.py](src/api/approval_email.py) (`resolve_approval_email`) — verifies the token, checks it matches the execution's current pause (`node_id` AND `pending_since`, so a `while`-loop node pausing repeatedly at the same `node_id` can't have a stale token resolve a later pause), atomically transitions status via a conditional `update_many` (`WHERE id=... AND status='waiting_approval'`) to prevent double-processing (e.g. an email-security-gateway link-scanner prefetching both links, or a duplicate click), records an `Approval` row, schedules `resume()` in the background, and redirects (303) to `{FRONTEND_URL}/approval-result?status=approved|rejected|invalid`. Rate-limited via new `rate_limit_approval_email_per_minute` setting (default 20/min).
- `Approval.approverUserId` is now nullable, plus new `approverEmail`/`viaEmailLink` columns in `prisma/schema.prisma` — an email-link decision has no authenticated Composer user behind it.
- New sweeper function `sweep_expired_approvals` in [src/maintenance/execution_sweeper.py](src/maintenance/execution_sweeper.py) — auto-fails `waiting_approval` executions past `approval_wait_timeout_hours` (default 168h/7 days) since `variables._pending_approval_since` was stamped, independent of the 72h emailed-link TTL. Runs on the same interval tick as the existing stuck-`running` sweeper.
- New settings in [src/config.py](src/config.py): `backend_public_url` (base URL for building emailed links against the backend, not the frontend), `approval_link_ttl_hours` (default 72), `approval_wait_timeout_hours` (default 168), `rate_limit_approval_email_per_minute` (default 20).
- Frontend: `frontend/components/composer/canvas/node-panels/user-approval.tsx` gained Approver email/CC input fields; new unauthenticated `frontend/app/(auth)/approval-result/page.tsx` renders a distinct approved/rejected/invalid confirmation state.
- `docs/designer-guide.md` `user-approval` node-reference section updated with the email-approval behavior, link TTL, and auto-expiry.
- `UserApprovalNodeData.attachment_path` (alias `attachmentPath`) in [src/engine/workflow.py](src/engine/workflow.py) lets a `user-approval` node attach a file to the approval email, substituted from workflow state (typically `{{lastOutput}}` from an upstream `file-write` node). `_build_attachment` in [src/engine/approval_email.py](src/engine/approval_email.py) reads and base64-encodes it, bounded to a configured root directory (new `approval_attachment_root` setting in [src/config.py](src/config.py), default `/tmp/composer-attachments`) and size cap (new `approval_attachment_max_bytes` setting, default 10 MiB) — anything outside those bounds, or any other read/encode error, is skipped with a warning and the email still sends without it. Frontend: `frontend/components/composer/canvas/node-panels/user-approval.tsx` gained the Attachment path input field.

#### Notes
- See ADR-0029 in [docs/decisions.md](docs/decisions.md) for the full design record, including why signed links were chosen over reply-parsing, why no login is required, why the sweeper timeout is independent of the link TTL, and confirmation that paused executions hold no live compute between pause and resume.

### Fixed — user-approval nodes misreported as failed in the run trace (2026-07-11)

A `user-approval` node pausing for a decision (via LangGraph's `interrupt()`) was showing up in the run trace as `failed`, with the raw `GraphInterrupt` exception dumped as the error text — even though the execution's overall status correctly ended up `waiting_approval` once `LangGraphExecutor.run` inspected the post-`ainvoke` state.

**Root cause:** `wrap_executor_with_events`'s `except Exception as exc:` block (`src/engine/events_wrapper.py`) is generic enough to catch `GraphInterrupt`, which is a `GraphBubbleUp` subclass — LangGraph's own control-flow signal for pausing a graph, not a real failure. The wrapper emitted a `node_failed` WebSocket event (with the exception's raw text as the error) before re-raising, so the per-node UI showed a crash for what was actually an intentional approval-gate pause. The installed LangGraph version (1.1.8) still catches `GraphInterrupt` correctly inside `ainvoke()` itself — this was a Composer-side wrapper bug, not a LangGraph regression.

**Fix:** added an `except GraphBubbleUp: raise` branch before the generic handler in `src/engine/events_wrapper.py`, so LangGraph's interrupt/resume signal (and the related `NodeInterrupt`/`ParentCommand` subclasses) propagate without emitting `node_failed`. The `approval_required` event (already emitted correctly by `LangGraphExecutor.run`) remains the sole signal for a pending approval.

New test: [tests/unit/engine/test_events_wrapper.py](tests/unit/engine/test_events_wrapper.py) (`test_wrapper_does_not_emit_node_failed_on_graph_interrupt`).

### Added — Jira node (2026-07-10)

A new `jira` node type: drag it onto the canvas, configure Jira Cloud domain/email/API token directly on the node, write a prompt, and the LLM picks which of 6 Jira REST API v3 tools to call (create/get/search/update/transition issue, add comment). Per-node, per-workflow credentials — no shared MCP registration or admin-managed key required. `JiraProvider` (`src/tools/providers/jira.py`) is an internal implementation detail of this node only — it is deliberately not registered in the tools catalog, so Jira does not also show up as a selectable tool on `agent`/`mcp` nodes.

A security review of the initial implementation (before this entry's fixes) found the API token was stored and returned in plaintext on every workflow read, and that the frontend's camelCase `apiToken` field silently failed to populate the backend model at all. Both are fixed here; see ADR-0028 for the full record.

#### Added
- `jira` node type — [src/engine/workflow.py](src/engine/workflow.py) (`JiraNodeData`/`JiraNode`), [src/executors/jira.py](src/executors/jira.py) (`JiraExecutor` — agentic loop over all 6 Jira tools), [src/tools/providers/jira.py](src/tools/providers/jira.py) (`JiraProvider` + 6 tool classes), [frontend/components/composer/canvas/node-panels/jira.tsx](frontend/components/composer/canvas/node-panels/jira.tsx), wired through the executor registry, graph builder, tools palette, property panel, node visuals, and catalog.
- Jira apiToken encryption-at-rest (`encrypt_jira_api_token`/`decrypt_jira_api_token`/`is_jira_api_token_encrypted` in [src/engine/workflow.py](src/engine/workflow.py), reusing the existing AES-256-GCM primitive in [src/security/encryption.py](src/security/encryption.py)) and redaction-on-read (`_to_workflow_read`/`_redact_jira_tokens` in [src/api/workflows.py](src/api/workflows.py)) — the token is never returned over HTTP in plaintext or ciphertext after the first save.
- `docs/designer-guide.md` `jira` node-reference section (now 20 node types); `docs/admin-guide.md` caveat distinguishing the Jira per-node token from the centrally-managed LLM-key masking convention.
- 10 new tests: [tests/unit/executors/test_jira_executor.py](tests/unit/executors/test_jira_executor.py) (5 — alias round-trip, decrypt-before-use, legacy-plaintext tolerance, LangSmith threading, encrypt/decrypt round-trip), [tests/unit/api/test_workflows_jira_tokens.py](tests/unit/api/test_workflows_jira_tokens.py) (5 — encrypt-on-create, redact-on-get/list, preserve-on-unchanged-marker, encrypt-on-new-value).

#### Fixed
- `JiraNodeData.api_token` had no `alias="apiToken"`, unlike every sibling field — the frontend's camelCase payload silently failed to populate it (Pydantic's `extra="allow"` absorbed the mismatch rather than raising), so every UI-created Jira node ran with no credentials at all.
- `JiraExecutor` now threads `langsmith_config=get_current_langsmith()` through its `build_chat_model` call, matching every other LLM-invoking executor (CLAUDE.md fix #6) — the initial implementation had silently omitted this.
- Stale module docstring in `src/tools/providers/jira.py` listed 5 tools, omitting `jira_update_issue`; pre-existing `reportAttributeAccessIssue` pyright errors on the `_domain`/`_email`/`_api_token` tool-instance assignments (untyped `tools: list[BaseTool]` local) suppressed/annotated to keep `pyright src tests` at 0 errors.
- `jira` was missing from `COMPOSER_NODE_TYPES` in [frontend/components/composer/canvas/workflow-canvas.tsx](frontend/components/composer/canvas/workflow-canvas.tsx), so React Flow fell back to its default node renderer instead of the app's standard chip + single-target/single-source handle layout — a dropped Jira node looked visually inconsistent with every other node type and had non-standard connection points.
- `JiraProvider` had been registered via `@register_tool_provider`, which also surfaced Jira as a selectable tool on `agent`/`mcp` nodes (in the shared tools catalog, [frontend/lib/api/catalog.ts](frontend/lib/api/catalog.ts)) alongside the standalone `jira` node — two ways to do the same thing, which was never the intended design. Removed the registration and the catalog entry; `JiraExecutor` still uses `JiraProvider`'s tool implementations directly (unaffected, since it instantiates the class rather than going through the registry).

#### Notes
- See ADR-0028 in [docs/decisions.md](docs/decisions.md) for the full design record, including why no backfill migration was written for pre-existing plaintext tokens (none existed — the feature was still in review).

### Added — Self-service "Forgot password?" flow (2026-07-10)

Additive to the admin-only reset shipped under ADR-0024: a standard email-link flow for users who forgot their password and have no admin handy, reusing the existing `password_change` JWT mechanism rather than inventing a second token concept.

#### Added
- **`POST /auth/forgot-password`** and **`POST /auth/reset-password`** in [src/api/auth_standalone.py](src/api/auth_standalone.py). `forgot-password` always returns `204` — whether the email matches a real, password-based account, an SSO-only account, or nothing at all — closing the account-enumeration vector; email-delivery failures are caught and logged, never surfaced. `reset-password` verifies the token directly via `verify_password_change_token` (deliberately not the dependency that also accepts normal access tokens, since this route must be reachable by a fully anonymous caller) and sets the new password without requiring the current one.
- **`send_password_reset_email`** helper in [src/integrations/email/resend.py](src/integrations/email/resend.py), reusing the existing `ResendEmailProvider` already wired up for the workflow email-node executor — no new email infrastructure.
- **`/forgot-password` and `/reset-password` pages** in `frontend/app/(auth)/`, a "Forgot password?" link on the login page, and matching client helpers `composerForgotPassword`/`composerResetPassword` in [frontend/lib/composer-api.ts](frontend/lib/composer-api.ts). `frontend/middleware.ts` (now [frontend/proxy.ts](frontend/proxy.ts)) excludes both routes so they're reachable while logged out.
- Config: `resend_from_email`, `frontend_url` (used to build the absolute reset link in the email), `rate_limit_forgot_password_per_minute` (default 5/min/IP) in [src/config.py](src/config.py).
- 16 new tests: [tests/unit/api/test_auth_forgot_password.py](tests/unit/api/test_auth_forgot_password.py) (4), [tests/unit/api/test_auth_reset_password.py](tests/unit/api/test_auth_reset_password.py) (6), [tests/unit/integrations/test_resend_password_reset.py](tests/unit/integrations/test_resend_password_reset.py) (2), plus 4 frontend cases in [frontend/lib/auth.test.ts](frontend/lib/auth.test.ts).

#### Changed
- `jwt_password_change_ttl_seconds` bumped from 600 (10 min) to 1800 (30 min) — shared by both the admin-handoff case (interactive) and the new email case (user needs time to check their inbox).

#### Fixed
- `/auth/reset-password` now rejects a deactivated account, matching the `isActive` check already enforced everywhere else a standalone JWT authorizes an action — a stale reset link could otherwise reactivate a deactivated user.

#### Notes
- See ADR-0027 in [docs/decisions.md](docs/decisions.md) for the full design record.

### Added — Designer autosave (2026-07-10)

Root-caused a reported "reassigning a workflow's owner leaves only Start+End nodes" bug: the reassign endpoint never touched flow data — the Designer simply had no autosave, so an owner who edited and never clicked Save left the database row holding only its creation-time scaffold, which became visible the moment a different assignee opened it fresh.

#### Added
- **`useAutosave`** hook in [frontend/lib/use-autosave.ts](frontend/lib/use-autosave.ts) — a 3-second debounced autosave that reuses the existing manual-save mutation and `PUT /workflows/{id}` path (no new backend endpoint). A `saveNow()` variant backs the manual Save button so both paths share one status state machine (`idle → dirty → saving → saved/error`).
- Save-status indicator wired into the Designer canvas (`frontend/app/designer/[workflowId]/page.tsx`, [frontend/components/composer/canvas/save-controls.tsx](frontend/components/composer/canvas/save-controls.tsx)), plus a `beforeunload` guard that blocks tab-close while unsaved.

#### Fixed
- Autosave no longer flags a workflow dirty on initial canvas mount — fixed by comparing the *content* of each `onNodesChange`/`onEdgesChange` callback's incoming nodes/edges against a baseline captured once per mount, rather than an invocation counter (which broke under React 18 Strict Mode's mount-effect double-invoke).
- The page's inner component now remounts (`key={params.workflowId}`) on every workflow switch, since Next.js's App Router doesn't guarantee a remount on a dynamic-route param change alone — without it, the mount-vs-edit baseline leaked from the previously open workflow into the next.

#### Notes
- Last-write-wins remains the concurrency model; no multi-editor conflict resolution was introduced. See ADR-0026 in [docs/decisions.md](docs/decisions.md).

### Added — Workflow assignment & sharing (2026-07-09)

A workflow could previously only ever have one owner. Adds many-to-many sharing as a layer on top of the existing single-owner field, which keeps its existing meaning (who created it / who can transfer or delete it) unchanged.

#### Added
- **`WorkflowAssignment`** join table (`workflowId`, `userId`, `assignedById`, `assignedAt`; unique on `(workflowId, userId)`) — assignment grants full read+write access (open, edit, run); there is no view-vs-edit split.
- **Assignment CRUD** in [src/api/workflows.py](src/api/workflows.py) — grant/revoke, owner-or-admin only; delete and owner-transfer remain untouched by assignment.
- **`GET /users/search`** — lets non-admin workflow owners find people to share with (the existing `/admin/users` listing is admin-only); results limited to id/email/displayName.
- **`ManageAssigneesDialog`** wired into the admin and owner UI, with a "Shared" badge on assigned-not-owned workflows in the workflow list.
- `GET /workflows/{id}` / `PUT /workflows/{id}` authorization gained an assignee check (`_has_assignment`) alongside the existing owner/admin/`isPublic` checks; both `list_workflows` and `search_workflows` gained a matching `OR` clause so assigned-not-owned workflows are visible and findable everywhere in the UI.
- Integration test covering the full assignment cycle: [tests/integration/test_workflow_assignments.py](tests/integration/test_workflow_assignments.py).

#### Fixed (caught during code review)
- Double-grant now returns `409` instead of an uncaught 500; double-revoke checks `delete()`'s return value for `None` (Prisma Python's generated `delete()` already swallows `RecordNotFoundError` internally, so the original `except RecordNotFoundError` was dead code).
- `ManageAssigneesDialog` tracked one shared `isPending` flag across every row, letting a rapid second click hit the backend's 409/404 before the invalidated query's refetch removed the row — fixed with per-row pending-id tracking.
- The owner-settings "Manage access" section rendered for anyone who could load the page, including non-owner assignees who are correctly 403'd by the assignment-management endpoints — gated on `role === "admin" || workflow.userId === currentUserId`.

#### Notes
- Per-assignee permission levels (view-only, etc.) are explicitly out of scope for this pass. See ADR-0025 in [docs/decisions.md](docs/decisions.md).

### Security — rate-limit GET /users/search (2026-07-09)

`GET /users/search` (added for the account/workflow-sharing feature to let non-admin workflow owners find people to share with) was reachable by any authenticated member with no per-caller rate limit, letting a scripted caller reconstruct most of the user directory (email + displayName) via repeated queries.

#### Fixed
- [src/api/users.py](src/api/users.py) — `search_users` now calls `enforce()` with a new `rate_limit_users_search_per_minute` setting (default 30/min, keyed on the authenticated user id), matching the pattern used by other broad-principal endpoints (`executions`, `mcp_test`).
- [src/config.py](src/config.py) — added `rate_limit_users_search_per_minute: int = 30`.

### Security - enforce credential purpose, account status, and workflow execution scope (2026-06-02)

#### Fixed
- Standalone JWT-protected routes and WebSocket subscriptions now reject refresh tokens presented as bearer access tokens.
- `POST /executions` now applies the standard workflow authorization policy: members may execute their own or public workflows; admins may execute any workflow.
- Deactivated standalone users can no longer refresh sessions, exchange Azure SSO tokens, use existing JWTs, or invoke production workflows with API keys.
- Embedded-mode WebSocket authentication now uses the embedded JWT verifier instead of the standalone Composer secret.

### Improvement — Admin LLM-key saves take effect without a restart (2026-05-27)

The boot-time `key_sync` only ran during the FastAPI lifespan, so after an admin saved or deleted a key via the UI the new value didn't reach `settings.<provider>_api_key` until the next revision restart. Workflows on the same revision kept reporting "key missing" until ops forced a Cloud Run roll (the `_KEYS_REENTERED_AT` trick).

#### Added
- `PROVIDER_TO_SETTINGS_FIELD` is now exported from [src/security/key_sync.py](src/security/key_sync.py) so other modules can reuse the same provider→Settings-field mapping.
- 2 new tests in [tests/unit/api/test_admin_llm_keys.py](tests/unit/api/test_admin_llm_keys.py): PUT updates `settings.anthropic_api_key`; DELETE clears `settings.openai_api_key`.

#### Changed
- [src/api/admin_llm_keys.py](src/api/admin_llm_keys.py) — `upsert_llm_key` (PUT) now writes the plaintext into the cached `Settings` instance after persisting to Postgres. `delete_llm_key` (DELETE) clears the same field. Effect: key changes are visible to subsequent workflow executions on the same Cloud Run instance immediately, no restart needed.

#### Notes
- Multi-instance Cloud Run deployments (`--max-instances >1`) still see stale values on instances that didn't handle the PUT, until those instances' next boot. The boot-time sync continues to catch them on restart. For Composer's typical 1-instance steady-state this is a non-issue; documented for completeness.
- DELETE clears the in-memory field even if the same env var is set in .env / Secret Manager. On next boot the env-wins rule restores the env value — that's correct behaviour: deleting a DB row shouldn't permanently shadow operator-set env vars.

### Fix — Admin "Test connection" probes for Gamma and LangSmith (2026-05-27)

#### Changed
- [src/api/admin_llm_keys_test.py](src/api/admin_llm_keys_test.py) — `_test_gamma` was hitting `https://api.gamma.app/public/v1/generations?limit=1` (returns 404; that host+path doesn't exist). Repointed at the same base URL the executor uses (`https://public-api.gamma.app/v1.0`) and switched the probe to `GET /generations/composer-keytest-probe`. Gamma checks auth before the lookup, so a valid key returns 404 (treated as ok) and an invalid key returns 401. Verified live against the production Gamma API; no generation is created.
- `_test_langsmith` was hitting `GET /api/v1/runs?limit=1` which is now POST-only (returns 405). Switched to `GET /api/v1/sessions?limit=1` — lists tracing projects, accepts `x-api-key`, returns 200/401/403. Verified live.

### Fix — Admin-UI LLM keys now reach workflow runtime (2026-05-27)

Phase 9e made Postgres the source-of-truth for provider keys and added a
`composer keys sync --target vercel` deploy-time bridge — but Cloud Run
deployments had no equivalent.  An admin who saved a key via the UI
updated Postgres, but workflow execution still read `settings.<provider>_api_key`
(env vars only) at runtime; the env was frozen at deploy time, so
admin-UI edits never reached the workflow.  Symptom: workflows reported
"Google API Key is missing" while the admin UI showed the key present.

#### Added
- **`src/security/key_sync.py`** — `sync_llm_keys_from_db(db)` runs once
  during the FastAPI lifespan and decrypts every `llm_api_keys` row into
  the cached `Settings` instance.  Env-set values win (preserves the
  documented "DEV-ONLY override" semantic); DB fills in the blanks.
  Covers all ten providers tracked by Phase 9e (anthropic, openai,
  google, groq, langsmith, tavily, firecrawl, serper, browserless, gamma).
- **6 unit tests** in [tests/unit/security/test_key_sync.py](tests/unit/security/test_key_sync.py):
  empty-fields populate; env-set values preserved; unknown providers
  skipped with warning; decrypt failures skipped without crashing
  (the exact mode an ENCRYPTION_KEY rotation produces); DB query
  failures non-fatal; empty table is a no-op.

#### Changed
- [src/main.py](src/main.py) lifespan now calls `sync_llm_keys_from_db(db)` after
  Prisma connects, before the sweeper starts.  Boot-time cost is one
  `SELECT * FROM llm_api_keys` + N AES-256-GCM decrypts; negligible.
- [.env.example](.env.example) — documented the new lookup order and clarified that
  blank LLM-key env vars now mean "use the DB", not "broken config".

#### Notes
- A Cloud Run revision restart (which a redeploy already does) is the
  pickup signal for admin-UI key edits.  This is consistent with how
  every other env-var-style setting works on Cloud Run.
- An ENCRYPTION_KEY mismatch (e.g. after rotation without re-encryption)
  surfaces as a per-row decrypt warning at startup — the right operator
  signal — and the affected provider falls back to its env var (likely
  blank, surfacing the existing "key missing" error at workflow time).

### CI — Docker layer caching on the GCP deploy workflow (2026-05-27)

#### Changed
- [.github/workflows/deploy-gcp.yml](.github/workflows/deploy-gcp.yml) — backend and frontend image builds now use `docker/build-push-action@v6` with `setup-buildx-action@v3` and `type=gha` cache (scoped `backend` vs `frontend`, `mode=max` so intermediate layers are exported too — important because our backend Dockerfile is single-stage with several expensive layers: apt+Node 20 install, `uv sync --frozen`, `prisma generate`). First run after this change is still cold; subsequent pushes that don't touch dep manifests should rebuild in ~30–60s instead of ~3 min.

### Fix — Standalone+production CORS allowlist (2026-05-27)

The Phase 7a CORS branch only plumbed an allowed origin for embedded mode (`IEP_UI_ORIGIN`). Standalone + production fell through to `allow_origins=[]`, so the Cloud Run frontend's browser preflights to the Cloud Run backend were all rejected. The UI surfaced this as "Could not load MCP servers" (and the same blank-data state on every other admin page), because the React Query landed in `isError`.

#### Added
- **`COMPOSER_FRONTEND_ORIGINS` setting** in [src/config.py](src/config.py). Comma-separated list of exact origins (scheme+host+port) that the backend's CORS middleware should accept in standalone+production. Mirrors the embedded-mode `IEP_UI_ORIGIN` plumbing but supports multiple values so operators can list both the `*.run.app` URL and a custom domain.
- **Startup warning** in [src/main.py](src/main.py) when standalone+production boots with the env var empty — the silent symptom this incident produced should be visible at deploy time, not as a CORS error in the browser.
- **CORS unit tests** in [tests/unit/test_main.py](tests/unit/test_main.py) covering all four branches (standalone-dev `*`, standalone-prod allowlist, standalone-prod empty + warning, embedded uses `iep_ui_origin` and ignores the standalone var).

#### Changed
- [scripts/gcp-bootstrap.ps1](scripts/gcp-bootstrap.ps1) — new step 6 that runs after the frontend deploys, computes the allowlist (`*.run.app` URL + custom domain if set), and pushes it to the backend service via `gcloud run services update --update-env-vars`.
- [.github/workflows/deploy-gcp.yml](.github/workflows/deploy-gcp.yml) — new `update-backend-cors` job that depends on `deploy-frontend` and applies the same update. Honors the existing `COMPOSER_FRONTEND_URL` repository variable when a custom domain is in play.

#### Verified
- 16/16 affected unit tests green (5 new in `test_main.py`, 2 new in `test_config.py`).
- Ruff lint + format: clean.
- Pyright strict: 0 new errors on changed files.

### Reliability — Execution-status truth + MCP base64 hygiene (2026-05-04)

Closing the OAB-reported defect class documented in [docs/archive/incident-history/2026-04-30-execution-status-truth.md](docs/archive/incident-history/2026-04-30-execution-status-truth.md). Audit found Composer's primary persistence + completion-signal paths were already correct; the remaining gaps were the resilience layers around them.

#### Added
- **MCP base64 binary-blob sanitizer** ([src/mcp/sanitize.py](src/mcp/sanitize.py)). Strips Highspot's `Base64 Encoded Content` preamble (replaces with a metadata-only stub that names the item + tells the agent not to retry) and any generic >4KB fenced base64 run from MCP tool responses before they reach the agent's conversation history. Wired into `_render_content_blocks` so every text-channel response runs through it. Closes the second defect from the OAB incident write-up — a single Highspot xlsx fetch was burning ~20K tokens and OOMing the agent context after a few calls.
- **Stuck-execution sweeper** ([src/maintenance/execution_sweeper.py](src/maintenance/execution_sweeper.py)). Background task scheduled in the FastAPI lifespan that flips `running` rows older than `execution_stuck_after_seconds` (default 15 min) to `failed` with an explanatory error. Survives worker SIGKILLs, serverless function-timeout terminations, and any future bug that skips the executor's persist path. Configurable interval (`execution_sweeper_interval_seconds`, default 5 min); set to 0 to disable in environments that prefer an external cron.
- **Resilient detached-task wrapper** in `POST /api/run/{slug}` ([src/api/run.py](src/api/run.py) `_run_with_persistence`). The `asyncio.create_task(executor.run(...))` for async invocations now goes through a wrapper that catches uncaught crashes + cancellations, stamps `failed` on the row directly, and re-raises so the task carries the original exception. Belt-and-braces alongside the sweeper.
- **Config knobs**: `execution_stuck_after_seconds`, `execution_sweeper_interval_seconds` in [src/config.py](src/config.py).

#### Audited (no change required)
- `LangGraphExecutor._mark_failed` is `await`ed inside the executor's `try/except` before the task returns — Bug 1 of the OAB write-up never applied.
- The designer execution panel dispatches solely on `ev.type === "workflow_completed"` and cross-checks via a 2-second DB poll fallback — Bug 2 of the OAB write-up never applied.

#### Notes
- The truth doc is filed under `docs/archive/incident-history/` with a status header listing what landed in Composer for each recommendation.
- The new `_run_with_persistence` wrapper mirrors the resilience pattern OAB shipped in commit `2888e4d`; the sweeper is OAB's deferred recommendation D.

#### Verified
- 711/711 unit tests green (692 baseline + 19 new: 7 sanitizer + 8 sweeper + 4 wrapper).
- Pyright strict: 0 errors.
- ruff lint + format: clean.
- Frontend tsc: clean (no UI changes).

### Phase 10 — Polish: 5 more reference templates (2026-04-28)

#### Added
- **Template 13 — Meeting Transcript to Action Items.** Upload a transcript (PDF/DOCX/MD/TXT); first agent extracts action items as JSON (owner, task, due date, priority); second agent drafts a polished follow-up email referencing each item. Pairs with the new document-upload feature.
- **Template 14 — Customer Support Triage.** Pure-LLM (no external deps) classify-and-branch reference: classifier agent emits `{urgent, category, summary}` JSON; if-else branches on `urgent`; specialist agents draft urgent or standard replies. Runs on any fresh instance.
- **Template 15 — Gamma AI Presentation Generator.** Topic + audience in, Gamma-hosted slide URL out. Tavily-grounded research agent produces a slide outline; gamma-ai node renders the deck; final agent surfaces the URL. First template to exercise the gamma-ai node.
- **Template 16 — Code Review Assistant.** Paste a diff; review agent flags issues with severity tags + structured JSON; guardrails (PII) screens the OUTPUT for accidental secret/credential leaks; if-else delivers either the formatted review or a redacted warning. Combines agent JSON mode + guardrails on downstream content + branched delivery.
- **Template 17 — Lead Enrichment.** Company name in, CRM-shaped JSON profile out. Multi-source research (Tavily + Firecrawl) feeds into a structured-extraction agent producing a schema-validated record (industry, size, products, recent news, executives, competitors).

#### Changed
- Replaced unicode arrows (`→`) and em-dashes (`—`) in template names with ASCII equivalents — Windows cp1252 stdout couldn't encode them and broke the seed script's progress output. Names are now reliably round-trippable across platforms.

#### Notes
- All five templates use the existing node primitives + the recently shipped document-upload + transform `outputKey` features. No backend changes were needed to ship these.
- Template 14 is the only one that runs on a brand-new Composer instance with zero external API keys — a reliable smoke test for the classify-and-branch pattern.

#### Verified
- 683/683 unit tests still green (templates are data-only — no executor changes).
- Seed script: 12 templates updated, 4 created (templates 14-17). Template 13 already existed from a partial prior run; updated cleanly.
- ruff + format clean.

### Phase 10 — Polish: document upload + extraction (2026-04-28)

#### Added
- **`POST /uploads/extract-text` endpoint** — multipart upload of `.txt` / `.md` / `.markdown` / `.pdf` / `.docx`, returns extracted plain text. No persistence: file is read in-memory (10 MB cap), text is extracted in-flight, bytes are released. Per-user rate limit 20/min.
  - Plain text: UTF-8 with BOM tolerance, latin-1 fallback for non-UTF-8 input.
  - PDF: pypdf page-by-page extraction; pages with bad content streams are skipped rather than failing the upload.
  - DOCX: python-docx paragraph + table extraction; headers/footers/inline images intentionally skipped.
  - Routes on file extension (Chrome misreports content-type for some formats); content-type only a hint.
- **`document` start input type** in workflows. Run-input form renders a file picker for these inputs; on select it uploads to `/uploads/extract-text` and stashes the returned text as the input value. Engine sees a regular string variable — no special handling, downstream nodes reference `{{policy_doc}}` exactly the way they reference any other text input.
- **OAB compatibility shim**: start input variables saved as `type: "string"` (OAB's name for plain text) now alias to Composer's `text` type so workflows imported from OAB render correctly without re-saving every input declaration.

#### Changed
- **Template 12 (Document Ingestion)** updated to use the new `document` input type. Two-node pipeline now: Start (file picker) → Vector-DB upsert → Summary agent. Removes the previous Firecrawl-or-raw-text branching since uploaded files are the more useful path.

#### Notes
- Why no persistence: keeps Composer infrastructure-light (no S3, no Convex blobs). For workflows that need to keep the file around — re-running with the same input, audit, cross-execution reference — the designer can re-upload or wire up an HTTP node to fetch from their own storage.
- Why server-side text extraction (vs. client-side pdf.js): a ~500KB pdf.js bundle on every workflow run page felt heavy when pypdf already sits server-side and gives cleaner extraction. The trade-off is that uploads round-trip; for large PDFs the form shows an "Extracting…" indicator.
- The 10MB cap covers most policy docs / contracts / meeting transcripts. Larger inputs should chunk upstream — Template 12's ingestion path handles that naturally via vector-db's auto-chunking.

#### Verified
- 683/683 unit tests green (Phase-10-polish baseline 673 + 10 new uploads tests covering each format, BOM/latin-1 fallbacks, extension-priority dispatch, oversized rejection, empty-file rejection, and PDF dispatch via mock).
- Pyright 0 errors, ruff + format + frontend tsc all clean.
- Seed script: 11 templates updated, including Template 12 reworked to use the document input.

### Phase 10 — Polish: vector-db upsert + ingestion template (2026-04-28)

#### Added
- **vector-db node now supports `upsert` mode** alongside `query`. Schema gains `vectorDbOperation`, `vectorDbDocuments`, `vectorDbChunkSize`, `vectorDbChunkOverlap`. The `documents` field is a simpleeval expression that resolves to either:
  - a list of `{id?, text, metadata?}` dicts (pre-chunked, recommended for production where stable ids matter), OR
  - a list of strings (each becomes a chunk verbatim), OR
  - a single string (auto-chunked using char-window with overlap).
  The executor embeds each chunk via OpenAI then dispatches to the provider's upsert function.
- **Upsert implementations for all 5 providers**:
  - **Pinecone** — `POST /vectors/upsert`, body `{vectors: [{id, values, metadata}]}`. Stable sha1-derived ids so re-upserts of identical text overwrite cleanly.
  - **Qdrant** — `PUT /collections/{c}/points?wait=true`, points keyed by UUIDv5 derived from chunk text.
  - **Chroma** — `POST /api/v1/collections/{c}/upsert` with column-major arrays.
  - **Weaviate** — `POST /v1/batch/objects` with PascalCase class normalisation, UUIDv5 ids.
  - **Milvus** — `POST /v1/vector/insert` (Zilliz Cloud REST shape), 63-bit positive int ids hashed from chunk text.
- **Vector-db panel exposes upsert mode** — operation dropdown at the top toggles between query-only and upsert-only fields. Query mode shows the original prompt + top-k + score threshold; upsert mode shows the documents expression + chunk-size + chunk-overlap.
- **Template 12 — Document Ingestion (Vector DB Upsert).** Companion to template 11: scrape a URL with Firecrawl (or paste raw text), then upsert into a vector DB collection. The same collection can then be queried by template 11 — paired ingest + retrieve flows out of the box.

#### Notes
- Pre-chunked input wins on production runs because the designer controls chunk boundaries (which matter for retrieval quality). Auto-chunking is the "drop in any text and it works" default for prototyping.
- Char-window chunking is naive on purpose — token-aware or semantic chunking belongs upstream in a transform/agent. Designers wanting LangChain-style splitters pre-process and pass a list.
- The same `text_field` config that drives the query-side chunk extraction also names the metadata key under which upsert stores the chunk text. Keep them aligned across query + upsert nodes pointing at the same collection.

#### Verified
- 673/673 unit tests green (Phase-10-polish baseline 667 + 6 new tests covering pre-chunked list, raw-string auto-chunking, missing-documents validation, empty-collection rejection, unknown-operation rejection, dispatch across all 5 providers).
- Pyright 0 errors, ruff + format + frontend tsc all clean.
- Seed script: 11 templates updated, 1 created (Template 12).

### Phase 10 — Polish: My-workflows admin scope + RAG template (2026-04-28)

#### Added
- **Template 11 — RAG with Vector DB + Join Chunks.** Classic retrieval-augmented generation pipeline (Start → vector-db → transform extracts chunks → join-chunks stitches into context → agent answers). Demonstrates the vector-db + join-chunks pair and uses transform's `outputKey` to extract `vectorDbResults["results"]` into a flat `chunks` list in one node.

#### Fixed
- **`/designer` (My workflows) showed every workflow on the system for admins**, including userId=null templates. The list endpoint short-circuited the authz filter when `role == "admin"`, ignoring `mine=true`. Fixed: `mine=true` is an explicit "scope to me" request and now applies regardless of role; the admin-sees-all behaviour only kicks in when `mine` is unset (preserving the global feed for `/admin/workflows`-style use).
- **join-chunks reads `text` and `page_content` as fallbacks for `content`.** Vector-db results emit each chunk under `text`, LangChain Documents use `page_content`. Without the fallback, designers had to insert a data-transform between vector-db and join-chunks just to rename the field — but simpleeval's no-dict-literal policy made even that reshape impractical to write in a transform expression. Now vector-db results flow into join-chunks directly.

#### Verified
- 667/667 unit tests green (Phase-10-polish baseline 662 + 2 regression tests for the admin/`mine` interaction + 3 for the join-chunks `text`/`page_content` fallback).
- ruff + format + pyright + frontend tsc all clean.
- Seed script: 10 templates updated, 1 created (Template 11).

### Phase 10 — Polish: transform `outputKey` + while-loop template (2026-04-28)

#### Added
- **`outputKey` field on the transform node.** Optional named state variable to write the result to (in addition to `lastOutput`). Lets a single transform serve as both compute and persist, collapsing every "compute X and store as Y" pair from two nodes (transform → set-state) into one. Reserved names (`variables`, `lastOutput`, `node_results`, anything starting with `_`) and non-identifier strings are rejected at execute time with a clear error.
- **Transform panel rebuilt.** Old panel saved `inputVariable` + `expression`, neither of which the executor reads (it reads `transformScript`) — every transform saved through it ran with no script. New panel exposes `transformScript` + `outputKey` with inline reserved-name validation, examples for both Mustache and direct simpleeval syntax, and a live preview of how downstream nodes reference the named output.
- **Template 10 — While-loop with Accumulator.** A real iterating loop seeded as `template-10-while-loop-accumulator`: three set-state init nodes, while loop iterating `index < len(tickers)`, body picks `tickers[index]`, fetches Yahoo Finance, appends a record to `results` (one transform via `outputKey`), increments `index` (one transform via `outputKey`), loops back. Body fits in 4 nodes instead of the 8 it would have needed without `outputKey`. Reference for the loop + accumulator pattern that was previously impractical to template.

#### Notes
- Earlier session sketched three options for closing the loop ergonomics gap; we went with **(a)** — `outputKey` on transform — because it (1) puts the field where the designer's cursor already is when they need it, (2) generalises beyond loops to any pipeline where multiple transforms need named outputs without clobbering each other, (3) is consistent with how agent nodes already write to both `lastOutput` and a node-name alias, and (4) introduces zero new node types.

#### Verified
- 662/662 unit tests green (Phase-10-polish baseline 655 + 7 new transform/`outputKey` tests covering named-write, legacy-behaviour preservation, blank-string-treated-as-unset, reserved-name rejection, underscore-prefix rejection, identifier validation, end-to-end "write here, read in next transform").
- Pyright 0 errors, ruff + format clean, frontend tsc clean.
- Seed script: 9 templates updated, 1 created, idempotent re-run upserts cleanly.

### Phase 10 — Polish: templates + canvas branching + eval ergonomics (2026-04-28)

#### Added
- **Template workflows** seeded via `scripts/seed_templates.py`. Nine reference workflows (`isTemplate=true` + `isPublic=true` + `userId=null` so they appear on every user's gallery and clone into private working copies on use):
  - **01 Simple Agent** — Start → Agent → End (port of OAB #01).
  - **02 Web Research Agent** — Tavily-tooled agent (port of OAB #02; switched from inline MCP config to Composer's built-in `tavily.tavily_search`).
  - **03 Scrape and Summarise** — Firecrawl + chained agents (port of OAB #03; dropped Arcade Google-Doc step since Arcade requires per-user OAuth).
  - **04 Guardrails + Branching** — net-new; demonstrates guardrails pass-through + `{{<node>.passed}}` Mustache branching.
  - **05 Multi-Company Stock Analysis** — three Yahoo Finance HTTP fetches + comparative agent.
  - **06 Yahoo Finance Stock Report** — HTTP → Extract (JSON schema) → narrative agent.
  - **07 Amazon Product Research** — Firecrawl scrape → Extract → recommendation agent.
  - **08 Human-in-the-Loop Approval** — agent draft → user-approval gate → branched approve/reject paths.
  - **09 Zillow Property Finder** — Firecrawl + Extract + data-transform `filter` + recommendation.
  Seed script is idempotent (upsert by `externalSlug`); re-run after edits.
- **Templates gallery** at `/designer/templates` — lists every `isTemplate=true` workflow with category / difficulty / estimated-time badges. **"Use template"** button calls `instantiateTemplate(id)` which clones to the user's list (`isTemplate=false`, `isPublic=false`) and routes straight into the canvas. **"Preview the canvas (read-only)"** opens the original template untouched.
- **"Mark as template"** toggle on the workflow Settings page (independent of `isPublic`); flipping it invalidates the templates gallery cache so changes appear immediately.
- **"Templates" link** in the Designer home header next to "New workflow".
- **Branching node UI** — `if-else`, `while`, `user-approval` now render with **two labelled source handles** (`true`/`false`, `body`/`exit`, `approved`/`rejected`) coloured green/red/blue. The connection's `sourceHandle` flows through `fromReactFlow` as the `branch` field that backend validation requires. `toReactFlow` seeds `sourceHandle` from `branch` for back-compat with manually-edited JSON.

#### Fixed
- **`{{...}}` Mustache references in eval expressions.** simpleeval parses `{...}` as a set literal and rejects it. Designers reach for `{{check_guard.passed}}` because that's the syntax everywhere else in the canvas; the new `_expand_mustache_to_subscript` rewrites `{{a.b.c}}` → `a["b"]["c"]` before parse, and top-level variables are spread into the eval scope so `check_guard["passed"]` works directly. Both syntaxes accepted in if-else, while, transform, and data-transform conditions.
- **Guardrails pass-through.** Executor no longer overwrites `lastOutput` with its summary message — the upstream node's content keeps flowing. Verdict is exposed via `{{<node-alias>.passed}}` / `{{<node-alias>.violations}}` / `{{<node-alias>.message}}` for branching.
- **Guardrails panel rebuild.** Old panel saved keys (`classifierType`, `onFail`) the executor never read, so all four checks defaulted to disabled — every existing guardrails node was a no-op. New panel exposes the four `*Enabled` toggles, the `actionOnViolation` dropdown, an optional model override, and a doc block that **shows the live alias for THIS node** (e.g. `{{check_guard.passed}}` literally) with click-to-copy code chips so the placeholder-syntax copy-paste trap is closed.
- **`if-else` 422 on connect.** Root cause: the canvas had a single anonymous source handle on every node, so dragging an edge from an if-else left `sourceHandle = undefined` and `branch = null`, failing backend validation. Fixed by `BranchingNode` (above).

#### Notes
- **No true while-loop demo template** in this batch. Counter-based loops with accumulators need either a node-output-to-named-state primitive or a JS-style mutable transform; today's `set-state` (substitute-only) + `transform` (evaluate-to-`lastOutput`) split makes a 3-iteration loop ~10 nodes. To be discussed.
- **Templates default to Anthropic Haiku 4.5** — cheap and fast for demos. Designers swap models per node after cloning.
- **Templates with external dependencies** (Firecrawl, Tavily) document the required env vars in their description. Yahoo Finance uses the public `query1.finance.yahoo.com` chart endpoint — no key required.

#### Verified
- 655/655 unit tests green (Phase-10-polish baseline 648 + 7 new eval/Mustache tests).
- Pyright 0 errors, ruff + format clean, frontend tsc clean.
- End-to-end: published-workflow external invoke (`POST /api/run/my-test-workflow`) returns clean string output.
- Seed script: 9 templates created, idempotent re-run upserts cleanly.

### Phase 10 — Polish (2026-04-27)

#### Added
- **Per-model Verify** in Admin → LLM models. New `LlmModel.verificationStatus` / `verificationMessage` / `verifiedAt` columns + `POST /admin/llm-models/{id}/verify`. Probe mirrors the workflow's actual call (Anthropic `/v1/messages`, OpenAI/Groq `chat/completions`, Google `generateContent`) so the row stamps `ok` / `unavailable` correctly. `unavailable` auto-flips `enabled=false` so the model leaves the Designer dropdown.
- **Probe-on-fetch in `/llm-models/available`** — applies to every provider, not just Google. Uses the same `run_model_verify` dispatch as the per-row Verify button so the dropdown only lists models the key can actually invoke. Cached for 5 min via the existing TTL.
- **Runtime pre-flight in agent executor** — refuses fast with `ModelUnavailableError` if the configured model is stamped `unavailable`, instead of letting the request reach the provider and 404 inside a tenacity retry stack.
- **Published-endpoint indicator** on the designer canvas top bar + settings page (`PublishedEndpoint` component, `inline` and `block` variants). Shows the green badge, the `/api/run/{slug}` path, and a one-click clipboard copy of the full origin-prefixed URL.
- **Workflow import / export** (JSON + Markdown round-trip via fenced ```json``` block) on the New-Workflow dialog and the per-workflow card menu.
- **Canvas n8n-style chips** — `node-visuals.ts` maps every node type to icon + accent + label; `workflow-canvas.tsx` rebuilt around `NodeChip`; tools palette uses the same icons; brand-purple edges with magenta hover/selected.
- **Per-execution result download** as Markdown / PDF (browser print) via `ExecutionResult` component; trace collapsed by default.
- **Hierarchical sidebar** — top-level groups with sub-items per role audience.

#### Fixed
- **Agent panel ghost-selection.** When the stored model wasn't in the enabled list (e.g. admin disabled it), the native `<select>` silently showed its first option, so workflows saved a stale `model` value while the UI looked correct. Panel now injects an `(unavailable — pick a replacement)` synthetic option + red warning so designers see the real saved value.
- **Agent output content-block leak.** `AIMessage.content` returned a list of text blocks (Anthropic extended thinking / vision) which was previously stringified via `str()`, leaking `[{'type': 'text', 'text': ..., 'extras': {...}}]` into the workflow output. New `unwrap_message_content()` extracts only `text` blocks; both `_agentic_loop` and JSON-format `_format_output` use it.
- **Vector-DB panel** — was missing the **endpoint** (host URL) and **API key** fields entirely, and saved keys (`indexName`, `query`) that the executor never read. Rebuilt to match every field in `VectorDbNodeData` using the canonical `vectorDb*` aliases (endpoint, apiKey, collection, namespace, queryPrompt, topK, scoreThreshold, dimension, embeddingProvider, embeddingModel, outputVariable, textField, metadataFilter, includeMetadata, includeVector). Existing nodes need re-saving.
- **Gamma-AI panel** — added `format`, `textMode`, `numCards`, `textAmount`, `imageSource`, `language`; `exportAs` dropdown now includes the `web` option the schema accepts.
- **MCP tool calls with optional fields** — strip `None` values before passing to `tools_call` so providers like Firecrawl don't reject "expected string, received null" on optional params.
- **Pydantic `schema` field warnings** in dynamically-built MCP arg models (`protected_namespaces=()`).
- **Pre-existing pyright errors** (19) cleaned up in `admin_deployment_settings.py`, `admin_llm_keys.py`, `admin_users.py`, `auth_standalone.py` (added `passwordHash is None` check for SSO-only accounts), `executions.py`, `mcp_servers.py`, `workflows.py` (six call sites), `migration/writer.py`, `storage/checkpointer.py`.

#### Verified
- 648/648 unit tests green (Phase 10 baseline 642 + 6 new `unwrap_message_content` tests).
- Pyright 0 errors, ruff + format clean, frontend tsc clean.
- End-to-end: published-workflow external invoke (`POST /api/run/my-test-workflow`) returns clean string output.

### Phase 10 — Composer frontend + enterprise UX (2026-04-23)

#### Added
- [Phase 10 design spec](docs/archive/phase-history/specs/2026-04-22-phase-10-composer-frontend-design.md) + ADR-0023.
- **10a — Backend extensions.**
  - `Workflow.isProduction` + `Workflow.externalSlug` (globally unique); `User.passwordHash` nullable for SSO-provisioned users.
  - New `ApiKey` Prisma model (per-user, bcrypt-hashed, soft-delete via `revokedAt`); `POST/GET/DELETE /api-keys`.
  - `POST /api/run/{slug}` — external invoke with `Authorization: Bearer ck_<key>`; async default + opt-in sync (`timeoutSeconds` max 300); owner/admin/public authz.
  - `POST /auth/sso-exchange` — Azure AD JWT → Composer JWT handoff (auto-provisions User by email; JWKS cached 24h).
  - Rate limit `rate_limit_api_run_per_minute` (60/min per API key).
- **10b — Frontend scaffold.** Next.js 14 App Router + Tailwind CSS + shadcn/ui (base-nova style on `@base-ui/react`); NextAuth v5 with Azure AD + Credentials providers; OpenAPI TS client generated from Composer's schema; React Query; native WebSocket wrapper; role-aware layouts (`/designer`, `/runs`, `/admin`).
- **10c — End User UI.** List runnable workflows; workflow-details + input form driven by Start-node schema; live execution progress via WebSocket; result view; execution history; API key management with plaintext-once modal; approval dialog for `waiting_approval` state.
- **10d — Admin UI.** Backend additions: `/admin/users*` + `/admin/deployment-settings` + `DeploymentSetting` model + new admin-only `PATCH /mcp-servers/{id}/shared` endpoint. Frontend: dashboard, users list + role toggle, MCP shared toggle, built-in tool toggles, LLM keys CRUD (wraps Phase 9e), all-workflows override + reassign-owner dialog.
- **10e — Designer UI.** Workflow list + new/duplicate/delete; React Flow canvas with all 18 node types registered; unified Tools palette (shared MCPs + enabled built-ins); 18 node property panels (react-hook-form-driven); publish dialog with `slugify` pre-fill + URL preview; settings page.
- **10f — Polish + e2e.** Shared `ErrorBoundary` wrapping each role layout; `Skeleton` + `EmptyState` + error branches audited across all data pages; Tailwind config tightened (Inter via CSS variable, `--radius` token); Playwright end-to-end suite (auth / end-user / designer / admin / external-invoke — 11 tests across 5 files).
- **Integration tests.** `test_external_invoke.py` on real Neon — publish → API key → external invoke → revoke rejection.

#### Changed
- **Breaking:** `User.passwordHash` is nullable.
- **Breaking:** Phase 9's admin-via-SQL promotion supplanted by `POST /admin/users/{id}/role`.
- **Breaking:** `McpServer` now has `PATCH /mcp-servers/{id}/shared` as the admin-surgical path to flip `isShared`; the existing PUT requires a full `McpServerCreate` body.

#### Notes
- **WebSocket + Vercel:** Vercel Serverless Functions don't support long-lived WS connections; deploy the FastAPI backend as a separate container (Fly/Render/App Runner). Frontend remains on Vercel. See `docs/deployment/vercel-setup.md`.
- **shadcn style:** installed `base-nova` (built on `@base-ui/react`, not Radix); component API is largely the same but `Button asChild` is unsupported — use `Link` + `buttonVariants()` wherever a Link needs button styling.
- **Playwright suite:** ships with specs + Chromium installed; full run requires local uvicorn + next dev or a staging environment.
- **NextAuth v5 beta.31:** pinned since v5 hasn't gone stable; Azure AD provider uses the `issuer` param (not `tenantId`) in this beta.

#### Verified
- 642/642 unit tests green (baseline Phase 9: 600; +42 across API keys, publish + external invoke, SSO, admin endpoints).
- 5/5 frontend vitest tests (auth helper + workflow input form).
- 1/1 new Phase 10 integration test green against real Neon (`test_external_invoke.py`).
- Playwright: 11 tests parse across 5 specs (full run deferred to staging / CI).
- Pyright 0 errors, ruff + format + ESLint + Prettier + TypeScript all clean.

### Phase 9 — Cutover readiness (2026-04-22)

#### Added
- [Phase 9 design spec](docs/archive/phase-history/specs/2026-04-22-phase-9-cutover-readiness-design.md) + ADR-0022.
- **9b — Convex→Postgres migration.** `composer migrate --export-dir=<path>` script. New `original_owner_email` column on `Workflow`/`WorkflowExecution`/`McpServer`. `McpServer.user_id` made nullable for uniform "orphaned pending reconciliation" semantics. Email-based reconciliation CLI: `composer reconcile --email X`. Skips users/approvals/checkpoints/ephemeral tables per spec §4.2. In-flight OAB executions rewritten to status=failed with explanatory error. Json-typed fields wrapped by writer via `prisma.Json(...)`.
- **9f — Admin capabilities.** New deps `get_current_role` (returns user_id+role) and `ensure_admin`. Admin bypass on GET `/workflows/{id}`/`/executions/{id}`/list/search/events (SSE; later removed in 9a) and on PUT `/workflows/{id}`. DELETE stays strict owner-only. New admin-only ownership endpoints: `PATCH /workflows/{id}/owner`, `PATCH /mcp-servers/{id}/owner` — accept `{user_id}` or `{email}`.
- **9e — LLM keys in Postgres.** New `LlmApiKey` Prisma model (AES-256-GCM encrypted via existing `ENCRYPTION_KEY`). Admin CRUD: `GET/PUT/DELETE /admin/llm-keys[/{provider}]`. CLI: `composer keys {list|set|delete|sync}`. Vercel sync uploads decrypted values via Vercel API; `--prune` removes tracked env vars absent from Postgres. Runtime unchanged — workflow code still reads env vars at startup.
- **9a — WebSocket streaming.** `GET /executions/{id}/ws` (replaces SSE). Auth via `Sec-WebSocket-Protocol: bearer, <jwt>` subprotocol header. Event bus switched to DES-007 shapes (`workflow_started`, `node_started`, `node_completed`, `node_failed`, `workflow_completed`, `approval_required`) with camelCase JSON output + `tenantId` field (always null in standalone mode). Admin bypass on ownership. Close codes: 4401 unauth, 4403 forbidden, 4404 not found, 1000 normal.
- **9c — Deployment docs.** Five new docs under `docs/deployment/`: `vercel-setup`, `postgres-setup`, `llm-keys`, `admin-operations`, `monitoring`.
- **9d — `.env.example` finalize.** LLM-keys / LangSmith / agent-tool-key blocks marked DEV-ONLY (production reads from Postgres-synced Vercel env). New entries: `VERCEL_API_TOKEN`, `VERCEL_PROJECT_ID`, `OAB_MCP_OAUTH_ENCRYPTION_KEY`.
- **Integration tests.** `test_migration.py` (OAB→Composer cycle on real Neon); `test_events_ws_hardening.py` (two-user WS authz on real Neon).

#### Changed
- **Breaking:** SSE endpoint `GET /executions/{id}/events` DELETED. Clients use WebSocket `/executions/{id}/ws`.
- **Breaking:** event bus event-type vocabulary changed (DES-007 snake_case, split `status-change` into `workflow_started`/`workflow_completed`/`approval_required`, dropped `stream-chunk` and `approval-resumed`).
- **Breaking:** `McpServer.user_id` is now nullable (new Prisma migration). Existing rows with user_id set are unaffected.
- Removed orphaned `tests/integration/test_user_approval_events.py` (SSE-specific; doesn't translate to DES-007).

#### Notes
- User migration NOT performed (ADR-0022). OAB Clerk IDs are dropped; email is the cross-system identity.
- DES-007 event shape taken from Composer's own blueprint (§7.3); cross-check against IE source recommended before Phase 10 frontend locks its client.
- In-memory rate limiter from Phase 8 unchanged; multi-worker Redis-backed limiter still deferred.
- No SSRF protection yet (deferred).
- WS integration test uses Starlette's sync `TestClient` (httpx.AsyncClient doesn't do WebSocket; mixing fixture loops deadlocks Prisma).

#### Verified
- 600/600 unit tests green (+44 from Phase 8's 556: migration transforms 8, reconcile 2, admin 17, llm-keys CRUD 8, vercel client 4, keys CLI 5, WS unit 5, minus 6 deleted SSE tests, plus test-helper updates).
- 2/2 new integration tests green against real Neon (migration + reconciliation cycle; WebSocket two-user authz).
- Pyright 0 errors, ruff + format clean.

### Phase 8 — Security + hardening (2026-04-22)

#### Added
- [Phase 8 design spec](docs/archive/phase-history/specs/2026-04-21-phase-8-security-hardening-design.md) + ADR-0021.
- **Authz hardening:**
  - `GET /workflows/{id}` returns 404 for non-owner private workflows (info-leak tight; not 403).
  - `GET /workflows` list and `GET /workflows/search` filter to `OR(isPublic=True, userId=caller)`.
  - `GET /executions/{id}`, `POST /executions/{id}/resume`, `GET /executions/{id}/events` require `execution.userId == caller`; 404 for non-owner.
  - `GET /executions` list scopes to caller's own executions; removed the `?userId=...` query param.
- **Size caps:** `max_workflow_nodes=100`, `max_workflow_edges=200`, `max_execution_input_bytes=1_000_000`. Settings-tunable; enforced at write time. Violations → 422 (workflow) / 413 (execution input).
- **Rate limiting:** in-memory token-bucket `RateLimiter` + `TokenBucket` + `enforce()` helper in `src/security/rate_limit.py`. Per-key buckets (`user_id` authenticated / IP pre-auth). Applied to `POST /executions` (30/min/user), `POST /resume` (60/min/user), `POST /auth/login` (10/min/IP), `/auth/register` (5/min/IP), `/auth/refresh` (30/min/IP), `POST /mcp-servers/{id}/test-connection` (10/min/user). 429 with `Retry-After` header on breach.
- **Security regression tests:** parametric tests for Unicode/emoji/HTML/SQL-meta in workflow names, path-traversal IDs → 404.
- **Integration test:** real-Neon two-user scenario — public workflows cross-read, private rejection, update/delete authz, execution authz, list filters.

#### Changed
- **Breaking:** Phase 7b tests that assumed world-read on `GET /workflows/{id}` updated to set mock rows to `userId="dev"` (dev-mode caller) or `isPublic=True`.
- `GET /executions` list no longer accepts `?userId=...` — caller-scoped always.
- 404 (not 403) for private-read-by-non-owner — matches info-leak policy (ADR-0021).

#### Notes
- **In-memory rate limiter** — state resets on worker restart and is not shared across workers. Phase 9 replaces with a Redis-backed limiter for multi-worker scale-out.
- **No SSRF protection** on the `http` executor — internal-network URLs reachable. Deferred to Phase 9+.
- **No request-body ASGI-level size limit** — Phase 8 validates shape-after-parse; pathological payloads (>100 MB) could exhaust worker memory before validation. Tighten at ingress in Phase 9.

#### Verified
- 556/556 unit tests green (+27 from Phase 7b 529: Task 1/2/3/4 authz + size caps already counted above + 8 rate-limit unit tests + 8 hardening regression tests + a few updated/migrated test helpers).
- 1/1 new integration test green against real Neon (two-user authz boundaries).
- Pyright 0 errors, ruff + format clean.

### Phase 7b — Workflow CRUD (2026-04-21)

#### Added
- [Phase 7b design spec](docs/archive/phase-history/specs/2026-04-21-phase-7b-workflow-crud-design.md).
- `GET /workflows` — paginated list with filters (`isTemplate`, `isPublic`, `category`, `mine`). Envelope: `{total, items, limit, offset}`. Ordered by `updatedAt DESC`. Limit capped at 100.
- `GET /workflows/search?q=...` — name/description search via Prisma `contains` + case-insensitive. Empty `q` is 422.
- `GET /workflows/{id}` — fetch one; 404 if unknown.
- `PUT /workflows/{id}` — owner-only update. Full replacement (not PATCH). 403 if not owner; 404 if unknown; 422 if shape invalid.
- `DELETE /workflows/{id}` — owner-only hard-delete. Cascades to executions + checkpoints via existing Prisma `ON DELETE CASCADE`. 204 on success; 403/404 as above.
- `GET /executions` — paginated list with filters (`workflowId`, `userId`, `status`). Envelope same shape. Ordered by `startedAt DESC`.
- `WorkflowListResponse` + `ExecutionListResponse` Pydantic envelopes.
- Integration test: full CRUD cycle against real Neon.

#### Notes
- Phase 7 was scoped via spec into three sub-phases: **7b — Workflow CRUD (this phase)**, **7c — API auxiliaries** (deferred), **7d — Regression suite port from OAB** (deferred). Phase 7b closes the OAB API parity gap that blocks Phase 10 UI work.
- Route-ordering fix during implementation: `GET /workflows/search` registered BEFORE `GET /workflows/{id}` so FastAPI doesn't swallow `search` as a path parameter.
- No new ADR — conventional REST CRUD extensions.
- `mine=true` on `GET /workflows` uses the current user id (dev-mode fallback to `'dev'` per ADR-0015 in development).

#### Verified
- 529/529 unit tests green (+20 from Phase 6e 509: 15 workflow-CRUD + 5 executions-list).
- 1/1 integration test green against real Neon (full CRUD cycle — create → get → list → search → update → delete → 404).
- Pyright 0 errors, ruff + format clean.

### Phase 6e — Vector-DB (2026-04-21)

#### Added
- [Phase 6e design spec](docs/archive/phase-history/specs/2026-04-21-phase-6e-vector-db-design.md) + ADR-0020.
- `src/vectordb/` module — new top-level package.
  - `src/vectordb/embedding.py` — `embed_text_openai()` via the OpenAI embeddings API. `text-embedding-3-*` models accept `dimensions` param; older models omit it.
  - `src/vectordb/providers/` — one file per provider, each exporting `async def query(embedding, config) -> list[VectorDbResult]`. Shared `QueryConfig` + `VectorDbResult` frozen dataclasses in `base.py`.
  - **5 providers:** Pinecone (REST `/query`), Qdrant (REST `/collections/{name}/points/search`), Chroma (REST batch-indexed with `1 - distance` score), Weaviate (GraphQL with `_additional {id,distance,vector}` + `1 - distance` score), Milvus (REST `/v1/vector/search`; DSL-only filter — dict filters log warn + skip).
- `src/executors/vector_db.py` — orchestrator. Substitutes config fields, embeds via OpenAI, dispatches via `_PROVIDERS` dict map, applies score-threshold filter, optionally joins results with separator/prefix/suffix + `{{index}}` placeholder. Dual output: `variables[output_variable]` + `variables.lastOutput` (joined text if `joinResults=True`, else the full output dict).
- `src/engine/workflow.py` — `VectorDbNodeData` tightened with 18+ explicit fields matching OAB `types.ts` + executor reads. `VectorDbProvider` + `EmbeddingProvider` Literal aliases exported.
- Unit tests: ~30 across `tests/unit/vectordb/` + `tests/unit/executors/test_vector_db.py` (6 embedding + 4 Pydantic + 3-4 per provider × 5 + 14 executor with 5-way parametric dispatch).

#### Changed
- Non-OpenAI embedding providers (`cohere`/`jina`/`pinecone-inference`) raise `NotImplementedError` until a later phase.
- Stale "unshipped Phase 6 sentinel" tests removed — Phase 6 closes the executor catalog, all 18 node types now have registered executors: `test_unshipped_type_raises_with_phase_hint` (registry) and `test_build_graph_rejects_unshipped_executor_type` (graph_builder) deleted. `test_run_marks_failed_on_exception` (langgraph_executor) migrated to monkeypatch `build_graph` → raise, preserving the behavioral contract.

#### Notes
- **Phase 6 is now complete.** All 18 node types in OAB's catalog have Composer executors:
  - Phase 1: start, end
  - Phase 2: agent
  - Phase 3a/3b: mcp
  - Phase 4a/4b: http, transform, data-transform, extract, set-state, if-else, while
  - Phase 5a: user-approval
  - Phase 6a-e: note (skip), join-chunks, guardrails, gamma-ai, arcade, vector-db
- No automated integration tests for vector-db: each provider requires real credentials + a populated index. Unit tests via `pytest-httpx` pin the wire shapes for all 5 providers.
- Per-node API keys (`vectorDbApiKey`) use `{{...}}` substitution — users parameterize via state/env.
- `OPENAI_API_KEY` is the only global (for embeddings); per-provider keys live on the node.

#### Verified
- 509/509 unit tests green (+41 from Phase 6d 468 — net after 2 stale sentinel deletions).
- Pyright 0 errors, ruff + format clean.

### Phase 6d — Arcade (2026-04-21)

#### Added
- [Phase 6d design spec](docs/archive/phase-history/specs/2026-04-21-phase-6d-arcade-design.md) + ADR-0019.
- `src/executors/arcade.py` — `ArcadeExecutor` calls arcade.dev's tool-execution API via direct HTTP (no SDK). Two-step protocol: `POST /v1/tools/authorize` → `POST /v1/tools/execute`. If auth is pending, pauses via Phase 5a's `interrupt()` primitive; user completes OAuth externally and calls `POST /executions/{id}/resume` with `decision='approved'` (retry) or `'rejected'` (`ArcadeUserCanceledError`). Retry counter `_arcade_retries_<node_id>` caps resume attempts at `MAX_RETRIES=3` to prevent infinite loops on broken OAuth URLs.
- `src/engine/workflow.py` — `ArcadeNodeData` tightened: `tool` (required, alias `arcadeTool`), `input` (default `{}`, alias `arcadeInput`), `user_id` (default `'workflow-builder'`, alias `arcadeUserId`).
- `src/config.py` — `arcade_api_key` setting (env var `ARCADE_API_KEY`).
- SSE `approval-pending` event payload extended with optional `auth_url` / `auth_id` / `tool_name` fields (back-compat: existing user-approval consumers ignore unknown keys).
- Exception classes: `ArcadeNodeError` (config / network), `ArcadeAuthError` (auth failed or retry limit), `ArcadeUserCanceledError` (user rejected at resume).
- Unit tests: 14 via `pytest-httpx`; `interrupt()` mocked to raise `GraphInterrupt` in the pending-auth case. Covers happy path, all three output-extraction branches, auth-pending with state mutation assertion, auth-failed, resume approved/rejected paths, retry-limit exceeded, variable substitution, missing key, network error, 4xx, missing id, registry.

#### Changed
- `/executions/{id}/resume` now serves TWO interrupt sources: user-approval (Phase 5a) AND arcade-auth (Phase 6d). Same endpoint, same event type, same retry primitive. Executor owns the re-entry semantic (ADR-0019).

#### Notes
- Max runtime unbounded (depends on user completing OAuth). Retry counter caps the number of resume cycles.
- Variable substitution applies to each string value in `arcadeInput`; non-string values pass through unchanged.
- Output extraction: `result.output.value` first, then `result.output`, then the whole `result` dict — matches OAB's fallback chain.
- Retry counter persistence: executor mutates `state["variables"]["_arcade_retries_<node_id>"]` BEFORE calling `interrupt()`. LangGraph's Pregel captures pre-interrupt state in the checkpoint, so the counter survives through the pause.
- **Integration test is manual-only.** Arcade's OAuth flow can't be automated in CI. Smoke-test pattern documented in spec §7.2.

#### Verified
- 468/468 unit tests green (+18 from Phase 6c 450: 4 Pydantic tests + 14 executor tests).
- Pyright 0 errors, ruff + format clean.

### Phase 6c — Gamma-AI (2026-04-21)

#### Added
- [Phase 6c design spec](docs/archive/phase-history/specs/2026-04-21-phase-6c-gamma-ai-design.md).
- `src/executors/gamma_ai.py` — `GammaAiExecutor` calls the Gamma.app public API (`https://public-api.gamma.app/v1.0`) to generate a presentation/document/webpage. Two-step protocol: POST create → poll GET until `state=completed` or `failed`. OAB-compatible cadence: 60s initial wait, 10s interval, 4-min max. When `exportAs` in {pptx, pdf}, waits up to 60s more for the download URL. `lastOutput = downloadUrl || gammaUrl`. Module-level sleep constants (`INITIAL_WAIT_SECONDS`, `POLL_INTERVAL_SECONDS`, `MAX_POLL_SECONDS`, `EXPORT_WAIT_SECONDS`, `EXPORT_POLL_INTERVAL`) for test monkeypatching.
- `src/engine/workflow.py` — `GammaAiNodeData` tightened with 8 explicit fields matching OAB `types.ts:77-85` (`prompt`, `format`, `textMode`, `numCards`, `textAmount`, `imageSource`, `language`, `exportAs`). Enum literals pinned (`presentation`/`document`/`social`, `generate`/`condense`/`preserve`, `brief`/`medium`/`detailed`, `pptx`/`pdf`/`web`).
- `src/config.py` — `gamma_api_key` setting (env var `GAMMA_API_KEY`).
- Unit tests: 13 via `pytest-httpx`. Sleep monkeypatched so tests run fast.

#### Notes
- Phase 6 was split — the originally planned 6c (Gamma-AI + Arcade) is now **6c (Gamma-AI only)** + **6d (Arcade)** + **6e (Vector-DB)**. Arcade's auth-interrupt flow (reuse of Phase 5a's `/resume` pattern) warrants its own focused sub-phase.
- Max runtime ~6 minutes. Runs inline in the BackgroundTask (machine-bounded wait; no LangGraph interrupt needed).
- Transient 4xx/5xx during polling is retried; POST create failure or `state=failed` raises `GammaNodeError`. Polling timeout (5 min wall clock) returns last-known status without raising — OAB-compatible.
- **Integration smoke test skipped in Phase 6c.** `GAMMA_API_KEY` is present in `.env`, but a real generation takes ~5 minutes and consumes API credits; can be run manually when needed.

#### Verified
- 450/450 unit tests green (+17 from Phase 6b 433: 4 Pydantic tests + 13 executor tests).
- Pyright 0 errors, ruff + format clean.

### Phase 6b — Guardrails (2026-04-21)

#### Added
- [Phase 6b design spec](docs/archive/phase-history/specs/2026-04-21-phase-6b-guardrails-design.md) + ADR-0018.
- `src/executors/guardrails.py` — `GuardrailsExecutor` calls the Phase 2 LLM provider framework as a safety classifier. Four checks (PII, moderation, jailbreak, hallucination), any subset enabled per node. Concurrent via `asyncio.gather`. Prompts frozen in source (spec §5). Response parsing: `first_word.upper().startswith("YES")`; ambiguous non-YES treated as NO (anti-false-positive bias).
- `src/engine/workflow.py` — `GuardrailsNodeData` tightened with explicit fields matching OAB `types.ts:86-106` (`piiEnabled`, `moderationEnabled`, `jailbreakEnabled`, `hallucinationEnabled`, `actionOnViolation`, `model`).
- Output convention: `_guardrails_result = {passed, checks_run, violations, message}` (for `if-else` branching) + `lastOutput` = human-readable summary.
- `GuardrailsNodeError` wraps LLM failures; `GuardrailViolationError` fires when `action_on_violation='block'` + any violation → execution `failed`.
- Integration test against real Anthropic (Claude Haiku) + real Neon: PII detection path.

#### Changed
- `action_on_violation='block'` → `GuardrailViolationError` → execution status `failed`. `'warn'` → pass-through with violations populated.
- Sentinel tests migrate: `guardrails`/`Phase 6` → `vector-db`/`Phase 6` across three test files (`test_registry`, `test_graph_builder`, `test_langgraph_executor`). Same precedent as Phase 5a's `user-approval` → `guardrails` migration.

#### Notes
- OAB shipped a placeholder (`lib/workflow/executors/tools.ts:80` — 4-word hardcoded bad-word list with `TODO: Integrate with content moderation APIs`). Composer's executor supersedes it with real LLM-based classification while matching OAB's output shape.
- Model falls back to `DEFAULT_MODEL = "anthropic/claude-haiku-4-5-20251001"` when not set on the node (matches `src/executors/agent.py`'s pattern). Users can pin a cheap/fast model when guardrails run hot.
- Prompts are NOT user-configurable — guardrails is a safety feature, deterministic + auditable. Users wanting custom rules should compose `agent` + `if-else`.

#### Verified
- 433/433 unit tests green (+16 from Phase 6a 417: 4 Pydantic tests + 12 executor tests).
- 1/1 integration test green against real Anthropic + real Neon on first try (no fix-ups needed).
- Pyright 0 errors, ruff + format clean.

### Phase 6a — Note + Join-Chunks (2026-04-21)

#### Added
- [Phase 6a design spec](docs/archive/phase-history/specs/2026-04-21-phase-6a-note-join-chunks-design.md).
- `src/executors/join_chunks.py` — `JoinChunksExecutor` concatenates a list of chunks (strings, or dicts with `content`/`metadata`) with configurable separator/prefix/suffix; optionally appends `[metadata: {json}]` per chunk. Output to `lastOutput`. Errors: missing variable / non-list value → `JoinChunksNodeError`; empty list → empty string.
- `src/engine/workflow.py` — `JoinChunksNodeData` tightened with explicit fields (replaces Phase 1 `config: dict[str, Any]` placeholder). Matches OAB `types.ts:132-137` aliases (`joinChunksVariable`, `joinChunksSeparator`, `joinChunksPrefix`, `joinChunksSuffix`, `joinChunksIncludeMetadata`).
- Integration test against real Neon: `start → set-state(list) → join-chunks → end`, asserts final `lastOutput`.

#### Notes
- OAB did NOT ship an executor for `join-chunks` (the type was declared in `types.ts` but unwired in `langgraph.ts`). Composer implements the behavior per the declared field semantics.
- `note` is visual-only; already skipped at graph-build time since Phase 1. The existing regression test at `tests/unit/engine/test_graph_builder.py:166` locks this behavior (inspects the compiled graph to confirm note nodes are NOT registered as LangGraph nodes).
- Phase 6a is the "local executor" sub-phase; 6b (guardrails), 6c (gamma-ai + arcade), and 6d (vector-db) add external-API integrations next.

#### Verified
- 417/417 unit tests green (+16 from Phase 5b baseline of 401: 12 executor tests + 4 Pydantic model tests).
- 1/1 integration test green against real Neon.
- Pyright 0 errors, ruff + format clean.

### Phase 5b — SSE streaming (2026-04-21)

#### Added
- [Phase 5b design spec](docs/archive/phase-history/specs/2026-04-21-phase-5b-sse-streaming-design.md) + ADR-0017.
- `src/engine/events.py` — `ExecutionEventBus` (in-process asyncio fanout, bounded per-subscriber queue with drop-oldest overflow) + `ExecutionEvent` frozen dataclass with typed `EventType` literal.
- `src/engine/events_wrapper.py` — `wrap_executor_with_events` applied inside `graph_builder.build_graph`. Every executor emits `node-start` / `node-complete` automatically (no per-executor changes).
- `src/engine/context.py` — new ContextVars `current_execution_id`, `current_event_bus`. Set by `LangGraphExecutor._prepare_compiled`; read by the node wrapper.
- `src/engine/langgraph_executor.py` — emits `status-change(running/completed/failed/waiting_approval)` on every transition, `approval-pending` on pause; closes the event stream on every terminal path. `__init__` gains optional `event_bus` parameter (default None for back-compat).
- `src/api/events.py` — `GET /executions/{id}/events` Server-Sent Events endpoint. Snapshot-on-subscribe (first frame is `status-change` with current DB status), 15s keepalive via SSE comment, auto-unsubscribe on client disconnect, bounded per-subscriber queue.
- `src/api/executions.py` — `POST /resume` now emits `approval-resumed` with `{node_id, decision}` synchronously (before the BackgroundTask).
- `src/storage/db.py` — `event_bus` attached to `app.state` in `prisma_lifespan` alongside the checkpointer; new `get_event_bus(request)` dependency.
- Integration test: full approved-path SSE stream against real Neon; asserts `approval-resumed`, `status-change(completed)`, and post-resume `node-start`/`node-complete` events.

#### Changed
- `LangGraphExecutor.__init__` accepts optional `event_bus` parameter (defaults to None for back-compat with existing tests).
- All executors participate in event emission via the graph-build-time wrapper — no per-executor edits needed.

#### Fixed
- Integration-test race caught by real Neon: `approval-pending` emits before the SSE subscriber's HTTP connection can establish. Snapshot-on-subscribe (spec §9) does not replay past events, so asserting on `approval-pending` in the integration test was racy. Revised assertions rely only on events guaranteed after the subscriber connects: `approval-resumed`, `status-change(completed)`, and post-resume node events. Commit `a6a4a98`.

#### Verified
- 401/401 unit tests green (+19 from Phase 5a baseline of 382).
- 3/3 integration tests green against real Neon: SSE approved path + approved + rejected (Phase 5a regression).
- Pyright 0 errors, ruff + format clean.

#### Deliberate design choices (see ADR-0017)
- In-process asyncio bus, not Postgres `LISTEN/NOTIFY` or Redis. Zero new infra; multi-worker fanout is a Phase 9 concern.
- SSE over WebSocket — stateless, plays with standard HTTP middleware, no new dependencies.
- Snapshot-on-subscribe: first frame is always `status-change` with current DB status. No event replay; DB remains authoritative for history via `GET /executions/{id}`.
- Bounded per-subscriber queue (128) with drop-oldest overflow: slow subscribers never stall the emitter. Stream is advisory; authoritative state lives in Postgres.
- Five event types only. LLM token streaming is a Phase 10 UI concern.
- Any authenticated user can subscribe in 5b (same as `/resume`). RBAC is Phase 7b+.

### Phase 5a — User-approval + interrupt/resume (2026-04-21)

#### Added
- [Phase 5a design spec](docs/archive/phase-history/specs/2026-04-21-phase-5a-user-approval-design.md) + ADR-0016.
- Prisma `Approval` table + `ApprovalDecision` enum (per-decision audit row; cascade-deletes with execution; indexed by `executionId` and `approverUserId`).
- `src/executors/user_approval.py` — `UserApprovalExecutor` calls LangGraph's `interrupt({node_id, prompt})` (reads `data.approval_message` alias `approvalMessage` for the prompt template); records `_approval_<node_id>` in variables on resume; `UserApprovalNodeError` for invalid decisions.
- `src/engine/graph_builder.py` — extends Phase 4b's conditional-edges pass with `user-approval` routing (branches `{approved, rejected}`); `_route_user_approval` reads `_approval_<node_id>` from variables.
- `src/engine/langgraph_executor.py` — detects pause via `compiled.aget_state(config).next` after `ainvoke` (see Fixed below); merges `_pending_approval_node` / `_pending_approval_prompt` into `variables`; new `resume(execution_id, decision)` method calls `compiled.ainvoke(Command(resume=decision))`; chained pauses re-mark `waiting_approval`.
- `POST /executions/{id}/resume` — accepts `{decision: 'approved'|'rejected', note?: str}`; 404 / 409 / 422 / 500 error paths; writes Approval row; flips status to `running` before scheduling the `BackgroundTasks` resume.
- Integration tests: approved path + rejected path (real Neon); assert `Approval` row contents + final variable state.

#### Changed
- Status transitions: `running → waiting_approval → running → completed|failed`. No new terminal status — the rejected branch completes normally.
- Sentinel tests migrate: `user-approval`/`Phase 5` → `guardrails`/`Phase 6` across three test files (graph_builder, langgraph_executor, executors/test_registry).
- `LangGraphExecutor` refactored: `_prepare_compiled` / `_mark_completed` / `_mark_waiting_approval` / `_mark_failed` / `_load_execution` helpers factor the shared prep + DB-update logic between `run()` and `resume()`.

#### Fixed
- One bug caught by real-Neon integration testing: LangGraph's `interrupt()` in current versions does NOT propagate `GraphInterrupt` out of `ainvoke` — the Pregel runtime catches it internally, persists the checkpoint, and returns cleanly. Our original `except GraphInterrupt` was dead code; every execution would have completed immediately, skipping the pause. Fix: inspect `compiled.aget_state(config).next` after `ainvoke`; extract pending interrupt payload from `snapshot.tasks[*].interrupts[*].value`. Same check applied to `resume()` for chained pauses. Commit `b07d8de`.

#### Verified
- 382/382 unit tests green (+18 from Phase 7a baseline of 364).
- 2/2 Phase 5a integration tests green against real Neon (approved + rejected paths).
- Prior regression tests unaffected (sentinel tests migrated cleanly; Phase 4b conditional-edges untouched).

#### Deliberate design choices (see ADR-0016)
- Checkpoint + resume (LangGraph `interrupt()` + `aget_state` pause detection), not blocking request or re-run-from-scratch. Pins no API workers; preserves side-effect correctness.
- `Approval` as a dedicated Prisma table, not inline JSON on `WorkflowExecution.variables`. Enables audit trail + future multi-approver workflows.
- Status flip to `running` happens BEFORE the `BackgroundTask`, so polling clients never observe stale `waiting_approval` while the resume is in flight.
- Rejected branch is ordinary graph routing — no special `"rejected"` top-level status. The decision lives on the `Approval` table.
- Any authenticated user may resume in 5a (dev-mode fallback returns `'dev'` per ADR-0015). RBAC (only the workflow creator / tagged approvers can resume) is Phase 7b+.

### Phase 7a — Deployment-mode toggle + auth middleware (2026-04-21)

Brought forward from Phase 7 because user-approval (Phase 5) needs authenticated user context. Phase 5 (user-approval + SSE) is re-sequenced to run next.

#### Added
- [Phase 7a design spec](docs/archive/phase-history/specs/2026-04-21-phase-7a-deployment-mode-design.md) + ADR-0014 + ADR-0015.
- Prisma `User` table + `UserRole` enum. Populated only in standalone deployments; embedded deployments leave it empty (userId strings come from IEP-signed JWT `sub` claims).
- `src/config.py` — `deployment_mode`, `iep_jwt_issuer`, `iep_jwks_url`, `iep_shared_secret`, `iep_ui_origin`, `bcrypt_rounds`.
- `src/security/auth.py` — `AuthError` + `get_current_user_id` FastAPI dependency with mode-aware dispatch (HS256 w/ Composer's `JWT_SECRET` in standalone vs HS256 w/ `IEP_SHARED_SECRET` in embedded) + dev-mode fallback (ADR-0015).
- `src/security/passwords.py` — bcrypt hash + verify helpers (cost factor from `bcrypt_rounds`).
- `src/api/auth_standalone.py` — `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/disconnect` (registered only in standalone).
- `src/api/auth_common.py` — `/auth/me` (registered in both modes; standalone returns User row, embedded returns JWT claims).
- Deps: `bcrypt>=4.0.0`, `email-validator>=2.0.0` (for Pydantic `EmailStr`).
- 7 new integration tests: standalone register→login→me→refresh lifecycle, duplicate-email 409, missing-auth probe; embedded correct-issuer 200, wrong-issuer 401, missing-header 401, bad-signature 401 — all pass against real Neon.

#### Changed
- `src/main.py` — mode-aware router registration + CORS allowlist + startup validation. Embedded mode with missing `IEP_JWT_ISSUER` or both of `IEP_SHARED_SECRET`/`IEP_JWKS_URL` refuses to boot with a clear RuntimeError.
- `src/engine/state.py` — `WorkflowStateDict` gains `user_id: NotRequired[str]`.
- `src/engine/langgraph_executor.py` — propagates `execution.userId` into initial state before `compiled.ainvoke`.
- Every route handler and executor that hardcoded `user_id="dev"` now declares `Depends(get_current_user_id)` or reads `state["user_id"]`. Only remaining `"dev"` literal in `src/` is the single ADR-0015 fallback inside `src/security/auth.py`.
- Phase 5 (user-approval + SSE) is re-sequenced to run after 7a.

#### Fixed
- One integration-test bug caught by running against real Neon: `@composer.test` emails rejected by `email-validator` (reserved TLD per IANA). Changed to `@example.com` (RFC 2606 reserved-for-examples).

#### Verified
- 364/364 unit tests green (+48 from Phase 4b baseline of 316).
- 7/7 Phase 7a integration tests green against real Neon.
- 6/6 regression check: prior Phase 1/4a/4b integration tests (start→end, if-else, while, HTTP→Extract→Set-State) continue to pass via ADR-0015 dev-mode fallback.

#### Deliberate design choices (see ADR-0014 + ADR-0015)
- Deployment mode read from env var at startup; no live-switch. Auth semantics differ too fundamentally between modes for live-flipping to be safe.
- Dev-mode fallback (`user_id="dev"` when no Authorization + `environment=development`) keeps existing integration tests working without JWT refactor. Production deploys (`ENVIRONMENT=production`) get no fallback; startup logs prominent WARN when fallback is active.
- 7a ships HS256 shared-secret path for IEP JWT verification; JWKS/RS256 is Phase 7b.
- Onboarding UI (standalone-mode register/invite flows) activates when `deployment_mode=standalone` — documented for Phase 10.
- Login returns uniform 401 on unknown email OR wrong password (no enumeration side channel).

### Phase 4b — Control-flow executors (if-else, while) (2026-04-21)

**Phase 4 is now complete overall.** Combined with Phase 4a, Composer can express any OAB workflow topology except user-approval (Phase 5).

#### Added
- [Phase 4b design spec](docs/archive/phase-history/specs/2026-04-21-phase-4b-control-flow-design.md) + ADR-0013.
- `WorkflowEdge.branch: str | None` field for conditional-edge labels (ADR-0013).
- `src/executors/if_else.py` — `IfElseExecutor` records the evaluated branch decision; actual routing done by the builder's closure.
- `src/executors/while_loop.py` — iteration-bounded loop with `max_iterations` cap (default 100); raises `WhileMaxIterationsError` on overflow. Per-loop iteration counter lives in `state.variables._while_iterations`.
- `graph_builder._branch_mapping` helper: validates edge-branch sets against required branches (exact match — no missing, no extras, no duplicates, no unknown names).
- `graph_builder._route_if_else` / `_route_while`: router closures that re-evaluate the condition fresh on each traversal.
- `graph_builder.build_graph` emits `add_conditional_edges` for if-else / while.
- Integration tests: two if-else routing workflows (true + false branch) + one while countdown — all run against real Neon without an LLM.
- Regression port: 4 OAB if-else behavioural-contract tests.

#### Changed
- `src/engine/workflow.py`: `WorkflowEdge` gains `branch: str | None = None`; `WhileNodeData` tightened (`condition: str | None = None`, `max_iterations: int = Field(default=100, alias="maxIterations")`).
- `src/engine/graph_builder.py`: `validate_workflow_shape` validates branch labels against source type; `build_graph` emits conditional edges after normal edges.
- `src/executors/_eval.py`: expanded scope with safe coercion functions (`int`, `float`, `str`, `bool`, `len`) so workflow authors can convert between types when template substitution stringifies values.
- Obsolete Phase-4 sentinel test `test_build_graph_rejects_conditional_edge_source` removed — if-else now ships; the `user-approval` sentinel test covers the unshipped-executor path.

#### Fixed
- Two bugs caught by running integration suite against real Neon (same verify-before-exit pattern as Phases 1, 2, 3a, 3b, 4a):
    - `_eval.py` was not catching `KeyError` / `IndexError` / `TypeError` / `ValueError` from simpleeval's subscript evaluator; they bubbled up past the `except` tuple. Now wrapped as `EvalError` uniformly.
    - `{{lastOutput}}` substitution stringifies int `lastOutput` into `"2"` when used in `set-state.stateValue`. Workflows that chain `set-state → while(variables['n'] > 0)` saw `TypeError: '>' not supported between instances of 'str' and 'int'`. Fixed by adding `int`/`float`/`str`/`bool` coercion functions to simpleeval's scope — workflow authors can now write `int(variables['n']) > 0` defensively. The substitution semantics themselves are unchanged (still returns str for single-template strings per Phase 2).

#### Deliberate design choices (see ADR-0013 + spec)
- Routing by edge label, not runtime inference from node-data fields. Single source of truth.
- Router closures evaluate condition fresh on each traversal (slight redundancy vs. reading from node_results, but deterministic; OAB does the same).
- No `break` / `continue` keywords in while body — chain an inner `if-else` routing to the exit target for early termination.

### Phase 4a — Linear Executors (http, set-state, transform, data-transform, extract) (2026-04-21)

#### Added
- [Phase 4a design spec](docs/archive/phase-history/specs/2026-04-21-phase-4a-linear-executors-design.md) + ADR-0012.
- `src/variable_substitution.py substitute_in_value` — recursive `{{...}}` over dict/list/str (keys untouched, non-str passthrough).
- `src/executors/_eval.py` — `simpleeval` wrapper, the single eval primitive (ADR-0012). Scope: `variables`, `lastOutput`, `node_results`, per-call `extra_names`. No builtins, no imports, no dunder access.
- `src/executors/http.py` — HTTP request node (JSON/text response, dot-path extraction, template substitution on URL/headers/body, 60s timeout, non-2xx → `HttpNodeError`).
- `src/executors/set_state.py` — writes templated values into `state.variables[stateKey]` and aliases as `lastOutput`.
- `src/executors/transform.py` — single `simpleeval` expression over state.
- `src/executors/data_transform.py` — map / filter / reduce with per-item `simpleeval` evaluation; reduce additionally exposes `acc` in scope.
- `src/executors/extract.py` — LLM structured-output extraction reusing Phase 2's `structured_invoke` + Phase 3b's LangSmith threading.
- Integration test: `Start → HTTP → Extract → Set-State → End` against real Neon + real Anthropic + public jsonplaceholder endpoint.
- Regression test: 3 OAB HTTP-node behavioural contract tests (JSON parsing, non-2xx failure, URL templating).

#### Changed
- `src/engine/workflow.py`: `HttpNodeData` gains `responsePath`; `DataTransformNodeData` tightened from stub `config: dict` to proper fields (`operation`, `collection`, `expression`, `itemVar`, `initial`); `ExtractNodeData` gains `input_text` + `model`.
- `src/engine/graph_builder.py`: five new side-effect imports for the new executors.
- Sentinel tests move from `http`/`Phase 4` → `user-approval`/`Phase 5` across three files (shipped as part of the http executor commit).

#### Fixed
- Integration-suite bug caught by running against real Anthropic: LangChain's `convert_to_openai_function` (called by Anthropic's `with_structured_output`) requires a top-level `title` key in the JSON schema. Added `"title": "Todo"` to the Phase 4a integration test's extract schema. Not an executor bug — schema authoring pattern — but worth documenting so workflow authors know to include `title` on extract schemas.

#### Deliberate deviations from OAB
- `transform` / `data-transform` use `simpleeval` Python expression syntax, not OAB's JS `vm.runInNewContext`. No arrow functions, no template literals, no `?.`. `EvalError` names the failing expression + cause for mechanical translation.
- `http` does not follow OAB's retry/backoff config; Phase 9 (hardening) can introduce it.
- `extract` runs on Phase 2's `structured_invoke`; the LangSmith config threading (Phase 3b fix #6) applies automatically.

### Phase 3b — MCP OAuth + the six hard-won fixes (2026-04-21)

#### Added
- [Phase 3b design spec](docs/archive/phase-history/specs/2026-04-20-phase-3b-mcp-oauth-design.md) + ADR-0011.
- Prisma `McpOAuthToken` + `McpOAuthState` tables (additive migration; `McpServer` unchanged).
- `src/mcp/oauth.py` — PKCE + state + resource derivation, `build_authorize_url`, `exchange_code_for_tokens`, `refresh_token`, `get_valid_access_token` (with service-account fallback for shared servers).
- `src/mcp/client.py` gains an optional async `auth_header_factory` hook — OAuth tokens refresh-on-use.
- `src/mcp/base.py` `McpToolProvider` OAuth branch: constructs a factory that calls `get_valid_access_token` per outbound request. Tokens never transit the client.
- REST endpoints: `POST /mcp-servers/{id}/oauth/authorize`, `GET /oauth/callback`, `POST /mcp-servers/{id}/oauth/disconnect`.
- `src/engine/context.py` gains `LangSmithConfig` + ContextVar; `LangGraphExecutor.run` sets it from Settings before `compiled.ainvoke`. `build_chat_model` wraps the returned model via `with_config` when tracing is enabled.
- Integration test against real Highspot MCP (seeded access token path — verifies server-side token retrieval + real MCP protocol end-to-end).
- Regression port: OAB's Highspot OAuth lifecycle spec — two tests asserting `resource` param on token exchange + refresh (the OAB multi-day debugging invariant).

#### Changed
- `McpToolProvider.__init__` now accepts `db: Any | None = None` + `user_id: str | None = None` as kwargs. Static-auth callers may omit both.
- `MCPClient.__init__` accepts `auth_header_factory` alongside the existing `auth_header` dict. Factory wins when both provided.
- `src/llm/providers.py build_chat_model` accepts `langsmith_config: LangSmithConfig | None`. When provided (and `tracing_v2` is True), wraps the model via `with_config`. Back-compat: `None` returns the raw model.
- `src/tools/base.py BuildContext` gains `langsmith_config: LangSmithConfig | None = None` field.
- `src/mcp/resolver.py` propagates `db + user_id` into `McpToolProvider` so the OAuth path's async factory can look up tokens.
- Phase 3a's sentinel test `test_provider_oauth_auth_not_implemented_in_3a` removed (OAuth has shipped).

#### Fixed
- OAB's six hard-won MCP fixes are now all in place in Composer: RFC 8707 `resource` on all four OAuth flows (3b, asserted on 4 separate unit tests + 2 OAB regressions), manual tool calling (3a), `inputSchema` camelCase (3a), server-side token retrieval (3b — tokens never transit the client), `isShared` + service-account token fallback (3a permissions + 3b OAuth token fallback), LangSmith config threaded (3b).
- Three Highspot-integration-test bugs caught by running against real Highspot + real Neon (same verify-before-exit pattern as Phases 1, 2, 3a): Prisma `Json?` wrapping on `.update()` (beyond the Phase 3a fix on `.create()`); `str.rstrip('/mcp')` strips char-set not suffix (replaced with `str.removesuffix`); `get_valid_access_token` treats `expiresAt=None` as never-expires (the integration test was simplified to seed a direct access token per user direction — real refresh coverage lives in unit + regression).

#### Verified
- All unit tests green: `ruff check`, `ruff format --check`, `pyright src tests` (strict), `pytest -m "not integration"` → 251 passed, 0 failed.
- OAB Highspot OAuth regression: 2/2 passing (both `resource` assertions green).
- Real-Highspot MCP stack: direct probe confirmed Composer's OAuth + MCP pipeline reaches Highspot's authentication boundary cleanly (JSON-RPC 401 "Invalid or expired token" — the token provided during verification had expired; stack itself is functionally correct).

### Phase 3a — MCP Infrastructure (Static Auth) (2026-04-20)

#### Added
- [Phase 3a design spec](docs/archive/phase-history/specs/2026-04-20-phase-3a-mcp-infrastructure-design.md) + ADR-0010.
- Prisma `McpServer` table (full OAB-faithful schema — `oauthConfig` and `isShared` columns in place for Phase 3b).
- `src/security/encryption.py` — AES-256-GCM helpers (shared primitive for 3a static tokens + 3b OAuth tokens).
- `src/mcp/client.py` — HTTP JSON-RPC + SSE MCP client (per-instance rpc-id counter).
- `src/mcp/schema_adapter.py` — `inputSchema` three-way fallback + URL template substitution.
- `src/mcp/base.py` — `McpToolProvider(ToolProvider)` — runtime-constructed per server row (ADR-0010).
- `src/mcp/resolver.py` — per-node resolution + permission checks (owner + isShared).
- `src/engine/context.py` — per-execution db ContextVar, set by `LangGraphExecutor.run` before `compiled.ainvoke`.
- `src/executors/mcp.py` — the `mcp` node type executor (standalone, no LLM in loop).
- `src/api/mcp_servers.py` — POST / GET / POST test-connection / DELETE endpoints.
- Integration tests: Agent+DeepWiki, Agent+Firecrawl MCP, `mcp` node standalone.
- OAB regression: `mcp-lifecycle.spec.ts` port.

#### Changed
- `src/tools/registry.py` → `resolve_tools_for_node` now delegates `mcp_server_ids` to `src.mcp.resolver`. The Phase-2 NotImplementedError stub is gone.
- `src/tools/base.py` `BuildContext` gains `db: Any | None = None`. Callers with MCP tools must populate it.
- `src/engine/langgraph_executor.py` sets `src.engine.context.set_current_db` before `compiled.ainvoke` so the Agent executor can dispatch MCP resolution.
- Phase-1 "unshipped executor" sentinel moves from `mcp` (now shipped) to `http` (Phase 4).
- **Deliberate deviation from OAB**: encryption format is `base64(nonce || ciphertext || tag)`, simpler than OAB's `salt:iv:authTag:ciphertext`. We don't derive the key (we use the raw 32-byte key from `ENCRYPTION_KEY` directly), so no salt. Documented in `src/security/encryption.py`.

#### Fixed
- Three bugs caught by running the integration suite against real Neon + real DeepWiki + real Firecrawl MCPs (same verify-before-exit pattern as Phases 1 + 2):
  - `src/api/mcp_servers.py` was passing raw `dict | None` for `headers` and a raw `list` for `tools` into Prisma `Json?` columns. Prisma rejected with `MissingRequiredValueError: value is required but not set`. Fixed by wrapping non-None values with `prisma.Json(...)` and omitting the key entirely when None (same `Json` wrapping lesson as Phase 1's fix in [src/api/workflows.py](src/api/workflows.py)).
  - DeepWiki + Firecrawl have **deprecated the `/sse` transport** in favor of streamable HTTP at `/mcp`. DeepWiki's `/sse` now returns HTTP 410 "SSE transport is deprecated"; Firecrawl returns 404. The 4 integration/regression tests were updated to use `/mcp` URLs.
  - `AgentExecutor` + `McpExecutor` hardcoded `user_id=None` in their `BuildContext` / `resolve_single_mcp_tool` calls, but the API creates `McpServer` rows with `userId='dev'` (anonymous per ADR-0005). The resolver's permission check then denied access. Both executors now pass `user_id='dev'` to match; Phase 7 will wire real `user_id` from auth middleware.

### Phase 2 — Agent Executor + Tool Provider Framework (2026-04-20)

#### Added
- [Phase 2 design spec](docs/archive/phase-history/specs/2026-04-20-phase-2-agent-executor-design.md) + ADR-0006, ADR-0007, ADR-0008, ADR-0009.
- `src/variable_substitution.py` — OAB-parity `{{...}}` template engine with prototype-pollution guard.
- `src/llm/providers.py` — `build_chat_model` dispatch for Anthropic/OpenAI/Google/Groq via LangChain.
- `src/llm/structured_output.py` — shared `structured_invoke` primitive (Agent now, Extract in Phase 4).
- `src/tools/base.py` — Tool Provider Framework: `ToolProvider` ABC, `AuthRequirement` (NoAuth/ApiKeyAuth/OAuthAuth), `ToolDefinition`, `BuildContext`, `HealthStatus`.
- `src/tools/registry.py` — `@register_tool_provider` decorator, `get_provider` / `list_providers` / `resolve_tools_for_node`.
- Four standard tool providers: Tavily (search), Serper (Google search), Firecrawl (scrape), Browserless (headless-browser fetch).
- `src/mcp/__init__.py` — skeleton package for Phase 3's McpToolProvider.
- `src/executors/agent.py` — Agent executor with full agentic loop (MAX_ITERATIONS=10), tool binding via `chat_model.bind_tools()`, structured output routing.
- CI updated with provider secrets (Anthropic/OpenAI/Google/Groq/Tavily/Serper/Firecrawl/Browserless/LangChain) pulled from GitHub Actions secrets.
- Per-provider integration tests (real LLMs) + Agent+Tavily integration test + OAB simple-agent regression port.
- `pytest-httpx` added as a dev dep for HTTP-tool unit tests.
- `.env.example` expanded with LLM provider + tool key placeholders and Phase-owner annotations.

#### Changed
- Phase 2 pulls Phase 3's agentic-loop architecture forward (per ADR-0006) so Phase 3 MCP becomes tool-registration, not executor-rewrite.
- Phase 2 pulls Phase 6's first standard-tool provider (Tavily) and three more (Serper/Firecrawl/Browserless) forward; Phase 6 remaining providers (Gamma, Arcade) follow the same template.
- Phase 2 pulls Phase 4's structured-output primitive forward (per ADR-0008) so Extract reuses it.
- `src/executors/agent.py` `DEFAULT_MODEL`: `claude-haiku-4-5-20251001` (was stale `claude-3-5-haiku-latest` during Phase 2 development; caught by real-API integration testing).
- **Deliberate deviation from OAB**: JSON output uses `with_structured_output(method="json_mode")` with provider-native schema enforcement (or `json.loads` fallback for schema-less asks), not OAB's naive `JSON.parse`. Rationale: Phase 2 spec §6; ADR-0008.

#### Fixed
- 3 pre-existing tests used `"agent"` / `"Phase 2"` as the unshipped-executor sentinel; updated to `"mcp"` / `"Phase 3"` (MCP is now the next unshipped executor).
- Stale LLM model names (caught by running the integration suite against real keys): `claude-3-5-haiku-latest` 404s, replaced with `claude-haiku-4-5-20251001`; `gemini-2.0-flash` blocked for new users, replaced with `gemini-2.5-flash`.

### Phase 1 — Execution engine core (2026-04-20)

#### Added
- [Phase 1 design spec](docs/archive/phase-history/specs/2026-04-20-phase-1-execution-engine-design.md) — architecture for the execution engine, Prisma schema additions, Pydantic models for all 18 node types, checkpointer design, API surface, test plan, phase-exit checklist.
- [Decisions log](docs/decisions.md) established with ADR-0001 through ADR-0005:
  - ADR-0001: LangGraph checkpointer — Prisma owns schema, thin custom saver.
  - ADR-0002: Workflow JSON schema — full OAB fidelity (all 18 node types modeled in Phase 1).
  - ADR-0003: Documentation runs in lockstep with development (four-document system + enforcement).
  - ADR-0004: Local dev Postgres — Neon only (supersedes Phase 0's dual-path guidance).
  - ADR-0005: Phase 1 API surface (3 endpoints) + JWT primitives as library code only.
- Prisma schema: four tables — `Workflow`, `WorkflowExecution`, `LangGraphCheckpoint`, `LangGraphCheckpointWrite`.
- Pydantic envelope for all 18 OAB node types (`src/engine/workflow.py`), discriminated on `type`.
- `WorkflowStateDict` TypedDict with reducers (merge_dict, last_wins, operator.add) mirroring OAB's Annotation.Root.
- Executor protocol + registry (`src/executors/base.py`) with phase-aware NotImplementedError for unshipped types.
- Start + End executors (Phase 1 subset of OAB's 18 executor types).
- Graph builder (`src/engine/graph_builder.py`): shape validation, reachability BFS, LangGraph StateGraph compilation.
- `PrismaCheckpointSaver` (`src/storage/checkpointer.py`) implementing BaseCheckpointSaver's four async methods.
- `LangGraphExecutor` orchestrator (`src/engine/langgraph_executor.py`): creates WorkflowExecution rows, drives graphs, persists terminal state.
- REST API: `POST /workflows`, `POST /executions`, `GET /executions/{id}`.
- JWT primitives (`src/security/jwt.py`): access + refresh token helpers, not wired to routes (ADR-0005).
- Prisma client lifecycle wiring via FastAPI `lifespan`; `get_db` + `get_checkpointer` dependencies.
- CI updated with Postgres 15 service, Prisma migrate step, and split pytest (unit vs integration marker).
- Integration test (`tests/integration/test_start_to_end.py`) exercising the full engine path end-to-end.
- Regression test harness (`tests/regression/`) with one OAB-ported start→end smoke test.

#### Changed
- README points at `docs/design/` and `docs/archive/phase-history/specs/` for design/spec/ADR docs.
- README stack table: corrected the real-time row to SSE (Phase 5) → WebSocket (Phase 9), matching the phased plan.
- `.env.example`: Neon-only `DATABASE_URL` format; added `TEST_DATABASE_URL` for integration tests.
- **Deliberate deviation from OAB behavior:** For a workflow with only `start → end` and no intermediate node, Composer's `finalOutput` equals the parsed input. OAB's `finalOutput` for the same shape defaults to `""` (because OAB's Start doesn't write `variables.lastOutput`). Rationale in [Phase 1 spec §7.1](docs/archive/phase-history/specs/2026-04-20-phase-1-execution-engine-design.md#71-srcexecutorsstartpy). The ported regression test (`tests/regression/test_oab_start_end.py`) asserts the Composer behavior; OAB-equivalent assertions would need adaptation when more OAB tests are ported in Phase 7.

#### Fixed
- `POST /workflows` and `POST /executions` were passing raw Python dicts/lists into Prisma `Json` columns. Prisma rejected them at runtime with `DataError: nodes should be of type Json`. All Json-column writes now wrap values with `prisma.Json(...)`. Caught by running integration tests against the real Neon Postgres dev branch rather than mocks.
- `PrismaCheckpointSaver` was passing raw `bytes` into Prisma `Bytes` columns (`checkpoint`, `metadata`, `value`). The rust query engine's JSON serializer rejected them with `TypeError: Type <class 'bytes'> not serializable`. All writes now wrap with `prisma.Base64.encode(...)`; the read path already handled both `Base64` objects and raw bytes.
- `tests/conftest.py` held a session-autouse fixture that required `TEST_DATABASE_URL`, which started skipping unit tests too when the fixture moved to the top-level conftest. Replaced with a `pytest_collection_modifyitems` hook that skips only tests marked `@pytest.mark.integration`.
- Duplicated `_get_db` FastAPI dependency in both `src/api/workflows.py` and `src/api/executions.py` consolidated to a single `get_db` in `src/storage/db.py` (made `Request` a real runtime import so FastAPI's parameter detection works).
- Integration/regression poll helpers now use `asyncio.get_running_loop()` instead of the deprecated `get_event_loop()` (silences DeprecationWarning under Python 3.12).

#### Removed
- `docker-compose.yml` (per ADR-0004). Local dev is Neon-only; integration tests in CI use a GitHub Actions Postgres service container.
- README "Offline fallback: local Postgres" section.

### Phase 0 — Scaffolding (2026-04-20)

#### Added
- Initial repo scaffold: FastAPI skeleton, Prisma schema placeholder.
- `pyproject.toml` with full dependency list (FastAPI, LangGraph, LangChain providers, Prisma, pytest, ruff, pyright).
- `/health` endpoint returns service metadata.
- CI workflow (lint + typecheck + tests).
- `.env.example` template.
- MIT License.
- README with setup instructions.

> Historical note: Phase 0 originally shipped a `docker-compose.yml` for local Postgres fallback. ADR-0004 (Phase 1) supersedes that decision; Neon is the sole dev path going forward.
