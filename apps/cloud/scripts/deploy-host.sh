#!/usr/bin/env bash
# Explicit host-local rollout. No inbound webhook, remote shell or arbitrary target.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$root"
[[ $# == 1 ]] || { echo 'Usage: deploy-host.sh preflight|install|update' >&2; exit 2; }
export KICAD_DOPPLER_SCOPED=true
case "$1" in
  preflight)
    if docker container inspect kicad-cloud-app-1 >/dev/null 2>&1; then
      [[ -z "$(git status --porcelain)" ]] || { echo 'Dirty deployment checkout' >&2; exit 2; }
      [[ "$(git remote get-url origin)" == https://github.com/oaslananka/kicad-mcp-pro.git ]] || exit 2
      revision=$(git rev-parse HEAD)
      python3 ../../scripts/cloud_deploy.py --verify-only --sha "$revision"
      scripts/doppler-runtime.sh node scripts/portable-config.mjs target
      scripts/doppler-runtime.sh node scripts/portable-config.mjs runtime-fingerprint >/dev/null
      source scripts/production-compose-files.sh
      select_production_compose_files
      configured_network=$(scripts/doppler-runtime.sh node scripts/portable-config.mjs network)
      verify_production_app_topology "$configured_network"
      scripts/doppler-runtime.sh docker compose "${production_compose_files[@]}" config --quiet
      echo 'Existing-host preflight passed; no deployment requested'
    else
      exec bash scripts/bootstrap-production-vps.sh preflight
    fi ;;
  install) exec bash scripts/bootstrap-production-vps.sh install ;;
  update) exec bash scripts/production-deploy-if-ready.sh ;;
  *) echo 'Unknown deployment action' >&2; exit 2 ;;
esac
