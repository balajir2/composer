# LLM Keys Management

**Audience:** platform ops/SRE. Covers the full lifecycle of LLM API keys in Composer: where they
live and how to set and rotate them. Composer's actual production deployment is **GCP Cloud Run**
(see [gcp-cloud-run-setup.md](gcp-cloud-run-setup.md)), which reads keys directly from Postgres —
the `--target vercel` sync described below is an optional, secondary distribution channel, only
relevant if you're also running Vercel-hosted infrastructure that needs these values as env vars
(see [vercel-setup.md](vercel-setup.md)). It is not part of the Cloud Run path.

---

## 1. How the system works

```
Ops machine
  composer keys set anthropic sk-ant-...
          │
          ▼
  Postgres llm_api_keys table
  (AES-256-GCM encrypted, key prefix stored for display)
          │
          ├─── read directly at app startup + on every Admin UI update ───▶ Composer FastAPI app
          │                                                                  (Cloud Run — primary path)
          │
          └─ optional ─▶ composer keys sync --target vercel ─▶ Vercel environment variables
                          (only if you also run Vercel-hosted infra that needs these as env vars)
```

**Key points:**

- Postgres is the single source of truth for all LLM keys.
- The running app does not query Postgres for keys on every provider call. At startup it syncs
  encrypted DB keys into in-process settings; successful Admin UI updates also refresh those
  in-process settings immediately for the current app instance. On Cloud Run, other replicas pick
  up the new value the next time they boot (scale-to-zero and autoscaling churn make this happen
  naturally; no manual redeploy is required to propagate a key change).
- `composer keys sync --target vercel` and Vercel env vars are **optional** — only needed if some
  part of your deployment reads these values as Vercel env vars. They are never edited directly in
  the Vercel UI during normal operations.
- Keys are encrypted at rest using AES-256-GCM with `ENCRYPTION_KEY` (same mechanism as MCP OAuth
  tokens). Only the first 6 characters of the plaintext key (the `keyPrefix`) are stored
  unencrypted for display.
- The admin HTTP endpoints (`/admin/llm-keys`) and the CLI both decrypt in memory; the plaintext
  key is never stored outside the encrypted column.

---

## 2. Supported providers

Fourteen providers are recognized. The `composer keys` CLI and the `/admin/llm-keys/{provider}` endpoint
accept these exact lowercase strings:

| Provider string | Env var synced to Vercel |
|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` |
| `openai` | `OPENAI_API_KEY` |
| `google` | `GOOGLE_API_KEY` |
| `groq` | `GROQ_API_KEY` |
| `deepseek` | `DEEPSEEK_API_KEY` |
| `qwen` | `QWEN_API_KEY` |
| `langsmith` | `LANGCHAIN_API_KEY` |
| `tavily` | `TAVILY_API_KEY` |
| `firecrawl` | `FIRECRAWL_API_KEY` |
| `serper` | `SERPER_API_KEY` |
| `browserless` | `BROWSERLESS_API_KEY` |
| `gamma` | `GAMMA_API_KEY` |
| `resend` | `RESEND_API_KEY` |
| `typesafe` | `TYPESAFE_API_KEY` |

Passing any other provider string returns HTTP 422 (API) or a CLI error.

### Resend key and domain notes

Composer only sends email through Resend; it does not need permission to manage Resend resources.
Prefer a Resend **Sending access** key restricted to the verified sending domain. Full access works,
but grants more permission than Composer requires.

When the admin UI tests a sending-only Resend key, Resend blocks domain listing and returns a
`restricted_api_key` response. Composer treats that as success and shows:
`Resend sending-only key accepted; domain listing is restricted.`

For delivery, the Email node's `From` address must use a domain verified in Resend and allowed by
the key, such as `reports@example.com` when `example.com` is verified. `To` can be any permitted
recipient under the Resend account's plan, but `From` cannot be `gmail.com` or another domain the
account does not control.

---

## 3. `composer keys` CLI reference

The CLI is available after installing the Composer package (`uv sync --all-extras`). Run from the
repo root with `DATABASE_URL` set in the environment (or in `.env`).

### List all keys

```bash
composer keys list
```

Output (one line per key, or `(no keys set)`):

```
  anthropic        sk-ant...  (updated 2026-04-22 10:00:00+00:00)
  openai           sk-12a...  (updated 2026-04-21 09:30:00+00:00)
