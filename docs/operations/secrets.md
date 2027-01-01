# Secrets and API keys

> **Audience:** anyone who develops, deploys or operates Composer.
> **Companion docs:** [configuration-reference.md](configuration-reference.md) (every variable), [llm-keys.md](llm-keys.md) (LLM keys in the Admin UI), [incident-response.md](incident-response.md) (the general incident lifecycle). Decision records: ADR-0044 and ADR-0045 in [`../decisions.md`](../decisions.md).

On 2026-12-09 a Google AI Studio (Gemini) API key that had been kept in a developer's local `.env` was stolen and used by someone else until the key was deleted. It was never committed to git and never shipped in an image or the frontend bundle, so the leak path is unknown. This page is the set of rules and safeguards that followed. They assume any key can leak, so each one aims to make a stolen key worth little, keep few copies of it, and make misuse obvious within the hour.

## Where secrets live

| Where | What goes there | Rules |
|---|---|---|
| **Google Secret Manager** (production project) | Every production secret: database URL, JWT, NextAuth and encryption keys, provider keys | Read by the dedicated Cloud Run runtime service accounts (`composer-backend-runtime`, `composer-frontend-runtime`), each only its own secrets, pinned by version number in `deploy/cloudrun/*.toml`. Never copied into an image, a build argument or a Cloud Run plain environment variable. |
| **Postgres `llm_api_keys`** (AES-256-GCM) | LLM provider keys set in Admin → Models & keys | See [llm-keys.md](llm-keys.md). |
| **GitHub environment secrets** | `live-providers`: the provider keys for the live smoke tests (main only). `production-deploy`: the release smoke account's password. No Google credential anywhere: deploys use OIDC and Workload Identity Federation (ADR-0045) | One key per purpose; never the same value as production; low-quota keys for tests. |
| **GitHub repository secrets** | Nothing that pull-request CI or a fork-reachable workflow could read. Left here: `GOOGLE_PICKER_API_KEY` (public, built into the frontend) and the `TAVILY_API_KEY` and `FIRECRAWL_API_KEY` tool keys, which are to move to `live-providers`. `GCP_SA_KEY` was deleted on 2027-01-01 | Pull-request CI gets no provider key. |
| **Local `.env` / `frontend/.env.local`** | Development keys only | Gitignored. Use keys made for local development, with low quotas, never production values. Prefer loading them when a command runs (Secret Manager or a password manager CLI) over leaving them in the file. |

The `production` environment is the approval gate and holds no secrets. Protect `main` and the environments: a secret that a workflow on any branch can read is not protected.

**Never put a secret in a `NEXT_PUBLIC_*` variable.** Next.js bakes those into public JavaScript. The only exception is the Google Picker key, which is public by design; it must be restricted to the Picker API *and* to Composer's own website addresses (HTTP referrer restriction), so it is useless elsewhere.

**Google API keys:** every key is restricted to the APIs it needs, one key per environment (local, CI, production), and each project using a paid API has a hard request quota. Delete keys and projects nobody uses; Google AI Studio creates projects of its own (`gen-lang-client-*`) that are easy to forget.

## Safeguards in place

| Safeguard | Catches | Where |
|---|---|---|
| gitleaks over the full history | A secret in any commit, even one later deleted | CI job "Secret scan (gitleaks)", rules in `.gitleaks.toml` |
| gitleaks pre-commit hook | A secret before it is committed | `.githooks/pre-commit`, same rules as CI |
| GitHub secret scanning and push protection | Known provider tokens pushed to GitHub; providers such as Google are notified | Repository settings → Code security |
| Dependabot alerts and security updates | Vulnerable dependencies | Repository settings → Code security |
| Images contain no `.env` | Secrets baked into a container | `.dockerignore`; frontend image copies only the build output |
| Billing hard caps | Runaway spend in one project (its own cap) or across the billing account (the account cap), hours after the fact | Budget → Pub/Sub → `billing-cap` function; see below |

## Billing hard cap

Cloud Billing budgets publish their month-to-date cost (after credits) to one Pub/Sub topic several times a day. The `billing-cap` Cloud Function ([`security/billing-cap/`](../../security/billing-cap/)) receives each report and, once cost reaches that budget, detaches billing from the projects the budget covers, which stops their paid services:

- **A per-project budget** (its filter names projects) detaches only those projects. Every app project has one, at the same amount, named `Cap <amount>: <project-id>`.
- **The account-wide budget** (no project filter, named `Hard cap INR <amount>`) detaches every project on the account, Composer included. It is set below the sum of the project caps, so it usually acts first: it bounds the total, and the project caps stop one project running away inside it.
- **A new project** on the billing account is covered only by the account cap until it gets its own budget on the topic, and the function's service account needs `billing.projectManager` on it.
- **If the function cannot read a budget's scope** when that budget is reached, it detaches every project. It reads the scope on every report, not only when a budget is reached, and logs `budget <name> covers <projects>`, so a missing permission shows in the log at the first report.

