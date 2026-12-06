#!/usr/bin/env bash
# Explicit installation of an approved main release watcher; never run this
# on an unmerged PR acceptance checkout or before a reviewed VPS cutover.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
[[ $(git -C "$root" remote get-url origin) == 'https://github.com/oaslananka/kicad-mcp-pro.git' ]] || {
  echo 'Unexpected deployment repository' >&2; exit 2
}
[[ -z $(git -C "$root" status --porcelain) ]] || { echo 'Deployment worktree must be clean' >&2; exit 2; }
# The timer updates its own checkout to main: installing while HEAD points to
# an unmerged PR would silently couple an acceptance host to production.
local_head=$(git -C "$root" rev-parse HEAD)
main_head=$(git -C "$root" ls-remote origin refs/heads/main | awk '{print $1}')
[[ "$main_head" =~ ^[a-f0-9]{40}$ && "$local_head" == "$main_head" ]] || {
  echo 'Release watcher requires exact current remote main; PR acceptance is never eligible' >&2
  exit 2
}
[[ "$root" != *[[:space:]]* ]] || { echo 'Worktree path must not contain whitespace for systemd unit' >&2; exit 2; }
# Release-watcher ownership may change only as a deliberate, verified handoff.
# This also applies to the existing VPS using the default Doppler selector.
[[ "${KICAD_WATCHER_CUTOVER_CONFIRMED:-}" == "old-watcher-disabled-and-destination-verified" ]] || {
  echo 'New VPS watcher requires explicit old-watcher cutover confirmation' >&2
  exit 2
}
case "${KICAD_DOPPLER_SCOPED:-false}" in
  true)
    [[ $(loginctl show-user "$(id -un)" --property=Linger --value) == yes ]] || {
      echo 'Enable systemd user lingering on the new VPS before watcher setup' >&2; exit 2
    }
    [[ $(systemctl --user is-active default.target) == active ]] || {
      echo 'systemd user manager is unavailable' >&2; exit 2
    }
    ;;
  false) echo 'Scoped Doppler service token required for production' >&2; exit 2 ;;
  *) echo 'KICAD_DOPPLER_SCOPED must be true or false' >&2; exit 2 ;;
esac
# Never rewrite user units while an existing release timer is running.
case "$(systemctl --user is-active kicad-cloud-production.timer 2>/dev/null || true)" in
  active|activating)
    echo 'Existing release timer is still active; stop it before installing the new watcher' >&2
    exit 2
    ;;
esac
cd "$root"
command -v node >/dev/null || { echo 'Node required for deployment timer' >&2; exit 2; }
scripts/doppler-runtime.sh node scripts/portable-config.mjs target
units="$HOME/.config/systemd/user"
mkdir -p "$units"
cat > "$units/kicad-cloud-production.service" <<UNIT
[Unit]
Description=KiCad Cloud deploy verified main revision
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
WorkingDirectory=$root
ExecStart=/usr/bin/bash $root/scripts/production-deploy-if-ready.sh
Environment=KICAD_DOPPLER_SCOPED=${KICAD_DOPPLER_SCOPED:-false}
Environment="PATH=$(dirname "$(command -v node)"):/usr/local/bin:/usr/bin:/bin"
TimeoutStartSec=480
UNIT
cat > "$units/kicad-cloud-production.timer" <<'UNIT'
[Unit]
Description=Check approved KiCad Cloud releases every two minutes
[Timer]
OnBootSec=40s
OnUnitInactiveSec=120s
AccuracySec=10s
[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now kicad-cloud-production.timer
systemctl --user list-timers kicad-cloud-production.timer --no-pager
