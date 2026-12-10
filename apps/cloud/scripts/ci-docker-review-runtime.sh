#!/usr/bin/env bash
# Dedicated GitHub-hosted VM only: no services, production data or secrets.
# Never use this acceptance fixture to upgrade an owner's host.
set -euo pipefail
[[ "$#" == 2 && "$1" == github-hosted-disposable && "${RUNNER_ENVIRONMENT:-}" == github-hosted && "${GITHUB_ACTIONS:-}" == true ]]
existing=$(/usr/bin/docker --host unix:///var/run/docker.sock ps -aq)
[[ -z "$existing" ]]
existing_networks=$(/usr/bin/docker --host unix:///var/run/docker.sock network ls --format '{{.Name}}' | sort)
[[ "$existing_networks" == $'bridge\nhost\nnone' ]]
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
temp=$(mktemp -d /tmp/kcp-docker-review.XXXXXXXX)
trap 'rm -rf -- "$temp"' EXIT
chmod 700 "$temp"
curl -fsSL --proto "=https" --proto-redir "=https" --max-time 20 https://download.docker.com/linux/ubuntu/gpg -o "$temp/docker.asc"
fingerprint=$(gpg --batch --show-keys --with-colons "$temp/docker.asc" | awk -F: '$1=="pub" {primary=1} $1=="fpr" && primary {print $10; primary=0}')
[[ "$fingerprint" == 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ]]
sudo -n install -d -m 0755 /etc/apt/keyrings
sudo -n install -m 0644 "$temp/docker.asc" /etc/apt/keyrings/kcp-ci-docker.asc
printf '%s\n' 'deb [arch=amd64 signed-by=/etc/apt/keyrings/kcp-ci-docker.asc] https://download.docker.com/linux/ubuntu noble stable' > "$temp/docker.list"
sudo -n install -m 0644 "$temp/docker.list" /etc/apt/sources.list.d/kcp-ci-docker.list
apt_options=(-o Dir::Etc::sourcelist=/etc/apt/sources.list.d/kcp-ci-docker.list -o Dir::Etc::sourceparts=- -o Acquire::Retries=1)
version='5:29.10.1-1~ubuntu.24.04~noble'
sudo -n apt-get "${apt_options[@]}" update
sudo -n apt-get "${apt_options[@]}" install -y --no-remove --no-install-recommends "docker-ce=$version" "docker-ce-cli=$version"
actual_version=$(/usr/bin/docker --host unix:///var/run/docker.sock version --format '{{.Server.Version}}')
[[ "$actual_version" == 29.10.1 ]]
echo 'PASS: pinned modern Docker engine installed in disposable hosted runner'
image='node:26-trixie-slim@sha256:e6bedef217677b276c591795e169840edd9096dbf13f29df8ef8d1856b8820bc'
/usr/bin/docker --host unix:///var/run/docker.sock pull "$image"
revision=$(git -C "$root" rev-parse HEAD)
[[ "$revision" =~ ^[a-f0-9]{40}$ ]]
/usr/bin/docker --host unix:///var/run/docker.sock pull postgres:17-alpine
/usr/bin/docker --host unix:///var/run/docker.sock build --file "$root/Dockerfile" \
  --tag kcp-ci-review:local --build-arg "APP_REVISION=$revision" "$root"

sudo -n /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
  GITHUB_ACTIONS=true RUNNER_ENVIRONMENT=github-hosted /usr/bin/bash -c '
  set -euo pipefail
  runtime=$(mktemp -d /tmp/kcp-review-lease.XXXXXXXX)
  trap '\''rm -rf -- "$runtime"'\'' EXIT
  chmod 700 "$runtime"
  cd "$runtime"
  "$1" "$2" github-hosted-disposable "$3"
' bash "$2" "$root/scripts/ci-docker-review-runtime.mjs" "$revision"
