# Secrets and API keys

> **Audience:** anyone who develops, deploys or operates Composer.
> **Companion docs:** [configuration-reference.md](configuration-reference.md) (every variable), [llm-keys.md](llm-keys.md) (LLM keys in the Admin UI), [incident-response.md](incident-response.md) (the general incident lifecycle). Decision record: ADR-0044 in [`../decisions.md`](../decisions.md).

On 2026-12-09 a Google AI Studio (Gemini) API key that had been kept in a developer's local `.env` was stolen and used by someone else until the key was deleted. It was never committed to git and never shipped in an image or the frontend bundle, so the leak path is unknown. This page is the set of rules and safeguards that followed. They assume any key can leak, so each one aims to make a stolen key worth little, keep few copies of it, and make misuse obvious within the hour.

## Where secrets live

| Where | What goes there | Rules |
|---|---|---|
| **Google Secret Manager** (production project) | Every production secret: database URL, JWT, NextAuth and encryption keys, provider keys | Read by the Cloud Run runtime service account only. Never copied into an image, a build argument or a Cloud Run plain environment variable. |
| **Postgres `llm_api_keys`** (AES-256-GCM) | LLM provider keys set in Admin → Models & keys | See [llm-keys.md](llm-keys.md). |
| **GitHub Actions secrets** | Only what CI and the deploy workflow need | One key per purpose; never the same value as production. |
| **Local `.env` / `frontend/.env.local`** | Development keys only | Gitignored. Use keys made for local development, with low quotas, never production values. Prefer loading them when a command runs (Secret Manager or a password manager CLI) over leaving them in the file. |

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
