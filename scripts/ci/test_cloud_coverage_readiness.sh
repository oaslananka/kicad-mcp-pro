#!/usr/bin/env bash
# Run the actual database startup prefix against synthetic Docker responses.
set -euo pipefail
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin" "$scratch/cloud/scripts"
sed '/^mkdir -p coverage/,$d' apps/cloud/scripts/ci-sonar-coverage.sh > "$scratch/cloud/scripts/start.sh"
cat > "$scratch/bin/docker" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  run) : ;;
  logs)
    count=$(cat "$FIXTURE_STATE/polls")
    count=$((count+1))
    printf '%s\n' "$count" > "$FIXTURE_STATE/polls"
    if [[ "$FIXTURE_MODE" == ready && "$count" -ge 2 ]]; then
      echo 'PostgreSQL init process complete; ready for start up'
    else
      echo 'temporary socket server accepting connections'
    fi
    ;;
  exec)
    # A socket-only probe may report success during init. The final TCP
    # server cannot accept connections until after the bootstrap completes.
    if [[ " $* " != *' -h 127.0.0.1 '* ]]; then
      exit 0
    fi
    if [[ "$FIXTURE_MODE" == ready && "$(cat "$FIXTURE_STATE/polls")" -ge 3 ]]; then
      touch "$FIXTURE_STATE/tcp-ready"
    else
      exit 1
    fi
    ;;
  port)
    [[ -f "$FIXTURE_STATE/tcp-ready" ]]
    touch "$FIXTURE_STATE/port-used"
    echo '127.0.0.1:54321'
    ;;
  rm) touch "$FIXTURE_STATE/cleanup" ;;
  *) exit 91 ;;
esac
MOCK
printf '#!/usr/bin/env bash\nexit 0\n' > "$scratch/bin/sleep"
chmod +x "$scratch/bin/docker" "$scratch/bin/sleep"
for mode in ready timeout; do
  state="$scratch/$mode"
  mkdir "$state"
  echo 0 > "$state/polls"
  result=0
  env -i PATH="$scratch/bin:$PATH" FIXTURE_STATE="$state" FIXTURE_MODE="$mode" \
    timeout 10s bash "$scratch/cloud/scripts/start.sh" || result=$?
  [[ -f "$state/cleanup" ]]
  if [[ "$mode" == ready ]]; then
    [[ "$result" -eq 0 && -f "$state/port-used" ]]
    [[ "$(cat "$state/polls")" -eq 3 ]]
  else
    [[ "$result" -eq 1 && ! -e "$state/port-used" ]]
    [[ "$(cat "$state/polls")" -eq 30 ]]
  fi
  printf 'PASS: Cloud database %s\n' "$mode"
done
