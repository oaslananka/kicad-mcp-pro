#!/usr/bin/env bash
# Exercise the actual installer offline, with synthetic curl and tar commands.
set -euo pipefail
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$scratch/bin"
cat > "$scratch/bin/curl" <<'MOCK'
#!/bin/bash
set -euo pipefail
output=''
resume=false
while (( $# )); do
  case "$1" in
    --output) output="$2"; shift 2 ;;
    --continue-at) [[ "$2" == '-' ]]; resume=true; shift 2 ;;
    *) shift ;;
  esac
done
[[ -n "$output" ]]
size=0
[[ ! -f "$output" ]] || size=$(wc -c < "$output")
printf '%s\n' "$size" >> "$ATTEMPTS"
case "$SCENARIO" in
  missing) exit 22 ;;
  fatal) exit 60 ;;
  exhausted) printf first >> "$output"; exit 28 ;;
  resume|no_range)
    if [[ "$size" == 0 ]]; then
      if [[ "$SCENARIO" == no_range && $(wc -l < "$ATTEMPTS") == 3 ]]; then
        printf firstsecond > "$output"; exit 0
      fi
      printf first > "$output"; exit 28
    fi
    [[ "$resume" == true ]] || exit 99
    [[ "$SCENARIO" != no_range ]] || exit 33
    printf second >> "$output"; exit 0 ;;
  *) exit 99 ;;
esac
MOCK
printf '#!/bin/bash\nexit 0\n' > "$scratch/bin/sleep"
printf '#!/bin/bash\ntouch "$TAR_MARKER"\nexit 99\n' > "$scratch/bin/tar"
chmod 0755 "$scratch/bin/"{curl,sleep,tar}

run_case() (
    local scenario="$1" offsets="$2" expected_status="$3" published="$4"
    local fixture="$scratch/$scenario" status=0
    mkdir -p "$fixture"
    # Empty environment prevents host overrides, credentials or GitHub output
    # files reaching the installer. Fixed PATH contains only our stubs and OS tools.
    /usr/bin/env -i PATH="$scratch/bin:/usr/bin:/bin" HOME="$fixture" \
      RUNNER_TEMP="$fixture" SCENARIO="$scenario" ATTEMPTS="$fixture/attempts" \
      TAR_MARKER="$fixture/tar-called" \
      /usr/bin/timeout 10s /bin/bash scripts/ci/install_kicad_10_0_9_noble.sh \
      > "$fixture/stdout" 2> "$fixture/stderr" || status=$?
    [[ "$status" == "$expected_status" ]]
    printf '%s\n' "$offsets" > "$fixture/expected"
    cmp "$fixture/expected" "$fixture/attempts"
    local root="$fixture/kicad-10-0-9-appimage"
    local archive="$root/kicad-10.0.9-x86_64-lite.AppImage.tar"
    if [[ "$published" == yes ]]; then
        printf firstsecond > "$fixture/expected-archive"
        cmp "$fixture/expected-archive" "$archive"
        grep -Fq 'archive SHA-256 mismatch' "$fixture/stderr"
    else
        [[ ! -e "$archive" ]]
    fi
    # No unverified archive may be extracted; no partial may survive a failure.
    if compgen -G "$root/*.part.*" > /dev/null; then
        echo "Unexpected partial archive after $scenario" >&2
        exit 1
    fi
    [[ ! -e "$fixture/tar-called" ]]
    printf 'PASS: %s\n' "$scenario"
)

run_case resume $'0\n5' 1 yes
run_case no_range $'0\n5\n0' 1 yes
run_case exhausted $'0\n5\n0\n5' 28 no
run_case missing $'0\n0\n0\n0' 22 no
run_case fatal $'0\n0' 60 no
