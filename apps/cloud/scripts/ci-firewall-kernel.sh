#!/usr/bin/env bash
# Run exclusively on the disposable GitHub-hosted Cloud CI VM.
# The caller has already created a fresh network namespace.
set -euo pipefail
[[ $# == 1 ]] || exit 2
self_ns=$(readlink /proc/self/ns/net)
main_ns=$(readlink /proc/1/ns/net)
[[ -n "$self_ns" && -n "$main_ns" && "$self_ns" != "$main_ns" ]] || {
  echo 'Refusing runner main network namespace' >&2; exit 1;
}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
runtime=$(mktemp -d /tmp/kcp-kernel-fixture.XXXXXXXX)
trap 'rm -rf -- "$runtime"' EXIT
chmod 700 "$runtime"
cd "$runtime"
"$1" "$root/scripts/ci-firewall-kernel.mjs"

/usr/bin/bash "$root/scripts/ci-firewall-packets.sh"
