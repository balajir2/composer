# Production database credential exposed during the keyless bootstrap

> **Status (2026-12-18):** Contained. The Neon `neondb_owner` password was rotated. Secret versions holding the old password are disabled (not destroyed) and must not be re-enabled.

This record deliberately contains no URLs, passwords, endpoint identifiers or other secret values.

## Summary

During bootstrap phase 3 of the keyless-release work (ADR-0045), the operator created the migrator database secret by entering the Neon direct connection string at a hidden prompt. Immediately afterwards, the same connection string, password included, was pasted by mistake into the builder's chat and into a PowerShell prompt.

The string named an unused database (the leftover Prisma shadow database). But a Neon password belongs to the role on the branch, so it also opened the production database. The credential was treated as compromised.

The response:
- the password was reset in Neon;
- new versions of both database secrets were added, and an unchanged backend revision was deployed so it picked up the new password;
- after readiness checks passed, the old secret versions were disabled.

There was no evidence of misuse. The exposure lasted about 12 minutes, and the backend was degraded for about a minute during the switch.

## Timeline (UTC, 2026-12-18)

| Time | Event |
|---|---|
| 09:15 | Phase 3 creates `composer-database-migrator-url` v1 through the hidden prompt |
| ~09:15 | The connection string is pasted into the chat and a PowerShell prompt by mistake; the builder flags it as a credential exposure |
| ~09:20 | The operator confirms the string's endpoint is the production branch, so the production credential is treated as compromised; rotation authorized |
| ~09:26 | `neondb_owner` password reset in Neon (backend errors on new connections begin) |
| 09:26:55 | `composer-database-url` v2 added (new password; same endpoint type as before) |
| 09:27:02 | `composer-database-migrator-url` v2 added (direct endpoint, database `neondb`) |
| 09:27:09 | Unchanged `composer-backend` revision created with no traffic; `/ready` on its tag URL returns 200 |
| ~09:28 | 100% of traffic moved to the new revision; tag removed; public `/ready` returns 200 (degradation ends) |
| ~09:28 | v1 of both secrets disabled |
| later | Builder verifies metadata only: both secrets at v2 enabled and v1 disabled, per-secret access unchanged, `/ready` 200. #80's manifest pins move from `:1` to `:2` (architect-approved) |

## Customer impact

The backend could not open new database connections for about a minute, between the password reset and the traffic move. Requests in that window could fail, and workflow steps could retry under the bounded-attempt policy. No data was lost. There was no evidence that the exposed credential was used: it was valid for about 12 minutes after exposure, and only the operator's own session and logs held it.

## Root cause

**Trigger:** the clipboard still held the connection string after the hidden prompt, and it was pasted into the next prompt.

**What allowed the trigger to matter:**
1. **One role with one password** serves the application and migrations, so any slip with a migration URL exposes the application credential.
2. **A password is per role per branch.** The wrong database in the string did not limit the damage, and that was not obvious at the time.
3. **Interactive hand-entry of credentials** across tools (Neon console → clipboard → terminal prompt) leaves the value on the clipboard with no automatic clearing.

## Why didn't we catch it sooner?

It was caught immediately: the builder recognised the credential in the chat and stopped work before taking any other step. The one delay was confirming whether the exposed endpoint was production (a few minutes, done privately by the operator).

## Action items

| # | Action | Owner | Status |
|---|---|---|---|
| 1 | Rotate `neondb_owner`; new versions of both database secrets; disable the old versions | Operator | Done 2026-12-18 |
| 2 | Pin #80's manifests to `composer-database-url:2` and `composer-database-migrator-url:2` | Builder | Done in #80 |
| 3 | Never re-enable v1 of either secret. Destroy them only after the first keyless release has succeeded on v2 and the architect approves. | Operator | Open |
| 4 | Remove the leaked line from the operator's shell history and update any local `.env` that used the old password | Operator | Requested |
| 5 | Consider a dedicated migration role separate from the application role, so a migration-credential slip no longer exposes the application credential | Architect / operator | Proposed |
| 6 | Credential changes go through reviewed procedures, not ad hoc scripts (architect decision). The rotation script's guard compared CLI output containing Windows line endings, and nearly disabled the new version; gcloud rejected the malformed request. | Builder | Adopted |
| 7 | Clear the clipboard after entering any credential at a hidden prompt; never paste credentials into chat tools | Operator | Adopted |

## What went well

- **Immediate detection and stop:** no further steps ran on a possibly-compromised credential.
- **Values stayed private:** the operator entered the new connection strings at hidden prompts that passed them only on stdin. The builder never saw a value.
- **Every change had a gate:**
  - the new URLs were checked (production endpoint, correct database, endpoint type, password actually changed) before any secret changed;
  - the new revision was tested on a tag URL before it received traffic;
  - the old versions were disabled only after public readiness passed.
- **Reversible steps:** versions were disabled, not destroyed, and the deployed revision used the same image and configuration.
- **Fail-closed release design:** #80's explicit secret-version pins meant the stale pins would have stopped the first keyless release in its migrate step, rather than releasing on a revoked credential.
