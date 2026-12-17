#!/usr/bin/env bash
# Keyless, least-privilege production identities for Composer (ADR-0045).
#
# Replaces the long-lived GCP_SA_KEY JSON key with GitHub OIDC + Workload
# Identity Federation, and the default compute service account (roles/editor)
# with one identity per job. Run by a project Owner, ONE PHASE AT A TIME, in
# order, checking each phase's result before the next. Every phase prints its
# commands and changes nothing unless APPLY=1:
#
#   scripts/gcp-keyless-bootstrap.sh <phase>            # print only
#   APPLY=1 scripts/gcp-keyless-bootstrap.sh <phase>    # run it
#
# Phases (docs/operations/gcp-cloud-run-setup.md "Keyless deploys" explains each):
#   1-wif           Workload Identity pool + GitHub provider bound to this repo
#   2-identities    builder, migrator, deployer bindings; runtime identities
#   3-secrets       migrator secret (Neon DIRECT endpoint), read from stdin
#   4-github        GitHub environments, smoke account variable/secret
#   -- merge the PR, let one release succeed end to end, then: --
#   5-strip-legacy  remove the broad roles left on old identities
#   -- release again: this one proves the narrow roles are enough, then: --
#   6-revoke-key    delete composer-deployer's JSON key(s) and GCP_SA_KEY
#
# Nothing here prints a secret value. Phase 3 reads the value from stdin.

set -euo pipefail

PROJECT_ID=composer-497608
PROJECT_NUMBER=1048110582195
REGION=us-central1
REPO=balajir2/composer
REPO_ID=1215648004        # gh api repos/balajir2/composer --jq .id
REPO_OWNER_ID=73162467    # gh api repos/balajir2/composer --jq .owner.id
POOL=github-actions
PROVIDER=composer-repo
AR_REPO=composer
QUEUE=composer-executions
BACKEND=composer-backend
FRONTEND=composer-frontend

SA_DOMAIN="$PROJECT_ID.iam.gserviceaccount.com"
BUILDER="composer-builder@$SA_DOMAIN"
MIGRATOR="composer-migrator@$SA_DOMAIN"
DEPLOYER="composer-deployer@$SA_DOMAIN"
BACKEND_RUNTIME="composer-backend-runtime@$SA_DOMAIN"
FRONTEND_RUNTIME="composer-frontend-runtime@$SA_DOMAIN"
TASKS="composer-tasks@$SA_DOMAIN"
DEFAULT_COMPUTE="$PROJECT_NUMBER-compute@developer.gserviceaccount.com"

POOL_PATH="projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL"
WORKFLOW_REF="$REPO/.github/workflows/deploy-gcp.yml@refs/heads/main"

# Secrets each runtime may read, matching deploy/cloudrun/*.toml [secrets].
BACKEND_SECRETS=(
  composer-database-url composer-jwt-secret composer-encryption-key
  composer-tavily-key composer-firecrawl-key composer-google-oauth-client-id
  composer-google-oauth-client-secret composer-google-picker-key
)
FRONTEND_SECRETS=(composer-nextauth-secret)

run() {
  printf '+'; printf ' %q' "$@"; printf '\n'
  if [ "${APPLY:-0}" = "1" ]; then "$@"; fi
}

# (repository id, GitHub environment) -> the only principal allowed to
# impersonate one identity. Binding on the environment name alone would let a
# provider added to this pool later, for another repository, match it too.
env_principal() { echo "principalSet://iam.googleapis.com/$POOL_PATH/attribute.repo_environment/$REPO_ID:$1"; }

phase_1_wif() {
  run gcloud iam workload-identity-pools create "$POOL" --project="$PROJECT_ID" \
    --location=global --display-name="GitHub Actions"
  # The condition is the trust boundary. Only tokens for THIS repository (by
  # immutable numeric id, so a renamed or re-created repo with the same name
  # does not match), from the deploy workflow file on refs/heads/main, for a
  # workflow_run or a manual dispatch, are accepted at all. Forks, pull
  # requests, other branches, tags and other workflows are rejected here,
  # before any service-account binding is considered.
  run gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
    --project="$PROJECT_ID" --location=global --workload-identity-pool="$POOL" \
    --display-name="composer deploy workflow" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id,attribute.repository_owner_id=assertion.repository_owner_id,attribute.ref=assertion.ref,attribute.workflow_ref=assertion.workflow_ref,attribute.environment=assertion.environment,attribute.event_name=assertion.event_name,attribute.repo_environment=assertion.repository_id + ':' + assertion.environment" \
    --attribute-condition="assertion.repository_id=='$REPO_ID' && assertion.repository_owner_id=='$REPO_OWNER_ID' && assertion.ref=='refs/heads/main' && assertion.workflow_ref=='$WORKFLOW_REF' && assertion.event_name in ['workflow_run','workflow_dispatch'] && assertion.environment in ['production-build','production-migrate','production-deploy']"
}

