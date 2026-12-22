#!/usr/bin/env bash
# Same-checkout coverage, with a disposable local database; never connect to
# production or import an earlier workflow's LCOV report.
set -euo pipefail
cd "$(dirname "$0")/.."
container="kicad-cloud-coverage-$(openssl rand -hex 8)"
# Generate a fresh fixture credential; keep its value out of Docker argv.
IFS= read -r POSTGRES_PASSWORD < <(openssl rand -hex 16)
[[ "$POSTGRES_PASSWORD" =~ ^[a-f0-9]{32}$ ]]
export POSTGRES_PASSWORD
trap 'docker rm -f -v "$container" >/dev/null 2>&1 || true' EXIT
docker run --rm -d --name "$container" --memory=384m --cpus=1 \
  -e POSTGRES_USER=kicad_test -e POSTGRES_PASSWORD \
  -e POSTGRES_DB=kicad_test -p 127.0.0.1::5432 postgres:17-alpine >/dev/null
# The image starts a temporary socket-only server during initialization.
# Wait for bootstrap completion and the final TCP listener in the same poll.
attempts=0
until docker logs "$container" 2>&1 | grep -F 'PostgreSQL init process complete; ready for start up' >/dev/null &&
  docker exec "$container" pg_isready -q -h 127.0.0.1 -U kicad_test -d kicad_test; do
  attempts=$((attempts+1))
  if ((attempts>=30)); then
    echo 'Cloud coverage PostgreSQL fixture failed to become ready' >&2
    exit 1
  fi
  sleep 1
done
port="$(docker port "$container" 5432/tcp | sed 's/.*://')"
[[ "$port" =~ ^[0-9]+$ ]]
export TEST_DATABASE_URL="postgresql://kicad_test:$POSTGRES_PASSWORD@127.0.0.1:$port/kicad_test"
unset POSTGRES_PASSWORD

mkdir -p coverage
rm -f coverage/lcov.info coverage/lcov-sonar.info
npm run typecheck
npm run build
# The Node runner remaps the tsx source maps to the original TypeScript lines.
# The separate Cloud CI also exercises the supported Node 24 lane.
node --import tsx --test --test-concurrency=1 --experimental-test-coverage \
  --test-coverage-include='src/**' \
  --test-coverage-include='scripts/*.mjs' \
  --test-coverage-include='scripts/*.ts' \
  --test-coverage-include='infra/edge-worker/*.mjs' \
  --test-reporter=spec --test-reporter-destination=stdout \
  --test-reporter=lcov --test-reporter-destination=coverage/lcov.info \
  test/*.test.ts test/public-health-revision.test.mjs test/deploy-automation.test.mjs \
  test/portable-deployment.test.mjs scripts/check-production-compose.mjs scripts/check-ingress-candidate.mjs \
  test/cloudflare-edge.test.mjs test/device-edge-coverage.test.mjs scripts/test-edge-worker-candidate.mjs
# Prefix only real source paths; never alter recorded line/branch counts.
if ! grep -qE '^DA:[0-9]+,[1-9][0-9]*' coverage/lcov.info; then
  echo "Missing executed Cloud source coverage" >&2
  exit 1
fi
sources="$(grep '^SF:' coverage/lcov.info)"
[[ -n "$sources" ]]
while IFS= read -r record; do
  source_file="${record#SF:}"
  case "$source_file" in
    src/*|scripts/*.mjs|scripts/*.ts|infra/edge-worker/*.mjs) ;;
    *) echo "Unexpected Cloud coverage source path" >&2; exit 1 ;;
  esac
  if [[ "$source_file" == *"/../"* || "$source_file" == *"/./"* || ! -f "$source_file" ]]; then
    echo "Invalid Cloud coverage source path" >&2
    exit 1
  fi
done <<< "$sources"
[[ -z "$(printf '%s\n' "$sources" | sort | uniq -d)" ]]
# The deployment CLI runs in child processes; the Node runner collects those
# executions along with the direct Compose contract checks. Require actual
# records for each operational script, not just a nonempty application report.
for covered in portable-config deployment-address-fixture check-production-compose check-ingress-candidate cloudflare-edge-contract; do
  grep -Fxq "SF:scripts/$covered.mjs" coverage/lcov.info || {
    echo "Missing deployment coverage record: $covered" >&2; exit 1
  }
done
grep -Fxq "SF:infra/edge-worker/candidate.mjs" coverage/lcov.info || {
  echo "Missing executed edge Worker coverage" >&2; exit 1;
}
sed 's|^SF:src/|SF:apps/cloud/src/|' coverage/lcov.info |
  sed -e 's|^SF:scripts/|SF:apps/cloud/scripts/|' -e 's|^SF:infra/|SF:apps/cloud/infra/|' > coverage/lcov-sonar.info
[[ -s coverage/lcov-sonar.info ]]
