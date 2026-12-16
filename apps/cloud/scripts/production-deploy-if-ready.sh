#!/usr/bin/env bash
# Run only in the dedicated, clean KiCad Cloud production Git worktree.
# Outbound GitHub polling; no public deploy webhook, SSH port or new secret.
set -euo pipefail
# Re-enter through the fixed launcher, which retains the kernel lock FD.
lease_script=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/production-deployment-lease.py
if [[ "${1:-}" != --held-production-lease ]]; then
  exec /usr/bin/python3 "$lease_script" watcher "$@"
fi
shift
assert_deployment_lease() {
  /usr/bin/python3 "$lease_script" assert
}
assert_deployment_lease

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$root"
[[ "${KICAD_DOPPLER_SCOPED:-}" == true ]] || { echo 'Scoped Doppler service token required' >&2; exit 2; }

[[ -z "$(git status --porcelain)" ]] || { echo 'Dirty deployment checkout; refusing'; exit 1; }
[[ $(git remote get-url origin) == 'https://github.com/oaslananka/kicad-mcp-pro.git' ]] || {
  echo 'Unexpected repository remote'; exit 1;
}

target=$(git ls-remote origin refs/heads/main | awk '{print $1}')
[[ $target =~ ^[a-f0-9]{40}$ ]] || { echo 'Main SHA unavailable'; exit 1; }
scripts/doppler-runtime.sh node scripts/portable-config.mjs target
public_origin=$(scripts/doppler-runtime.sh node scripts/portable-config.mjs origin)
expected_google=$(scripts/doppler-runtime.sh node scripts/portable-config.mjs google)
current=$(node scripts/read-public-health-revision.mjs "$public_origin" || echo unavailable)
[[ "$current" == "$target" ]] && { echo "Already deployed $target"; exit 0; }

# Standard CI and path-filter-aware Cloud CI must both prove the reviewed source.
python3 ../../scripts/cloud_deploy.py --verify-only --sha "$target" || {
  echo 'Current main not yet eligible; not deploying'; exit 1;
}

git fetch --no-tags --quiet origin main
[[ $(git rev-parse FETCH_HEAD) == "$target" ]] || { echo 'Main advanced during verification'; exit 0; }
assert_deployment_lease
git switch --detach --quiet "$target"
[[ -z "$(git status --porcelain)" ]] || { echo 'Deployment worktree changed unexpectedly'; exit 1; }
[[ $(git ls-remote origin refs/heads/main | awk '{print $1}') == "$target" ]] || {
  echo 'Main advanced before building; let next cycle handle it'; exit 0;
}

# Preserve the accepted ingress network on every future deployment and rollback.
source scripts/production-compose-files.sh
select_production_compose_files
scripts/doppler-runtime.sh node scripts/portable-config.mjs target
configured_network=$(scripts/doppler-runtime.sh node scripts/portable-config.mjs network)
verify_production_app_topology "$configured_network"
# Validate before tagging or restarting any production image.
scripts/doppler-runtime.sh docker compose "${production_compose_files[@]}" config -q

old=$(docker image inspect kicad-mcp-pro-cloud:production --format '{{.Id}}')
running=$(docker inspect kicad-cloud-app-1 --format '{{.Image}}')
[[ "$old" =~ ^sha256:[a-f0-9]{64}$ && "$old" == "$running" ]] || { echo 'Production tag and active container differ'; exit 1; }
previous_rollback=$(docker image inspect kicad-mcp-pro-cloud:rollback --format '{{.Id}}' 2>/dev/null || true)
config_fingerprint=$(scripts/doppler-runtime.sh node scripts/portable-config.mjs runtime-fingerprint)
assert_deployment_lease
docker build --pull=false --build-arg "APP_REVISION=$target" \
  -t kicad-mcp-pro-cloud:candidate .
candidate=$(docker image inspect kicad-mcp-pro-cloud:candidate --format '{{.Id}}')
[[ "$candidate" =~ ^sha256:[a-f0-9]{64}$ ]] || { echo 'Candidate image identity unavailable' >&2; exit 1; }
[[ $(git ls-remote origin refs/heads/main | awk '{print $1}') == "$target" ]] || {
  echo 'Main advanced before deployment; candidate left for safe cleanup'; exit 0;
}
scripts/doppler-runtime.sh node scripts/portable-config.mjs target
[[ $(scripts/doppler-runtime.sh node scripts/portable-config.mjs runtime-fingerprint) == "$config_fingerprint" ]] || {
  echo 'Doppler configuration changed during build; refusing deployment' >&2; exit 1;
}
# Recheck after the build, before any image tag or workload mutation.
verify_production_app_topology "$configured_network"
wait_for_app_health() {
  local expected_image=$1 attempt observed
  for attempt in $(seq 1 25); do
    if ! observed=$(docker inspect --type container --format '{{.Image}} {{.State.Health.Status}}' kicad-cloud-app-1); then
      echo 'Unable to inspect active application health' >&2
      return 1
    fi
    if [[ "$observed" == "$expected_image healthy" ]]; then
      return 0
    fi
    if [[ "$observed" != "$expected_image starting" && "$observed" != "$expected_image unhealthy" ]]; then
      echo 'Unexpected application image or health state' >&2
      return 1
    fi
    echo "Waiting for app health ($attempt/25)"
    sleep 3 || return 1
  done
  return 1
}
restore() {
  echo 'Deployment verification failed. Restoring previous application image.' >&2
  if ! assert_deployment_lease ||
     ! docker image tag "$old" kicad-mcp-pro-cloud:production ||
     ! scripts/doppler-runtime.sh docker compose "${production_compose_files[@]}" up -d --no-deps --force-recreate app ||
     ! wait_for_app_health "$old"; then
    echo 'Rollback could not be verified; operator review required' >&2
    return 1
  fi
  echo 'Previous application image is healthy locally; deployment failed.' >&2
}
assert_deployment_lease
docker image tag "$old" kicad-mcp-pro-cloud:rollback
docker image tag "$candidate" kicad-mcp-pro-cloud:production
if ! scripts/doppler-runtime.sh \
  docker compose "${production_compose_files[@]}" up -d --no-deps --force-recreate app ||
   ! wait_for_app_health "$candidate" ||
   ! PUBLIC_ORIGIN="$public_origin" EXPECTED_GOOGLE_OAUTH="$expected_google" EXPECTED_REVISION="$target" node scripts/production-smoke.mjs; then
  restore
  exit 1
fi
assert_deployment_lease
# Keep only active + one rollback tag; never prune unrelated applications.
docker image rm kicad-mcp-pro-cloud:candidate >/dev/null || true
if [[ -n "$previous_rollback" && "$previous_rollback" != "$old" ]]; then
  docker image rm "$previous_rollback" >/dev/null || true
fi
echo "Successfully deployed and verified $target"