- **It is a backstop, not a meter.** Billing data lags by hours, so a burst of abuse can run well past the budget before the cap acts. Per-request API quotas and request-count alerts are the fast protections; the cap limits the worst case.
- **Settings.** `DRY_RUN` (`true` logs the decision and changes nothing; `false` arms the cap) and `PROTECTED_PROJECTS` (comma-separated project IDs never detached; empty means every project is cut). Each report is logged at WARNING as `budget <name>: cost <x> of <y>` and `budget <name> covers <projects>`, so the figures and the scope behind every decision are on record.
- **The budget month starts at 08:00 UTC** on the 1st (Google bills on Pacific time). A budget amount changed on the 1st before then is still compared with the previous month's cost.
- **Raising the budget for a month** (for example after a fraud charge already counts against it): change the budget amount, and set it back when the next month starts.

### Restoring billing after the cap fired

Budget reports keep arriving while billing is off, and they queue on the function's Pub/Sub subscription carrying the amounts of that moment. When billing comes back, the function wakes within about ten minutes and acts on the whole queue, so re-linking alone gets undone, even after the budget has been raised. In order:

1. Raise the budget above the month's cost if that is why it fired (Billing → Reports shows cost after credits, which is what the budget compares).
2. Re-link billing on the project that hosts the function (Composer's production project) only.
3. Straight away, discard the queued reports: seek the function's Eventarc subscription (named `eventarc-<region>-billing-cap-...`) to the current time, with `gcloud pubsub subscriptions seek <subscription> --time=<now, UTC>` or the Pub/Sub API `:seek`.
4. Watch the function's log through its next report; once it logs a cost under the budget and detaches nothing, re-link the other projects.

## Set up a development machine

1. **Install gitleaks v8.30.0**, the version CI uses. On Windows, download `gitleaks_8.30.0_windows_x64.zip` from the gitleaks GitHub release, check it against `gitleaks_8.30.0_checksums.txt`, and put `gitleaks.exe` on your `PATH`. On macOS: `brew install gitleaks`.
2. **Turn on the hook** once per clone:
   ```bash
   git config core.hooksPath .githooks
   ```
   Without gitleaks installed the hook refuses the commit, so the check cannot be off by accident.
3. **Stop your editor keeping copies of secret files.** VS Code and editors built on it (Cursor, Antigravity, Windsurf) keep every saved version of a file in their local history, including `.env`. Add to your user settings:
   ```json
   "workbench.localHistory.exclude": {
     "**/.env": true,
     "**/.env.*": true,
     "**/*credentials*": true,
     "**/*.pem": true,
     "**/*.key": true
   }
   ```
   Then delete existing copies: each folder under `%APPDATA%\Code\User\History\` (macOS: `~/Library/Application Support/Code/User/History/`) has an `entries.json` naming the file it holds.
4. **Keep repos with `.env` files out of synced folders** (OneDrive, Dropbox, iCloud), and be deliberate about AI coding agents that run without confirmation: any tool that can read your files can read `.env`.

## When the pre-commit hook fires

It prints the rule, file and line, with the secret redacted.

- **A real secret:** remove it from the staged change (`git restore --staged <file>`, then edit). If it was ever committed, pushed or pasted anywhere, treat it as leaked and follow the next section.
- **A false positive** (a placeholder or test value): add the narrowest possible regex to the `[allowlist]` in `.gitleaks.toml`, with a comment saying why it is not a secret. Never allowlist a whole file or directory.

`git commit --no-verify` skips the hook. CI scans every commit again, so a skipped secret still fails the build, but by then it is in your branch history.

## When a key leaks or is abused

1. **Revoke first, investigate second.** Delete or disable the key at the provider (for Google: APIs & Services → Credentials). Spend stops only when the key stops working. Do not restore a deleted key afterwards.
2. **Replace it** with a new, restricted key in Secret Manager (production) or wherever it was used, and redeploy if a build argument changed.
3. **Rotate its neighbours.** Every secret stored next to the leaked one (same `.env`, same CI secret store, same machine) may have leaked with it.
4. **Find the scope.** For Google, Cloud Monitoring's `serviceruntime.googleapis.com/api/request_count` shows calls per hour, per API and per credential. Check every project on the billing account, not just the one you expect.
5. **Look for the path:** git history (`gitleaks git . --log-opts="--all"`), container images, the frontend bundle, CI logs, issues and pull requests, editor history, synced folders, chat tools.
6. **Ask the provider for a credit.** Google Cloud billing support handles fraudulent usage from compromised credentials; include the project, the key's ID, when it was revoked and the usage graph.
7. **Record it** in the CHANGELOG and, when a safeguard changes, in `docs/decisions.md`. Keep account numbers, project IDs and amounts out of this public repository.

## Credential inventory and rotation

Inventory as of 2026-12-17, from metadata only (names, versions, dates; no values). Project and account identifiers are in the repository's deploy files, not here.

### Credential classes

| Class | Owner / where it lives | Environment | Consumers | Rotate | Validate | Revoke |
|---|---|---|---|---|---|---|
| Deploy identity (`composer-deployer`, builder, migrator) | Google IAM, **no key** after bootstrap phase 6 (the old JSON key dates from 2026-05-27; its GitHub copy, `GCP_SA_KEY`, was deleted on 2027-01-01, but the key itself still exists in Google Cloud until phase 6) | `production-build`, `production-migrate`, `production-deploy` | `deploy-gcp.yml` jobs, one identity each | Nothing to rotate once keyless; cut over with the bootstrap script, then delete the key | One keyless release succeeds end to end | Disable the WIF provider, or remove the one environment binding; delete any user-managed key |
| Runtime identities (`composer-backend-runtime`, `composer-frontend-runtime`) | Google IAM | Cloud Run | The two services | Not applicable (no keys). Today both services still run as the default compute account, which holds Editor, project-wide Secret Accessor and Cloud Tasks enqueuer, until a release runs on the new identities and bootstrap phase 6 strips it | `gcloud run services describe` shows the new `serviceAccountName` | Remove a role or secret binding |
| Neon database password | Neon console; Secret Manager `composer-database-url` (pooled, v1) and `composer-database-migrator-url` (direct) | Production | Backend (pooled), migrator job (direct) | Reset the role's password in Neon, add a version to both secrets, bump both pins | `/ready` is 200, a release's `migrate` job connects | Reset the password (old URLs stop working at once) |
| `JWT_SECRET` | Secret Manager `composer-jwt-secret` (v1, never rotated) | Production | Backend | After the provider keys | Sign-in works; the old tokens are rejected | Disable the old version after the new one serves |
| `NEXTAUTH_SECRET` | Secret Manager `composer-nextauth-secret` (v1, never rotated) | Production | Frontend | With `JWT_SECRET` | Sign-in works | Disable the old version |
| `ENCRYPTION_KEY` | Secret Manager `composer-encryption-key` (v1 and v2 both **enabled**; production pins v2) | Production | Backend: everything encrypted at rest | Only with a re-encryption plan (below) | Admin → Models & keys **Test**; an MCP connection test | Disable v1 only after you have shown nothing in the database still needs it |
| Google OAuth client | Secret Manager `composer-google-oauth-client-id` and `-client-secret` (v1) | Production | Backend (Drive file triggers) | Create a new client secret in the Google console, add a version, bump the pin | A Drive connection round trip | Delete the old client secret in Google |
| Provider and tool keys used by the app | Secret Manager `composer-tavily-key`, `composer-firecrawl-key`, `composer-google-picker-key` (all v1); LLM provider keys in Postgres `llm_api_keys` (Admin → Models & keys) | Production | Backend | Per key at the provider, then add the version / set the key in the Admin UI | The tool or model **Test** or **Verify** button | Delete the key at the provider |
| Provider keys in GitHub (CI) | **`live-providers` environment** (main only): `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `GROQ_API_KEY`, new low-quota test keys of 2027-01-01 (the repository copies were deleted that day; the old OpenAI and Google ones had been rejected). Still repository secrets: `FIRECRAWL_API_KEY` and `TAVILY_API_KEY` (2026-04-20, used by the Firecrawl and Tavily live tests), and `GOOGLE_PICKER_API_KEY` (2026-07-18, a deploy build argument). `BROWSERLESS_API_KEY`, `LANGCHAIN_API_KEY` and `SERPER_API_KEY` were deleted on 2027-01-01: no live test used them | LLM keys in `live-providers`; tool keys to move there | Live provider smoke only; pull-request CI gets none | Create a new, low-quota key per provider; load it into `live-providers`; delete the repository copy | The live smoke run passes | Delete the key at the provider |
| Release smoke account | App user (non-admin); `PRODUCTION_SMOKE_EMAIL` variable and `PRODUCTION_SMOKE_PASSWORD` secret | `production-deploy` | `src.release.cloudrun` | Change the password in the app and in the environment secret | The next release's login check | Deactivate the user |
| Other GCP identities | `composer-tasks` (Cloud Tasks / Scheduler OIDC; holds an `enqueuer` role it does not need), App Engine default account (Editor), billing-cap account (unrelated) | Production | Cloud Tasks, Scheduler | Not applicable (no keys) | n/a | Remove the extra roles |

GitHub repository variables `CLOUD_TASKS_SERVICE_ACCOUNT`, `COMPOSER_API_URL` and `COMPOSER_FRONTEND_URL` are not secrets.

**`GOOGLE_API_KEY` in GitHub (2026-04-20) predates the 2026-12-09 theft.** Treat it as compromised: delete it at Google first, make a new restricted key, and do not reuse the old value anywhere. The other April keys sat in the same store for the same period; rotate them too, even though nothing points at them.

### Rotation means a new version, a pinned number and a release

For every Secret Manager secret:

1. Add a new version: `gcloud secrets versions add <secret> --data-file=-` (from stdin or a file you delete straight after; never on a command line).
2. Open a pull request that changes the pinned number in `deploy/cloudrun/backend.toml` or `frontend.toml` (for example `composer-jwt-secret:1` to `:2`). Releases never use `latest`, so nothing changes until this is merged and released.
3. Release (approve), then validate with the check in the table above.
4. **Disable** the old version (`gcloud secrets versions disable`). It can be re-enabled if something was missed.
5. After a quiet period, **destroy** it (`gcloud secrets versions destroy`). Destroyed versions are gone.

The migrator reads `composer-database-migrator-url`, pinned in the `[migrator]` table of `backend.toml`; its pin moves the same way.

### Order

1. **Revoke what leaked first** (see the next section), before anything else: spend and access stop only when the credential does.
2. **Deploy credential.** Run the keyless bootstrap ([gcp-cloud-run-setup.md](gcp-cloud-run-setup.md#step-5--keyless-deploys-github-actions)), let a release succeed, then phases 5 and 6. This removes `GCP_SA_KEY` and the Editor-level runtime account.
3. **Provider and tool keys**, starting with `GOOGLE_API_KEY`, then the rest of the April set, then the Secret Manager ones. Move live-test keys into `live-providers` and delete the repository copies.
4. **Neon password.** Reset it, add versions to `composer-database-url` and `composer-database-migrator-url`, bump both pins, release.
5. **Google OAuth client secret.** Existing Drive connections keep working with the new secret; check one.
6. **`JWT_SECRET` and `NEXTAUTH_SECRET`**, together, at a quiet time. Rotating `JWT_SECRET` invalidates every session and every issued token: all users must sign in again, and clients holding a JWT fail until they do. Rotating `NEXTAUTH_SECRET` signs everyone out of the frontend. Tell users first. Signed links in emailed approve/reject messages that use the same secret also stop working. Check there is no emergency sign-in path left on: `ENVIRONMENT` must stay `production`.
7. **`ENCRYPTION_KEY`**, last, and only with the plan below.

### `ENCRYPTION_KEY` needs a re-encryption plan

Do **not** just add a version and bump the pin. The app reads exactly one key (`src/security/encryption.py`: AES-256-GCM, the stored value is `base64(nonce || ciphertext || tag)` with no key id), so data written under the old key fails to decrypt under the new one. Everything below stays unreadable until it is re-encrypted:

- `llm_api_keys.encrypted_key` (provider keys set in the Admin UI)
- MCP server and OAuth records: `encrypted_access_token`, `encrypted_refresh_token`, sensitive custom-header values and the OAuth `clientSecret` (stored with the `enc:v1:` marker inside JSON)
- Cloud-storage (Google Drive) OAuth `encrypted_access_token` and `encrypted_refresh_token`
- Jira API tokens stored in workflow node definitions (marker-prefixed, inside the workflow JSON)

A plan has to contain:

1. **A written inventory** of every place above (grep for `encrypt(` and the marker prefixes in `src/`), checked against the schema at the time, since a new feature may have added one.
2. **A tested restore path first**: a Neon point-in-time restore point or branch taken immediately before, and the old key version kept enabled throughout.
3. **A re-encryption job** that holds both the old and the new key, decrypts each value with the old key and writes it back encrypted with the new one, in one transaction per table, with a dry run that only counts rows the old key can decrypt, and a verify pass that decrypts every row with the new key. This job does not exist in the repository today; write it as a reviewed script before the day, with tests on synthetic data. Inline JSON values need the marker handling the app uses.
4. **A write freeze**: while the job runs, nothing may write encrypted values with the old key. Rows written after the job read them would be lost to the new key; plan a short window (or deploy the new key's revision first so new writes already use it, then migrate old rows).
5. **The order:** add the new `composer-encryption-key` version; run the re-encryption; bump `ENCRYPTION_KEY` in `backend.toml` by pull request; release; verify (Admin → Models & keys **Test**, an MCP connection test, a Drive round trip); disable the old version; destroy it after a quiet period.
6. **Fallback for a small data set:** it can be simpler to switch keys and re-enter the few LLM keys and re-authorise the MCP and Drive connections. Say so in the plan and count what would be lost.

Open question for the operator: `composer-encryption-key` has two enabled versions and production pins v2. Establish whether any stored value was still written under v1 before disabling it; until you can show nothing needs v1, leave it enabled.