phase_2_identities() {
  for sa in composer-builder composer-migrator composer-backend-runtime composer-frontend-runtime; do
    run gcloud iam service-accounts create "$sa" --project="$PROJECT_ID" \
      --display-name="Composer ${sa#composer-} (ADR-0045)"
  done

  # Each CI identity is reachable only from its own GitHub environment.
  run gcloud iam service-accounts add-iam-policy-binding "$BUILDER" --project="$PROJECT_ID" \
    --role=roles/iam.workloadIdentityUser --member="$(env_principal production-build)"
  run gcloud iam service-accounts add-iam-policy-binding "$MIGRATOR" --project="$PROJECT_ID" \
    --role=roles/iam.workloadIdentityUser --member="$(env_principal production-migrate)"
  run gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER" --project="$PROJECT_ID" \
    --role=roles/iam.workloadIdentityUser --member="$(env_principal production-deploy)"

  # Builder: push images to the one Artifact Registry repository. Nothing else.
  run gcloud artifacts repositories add-iam-policy-binding "$AR_REPO" \
    --project="$PROJECT_ID" --location="$REGION" \
    --role=roles/artifactregistry.writer --member="serviceAccount:$BUILDER"

  # Migrator: read the one migrator secret (granted in phase 3, once it exists).

  # Deployer: create revisions and move traffic on the two services only, and
  # run them as the two runtime identities only. No IAM, secret or project roles.
  for svc in "$BACKEND" "$FRONTEND"; do
    run gcloud run services add-iam-policy-binding "$svc" --project="$PROJECT_ID" \
      --region="$REGION" --role=roles/run.developer --member="serviceAccount:$DEPLOYER"
  done
  for rt in "$BACKEND_RUNTIME" "$FRONTEND_RUNTIME"; do
    run gcloud iam service-accounts add-iam-policy-binding "$rt" --project="$PROJECT_ID" \
      --role=roles/iam.serviceAccountUser --member="serviceAccount:$DEPLOYER"
  done
  # Read-only: `gcloud run revisions describe` (digest check, diagnostics) is
  # checked at project/location level, not on the service.
  run gcloud projects add-iam-policy-binding "$PROJECT_ID" --condition=None \
    --role=roles/run.viewer --member="serviceAccount:$DEPLOYER"
  # Deploying an image reference requires the deployer to read it, too.
  run gcloud artifacts repositories add-iam-policy-binding "$AR_REPO" \
    --project="$PROJECT_ID" --location="$REGION" \
    --role=roles/artifactregistry.reader --member="serviceAccount:$DEPLOYER"

  # Backend runtime: its own secrets, enqueue on the one queue, mint the task
  # OIDC token as composer-tasks (actAs), write logs and metrics.
  for s in "${BACKEND_SECRETS[@]}"; do
    run gcloud secrets add-iam-policy-binding "$s" --project="$PROJECT_ID" \
      --role=roles/secretmanager.secretAccessor --member="serviceAccount:$BACKEND_RUNTIME"
  done
  run gcloud tasks queues add-iam-policy-binding "$QUEUE" --project="$PROJECT_ID" \
    --location="$REGION" --role=roles/cloudtasks.enqueuer --member="serviceAccount:$BACKEND_RUNTIME"
  run gcloud iam service-accounts add-iam-policy-binding "$TASKS" --project="$PROJECT_ID" \
    --role=roles/iam.serviceAccountUser --member="serviceAccount:$BACKEND_RUNTIME"

  # Frontend runtime: the NextAuth secret only.
  for s in "${FRONTEND_SECRETS[@]}"; do
    run gcloud secrets add-iam-policy-binding "$s" --project="$PROJECT_ID" \
      --role=roles/secretmanager.secretAccessor --member="serviceAccount:$FRONTEND_RUNTIME"
  done

  for rt in "$BACKEND_RUNTIME" "$FRONTEND_RUNTIME"; do
    for role in roles/logging.logWriter roles/monitoring.metricWriter; do
      run gcloud projects add-iam-policy-binding "$PROJECT_ID" --condition=None \
        --role="$role" --member="serviceAccount:$rt"
    done
  done
}

