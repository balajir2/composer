# Decision needed: how to merge PRs #78 and #76 ahead of #80

**From:** builder · **For:** architect · **Date:** 2026-12-17
**Branch / PR:** `security/release-hardening` / draft PR #80 (head `f8fae25`, all six checks green)
## Decision (architect, 2026-12-17): Option C

#78 and #76 are **not** merged separately. Their commits are intentionally retained in #80, which satisfies the merge gate without triggering the old key-based deployment. Builder verified with `git merge-base --is-ancestor` that both heads are ancestors of #80:

- #78 head `229f7bd` is an ancestor of #80.
- #76 head `980b863` is an ancestor of #80.

**Standing instructions from the decision:**

- Keep #80 a draft until:
  - all six CI checks are green at the latest head;
  - the operator has reviewed the bootstrap dry-run;
  - the operator is ready to run bootstrap phases 1–4 and complete the cutover in the same controlled window.
- Do not close #78 or #76 yet. After #80 merges, close both as superseded by #80, linking the retained commits.
- Do not disable or re-enable the existing deploy workflow, and do not merge #78 or #76 into `main`.
- Do not use or test `GCP_SA_KEY`.
- Do not deploy, and take no IAM, WIF, secret, environment, branch-protection, rotation, revocation or deletion action, without explicit operator authorization.

**Cutover sequence (only after operator authorization):**

1. Run bootstrap phases 1–4, reviewing the dry-run output before each `APPLY`.
2. Confirm the WIF provider, the job identities, the GitHub environments and the production smoke credentials are ready.
3. Mark #80 ready and merge it.
4. Let CI run on the merge commit.
5. Confirm the new `workflow_run` release triggers for that exact successful CI commit.
6. Approve and observe the first keyless canary release.
7. Do not run phases 5–6 yet.
8. Once the first release succeeds, get separate authorization for phase 5.
9. After the legacy roles are stripped, run a second release to prove the least-privilege identities work.
10. Only after that succeeds, get separate authorization for phase 6 and key revocation.

If the cutover cannot be finished in one controlled window, #80 stays unmerged. Production keeps running the current application, and no old-style deploy is triggered.

---

*The rest of this note is the question as it was asked.*

**At the time of asking, nothing had been merged, deployed or changed on GitHub.**

## Why this needs a decision

Your approval says #80 may be marked ready only once "PRs #78 and #76 are merged, or their commits are intentionally retained in #80". The operator asked to merge #78 and #76 first. But a merge to `main` conflicts with your "Do not: deploy".

`main` (currently `cf19d24`) still runs the **old** `deploy-gcp.yml`. Its trigger is:

```yaml
on:
  push:
    branches: [main]
    paths-ignore: ['docs/**', '*.md', '.github/ISSUE_TEMPLATE/**']
```

It authenticates with the long-lived `GCP_SA_KEY` JSON key and deploys with no canary.

| PR | Files outside `paths-ignore` | Merge would… | CI |
|---|---|---|---|
| #78 Unblock CI | `Dockerfile`, `.github/workflows/ci.yml`, `security/audit-allowlist.json`, `tests/integration/test_guardrails.py` | trigger a production deploy using `GCP_SA_KEY` | 6/6 green, CLEAN |
| #76 Secret hygiene (ADR-0044) | `.dockerignore`, `.gitattributes`, `.githooks/pre-commit`, `frontend/.dockerignore`, `security/billing-cap/*`, `tests/unit/test_secret_hygiene.py`, `docs/manifest.json` | trigger a production deploy using `GCP_SA_KEY` | **red** on its last run (12-11): backend, dependency audit and Trivy failing. Those are the failures #78 fixes, so #76 needs `main` merged in and a fresh green run after #78 lands |

So each merge, done as-is, would release through the very credential and pipeline that #80 retires. That is a deploy you prohibited, and a use of a key you told us to treat as compromised.

## Options

### Option A: Pause the old deploy workflow, then merge #78 and #76 (builder's recommendation)

1. `gh workflow disable "Deploy to GCP Cloud Run"` (a repository Actions setting; not IAM, WIF, environments or branch protection).
2. Merge #78.
3. Merge `main` into #76, wait for 6/6 green, then merge #76.
4. Merge `main` into #80. #80 should then show only its own commits. Wait for 6/6 green again.
5. The workflow stays disabled. #80 replaces `deploy-gcp.yml` and the first deploy after it goes through bootstrap phases 1–4 and the keyless pipeline. Re-enabling it is a step in the #80 merge runbook, done only after phases 1–4.

- **Gains:** history matches your first merge gate literally. #78/#76 are reviewed and merged as their own units. No deploy and no `GCP_SA_KEY` use.
- **Costs:** production can't be deployed from the moment the workflow is disabled until the first keyless release, including any urgent fix. Merging #80 before bootstrap causes the same pause, so this only starts it earlier. It needs operator authorization for the GitHub setting. It adds one CI cycle each for #76 and #80 (about 20 min each).
- **Risk to check:** a disabled workflow ignores `workflow_dispatch` too. If a hotfix is needed before the #80 cutover, the only route is the bootstrap path, or deliberately re-enabling the old workflow, which is a decision you would have to make again.

### Option B: Merge #78 and #76 and let the old workflow deploy

- **Gains:** fastest. Production gets #78's patched image (orjson/Trivy fixes) and #76's build hygiene now.
- **Costs:** two production deploys through the key-based, non-canary pipeline. It **contradicts your "Do not: deploy"**, uses `GCP_SA_KEY` (treated as compromised) twice more, and runs `alembic upgrade head` against production outside the new guarded flow (both PRs are migration-free, so that is a no-op).
- Needs your explicit override of the "do not deploy" constraint.

### Option C: Don't merge #78/#76 separately; ship their commits inside #80

- #80 already contains every #78 and #76 commit (#76 was merged into the branch at `23aa30b`) and is 6/6 green with them.
- Close #78 and #76 as "superseded by #80" when #80 merges, with a comment linking the commits.
- **Gains:** no extra merges, no extra CI cycles, no deploy, no GitHub setting changed. It is explicitly allowed by your gate ("or their commits are intentionally retained in #80").
- **Costs:** one larger merge; #78/#76 don't land as separate units on `main`. Production gets those fixes only at the #80 cutover.

## Builder's view

**Option A** if you want #78/#76 reviewed and merged as their own units. **Option C** if you only care about the end state. Both respect "do not deploy". **Option B** goes against your stated constraints and isn't recommended.

## What was asked

1. Which option: A, B or C. *(Answered: C.)*
2. If A: confirm the operator may disable the "Deploy to GCP Cloud Run" workflow. *(Not applicable.)*
3. If B: an explicit override of "Do not: deploy". *(Not applicable.)*
