#!/usr/bin/env bash
# Sourced by the protected main-only production watcher.
# Network cutover is a separate operator-accepted action.
select_production_compose_files() {
  production_compose_files=(-f infra/compose.production.yml)
  case "${KICAD_CLOUD_PRODUCTION_INGRESS:-shared}" in
    shared) ;;
    isolated)
      [[ -f infra/compose.isolated-ingress.candidate.yml ]] || {
        echo "Isolated ingress Compose overlay is missing" >&2
        return 1
      }
      production_compose_files+=(-f infra/compose.isolated-ingress.candidate.yml)
      ;;
    *)
      echo "Unknown production ingress mode; refusing deployment" >&2
      return 1
      ;;
  esac
}

# Legacy image replacement is permitted only for its exact existing app
# topology. A reviewed direct-egress lifecycle must not be silently replaced
# by an old Compose up/rollback path, even if one expected network is present.
verify_production_app_topology() {
  local configured_network=$1 observed expected
  local -a expected_networks=(kicad-cloud_database)
  case "${KICAD_CLOUD_PRODUCTION_INGRESS:-shared}" in
    shared)
      [[ "$configured_network" =~ ^[A-Za-z][A-Za-z0-9_.-]{0,62}$ &&
         "$configured_network" != kicad-cloud_database &&
         "$configured_network" != kicad_cloud_ingress_private &&
         "$configured_network" != kicad_cloud_connector_egress ]] || return 1
      expected_networks+=("$configured_network")
      ;;
    isolated)
      expected_networks+=(kicad_cloud_ingress_private kicad_cloud_connector_egress)
      ;;
    *) return 1 ;;
  esac
  # Project only the policy and attached names; never read environment/secrets.
  observed=$(docker inspect --type container --format '{{println .HostConfig.RestartPolicy.Name .HostConfig.RestartPolicy.MaximumRetryCount}}{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' kicad-cloud-app-1) || return 1
  expected=$(printf '%s\n' 'unless-stopped 0' "${expected_networks[@]}" | LC_ALL=C sort)
  if [[ "$(LC_ALL=C sort <<< "$observed")" != "$expected" ]]; then
    echo 'Live app topology or restart policy requires a separate reviewed lifecycle; refusing legacy deployment' >&2
    return 1
  fi
}