phase_3_secrets() {
  # Neon's DIRECT endpoint (host without -pooler), ideally for a dedicated role
  # that owns the schema. Paste it on stdin; it is never echoed.
  if [ "${APPLY:-0}" = "1" ]; then
    read -r -s -p "Neon direct (non-pooler) DATABASE_URL for migrations: " url; echo
    case "$url" in *-pooler.*) echo "refusing: that is the pooled endpoint" >&2; exit 1 ;; esac
    printf '%s' "$url" | gcloud secrets create composer-database-migrator-url \
      --project="$PROJECT_ID" --replication-policy=automatic --data-file=-
    unset url
  else
    echo "+ gcloud secrets create composer-database-migrator-url --data-file=- (value from stdin)"
  fi
  run gcloud secrets add-iam-policy-binding composer-database-migrator-url --project="$PROJECT_ID" \
    --role=roles/secretmanager.secretAccessor --member="serviceAccount:$MIGRATOR"
}

phase_4_github() {
  local me
  me=$(gh api user --jq .id)
  # `production`: the approval gate. Required reviewer, main only. Holds nothing.
  run gh api -X PUT "repos/$REPO/environments/production" --input - <<JSON
{"wait_timer":0,"prevent_self_review":false,
 "reviewers":[{"type":"User","id":$me}],
 "deployment_branch_policy":{"protected_branches":true,"custom_branch_policies":false}}
JSON
  # Job environments: main only. WIF binds one identity to each.
  for env in production-build production-migrate production-deploy live-providers; do
    run gh api -X PUT "repos/$REPO/environments/$env" --input - <<'JSON'
{"deployment_branch_policy":{"protected_branches":true,"custom_branch_policies":false}}
JSON
  done
  echo "Then, in the app, create a NON-admin standalone account for release smoke checks"
  echo "(no workflows of its own needed; must_change_password cleared), and:"
  echo "+ gh variable set PRODUCTION_SMOKE_EMAIL --env production-deploy --body <email>"
  echo "+ gh secret set PRODUCTION_SMOKE_PASSWORD --env production-deploy   # prompts; not echoed"
  echo "Move each live-provider key: gh secret set <NAME> --env live-providers, then"
  echo "gh secret delete <NAME> (repository level) — see docs/operations/secrets.md."
}

phase_6_revoke_key() {
  # Only after a keyless release has succeeded with the legacy roles removed
  # (phase 5), which proves the narrow roles alone are enough.
  local keys
  keys=$(gcloud iam service-accounts keys list --iam-account="$DEPLOYER" --project="$PROJECT_ID" \
    --managed-by=user --format='value(name.basename())')
  for k in $keys; do
    run gcloud iam service-accounts keys delete "$k" --iam-account="$DEPLOYER" \
      --project="$PROJECT_ID" --quiet
  done
  run gh secret delete GCP_SA_KEY --repo "$REPO"
}

phase_5_strip_legacy() {
  # The deployer's old project-wide roles (it deploys through service-level
  # run.developer and per-SA actAs from phase 2 now).
  for role in roles/run.admin roles/iam.serviceAccountUser roles/secretmanager.secretAccessor roles/artifactregistry.writer; do
    run gcloud projects remove-iam-policy-binding "$PROJECT_ID" --condition=None \
      --role="$role" --member="serviceAccount:$DEPLOYER"
  done
  # The default compute account no longer runs anything of Composer's.
  for role in roles/editor roles/secretmanager.secretAccessor roles/cloudtasks.enqueuer; do
    run gcloud projects remove-iam-policy-binding "$PROJECT_ID" --condition=None \
      --role="$role" --member="serviceAccount:$DEFAULT_COMPUTE"
  done
  # composer-tasks only signs OIDC tokens for Cloud Tasks/Scheduler calls; it
  # never creates tasks itself.
  run gcloud projects remove-iam-policy-binding "$PROJECT_ID" --condition=None \
    --role=roles/cloudtasks.enqueuer --member="serviceAccount:$TASKS"
  echo "Not automated (operator decision, see the compliance report): the App Engine"
  echo "default account composer-497608@appspot.gserviceaccount.com also holds roles/editor."
}

case "${1:-}" in
  1-wif) phase_1_wif ;;
  2-identities) phase_2_identities ;;
  3-secrets) phase_3_secrets ;;
  4-github) phase_4_github ;;
  5-strip-legacy) phase_5_strip_legacy ;;
  6-revoke-key) phase_6_revoke_key ;;
  *) sed -n '2,22p' "$0"; exit 2 ;;
esac