```

Only the prefix is shown — never the full key.

### Set (or update) a key

```bash
composer keys set <provider> <value>
```

Example:

```bash
composer keys set anthropic sk-ant-api03-abc123...
```

To avoid the key appearing in shell history, pipe it from stdin:

```bash
cat /path/to/anthropic-key.txt | composer keys set anthropic -
```

This upserts the `llm_api_keys` row for the provider. It does not automatically sync to Vercel.

### Delete a key

```bash
composer keys delete <provider>
```

Example:

```bash
composer keys delete serper
```

Deletes the row from Postgres. The Vercel env var is not removed until you run `sync --prune`.

### Sync to Vercel (optional — only if you run Vercel-hosted infra)

Not part of the Cloud Run deployment path. Skip this unless something in your deployment reads LLM
keys as Vercel env vars (e.g. a Vercel-hosted frontend that needs them, or a component described in
[vercel-setup.md](vercel-setup.md)).

```bash
composer keys sync --target vercel
```

Requires `VERCEL_API_TOKEN` and `VERCEL_PROJECT_ID` in the environment:

```bash
VERCEL_API_TOKEN=... VERCEL_PROJECT_ID=prj_... composer keys sync --target vercel
```

Or set them in `.env` (dev machine only; never commit these to the repo).

The sync:
1. Reads all rows from `llm_api_keys`, decrypts each key.
2. Maps each provider to its env var name (see table in §2).
3. Upserts the env var in Vercel for `production` + `preview` environments.
4. Prints a summary line (it posts every key each time, so it does not distinguish added from unchanged):

```
sync summary: posted=['ANTHROPIC_API_KEY', 'OPENAI_API_KEY'], pruned=[]
```

**After every sync, trigger a Vercel redeploy** so the running app picks up the new values (Vercel
injects env vars at build time, not dynamically at request time):

```bash
npx vercel --prod --force
```

### Sync with prune

```bash
composer keys sync --target vercel --prune
```

`--prune` removes Vercel env vars for providers that exist in Vercel but have been deleted from
Postgres. Without `--prune`, deleted Postgres rows leave stale Vercel vars in place (harmless but
messy). `--prune` only removes the recognized provider env vars listed in §2; it does not touch unrelated
Vercel env vars.

---

## 4. Admin HTTP API reference

All endpoints require `role = admin`. Use `Authorization: Bearer <admin-jwt>`.

| Method | Path | Effect |
|---|---|---|
| `GET` | `/admin/llm-keys` | Returns `[{provider, keyPrefix, updatedAt}]` — never plaintext |
| `GET` | `/admin/llm-keys/{provider}` | Single key metadata; 404 if not set |
| `PUT` | `/admin/llm-keys/{provider}` | Body `{"value": "sk-..."}`. Upsert. 422 on unknown provider |
| `DELETE` | `/admin/llm-keys/{provider}` | 204 on success; 404 if not set |

To obtain an admin JWT, log in as an admin user: `POST /auth/login` → use `access_token`.

---

## 5. Key rotation runbook

Use this procedure when rotating an LLM provider key (e.g., Anthropic rotated your key, or you are
doing a scheduled rotation).

1. **Obtain the new key** from the provider's console.

2. **Set the new key in Postgres:**
   ```bash
   composer keys set anthropic sk-ant-new-key-value...
   ```
   This immediately refreshes the in-process settings on whichever instance served the `composer
   keys set` call (or the Admin UI request, if set that way) — no further step is required for the
   Cloud Run deployment. Other Cloud Run replicas pick up the new value the next time they boot.

3. **Verify the running app uses the new key:**
   - Watch LangSmith or Cloud Run logs for a test execution.
   - Or hit `GET /admin/llm-keys/anthropic` to confirm the `keyPrefix` changed.

4. **Revoke the old key** in the provider's console once the new key is confirmed working.

**Only if you also run Vercel-hosted infra** that reads these keys as env vars (see
[vercel-setup.md](vercel-setup.md)): additionally sync and redeploy so that infra picks up the new
value too —

```bash
VERCEL_API_TOKEN=... VERCEL_PROJECT_ID=prj_... composer keys sync --target vercel
npx vercel --prod --force
```

Total downtime: zero. The old key continues to work until the new one is set; on the Vercel side (if
applicable) the new key takes over atomically on the next redeploy/cold-start.

---

## 6. Emergency key revocation

If a key is leaked and must be revoked immediately:

1. **Revoke in the provider's console first.** This takes effect immediately regardless of Vercel.

2. **Delete from Postgres:**
   ```bash
   composer keys delete anthropic
   ```

3. **Sync with prune to remove from Vercel:**
   ```bash
   composer keys sync --target vercel --prune
   ```

4. **Redeploy:**
   ```bash
   npx vercel --prod --force
   ```

5. **Set the new replacement key** (from the provider) and re-sync once obtained.

After step 1, existing Vercel instances still have the revoked key in their environment, but calls
to the provider will fail (provider-side revocation is immediate). After the redeploy (step 4), the
revoked key is removed from Vercel entirely.

---

## 7. Troubleshooting

### Postgres has a key; Vercel does not

Run `composer keys sync --target vercel`. This is the normal outcome after adding a new key before
the first sync.

### Vercel has a key; Postgres does not

This can happen if a key was manually added to Vercel or if the Postgres row was deleted without
`--prune`. Options:
- Add the key back to Postgres: `composer keys set <provider> <value>`, then sync.
- Remove the stale Vercel var: `composer keys sync --target vercel --prune`.

### sync fails with 401 from Vercel

`VERCEL_API_TOKEN` is expired or has insufficient scope. Create a new token in Vercel →
**Account Settings** → **Tokens** (needs `project:write` scope) and update your `.env`.

### sync fails for some providers but succeeds for others

`composer keys sync` stops at the first Vercel error and exits non-zero, so keys later in the list may not have been posted. Check the output — Vercel API rate limits or transient errors are the usual cause. Re-running the sync is safe; it is idempotent.

### App starts up with empty provider key

`get_settings()` is populated from env vars and the encrypted DB key sync. If the row is missing or
empty in Postgres, the app starts without error but requests that invoke that provider fail. Set the
key with `composer keys set <provider> <value>` — no restart needed on Cloud Run (see §1). If
you're also running Vercel-hosted infra with a stale `ANTHROPIC_API_KEY` env var, sync and redeploy
that separately.

---

## Cross-references

- [vercel-setup.md](vercel-setup.md) — where VERCEL_API_TOKEN/VERCEL_PROJECT_ID are configured
- [postgres-setup.md](postgres-setup.md) — Neon provisioning, ENCRYPTION_KEY setup
- [admin-operations.md](admin-operations.md) — admin promotion (required to use the HTTP API)
- [monitoring.md](monitoring.md) — LangSmith for verifying key-in-use
