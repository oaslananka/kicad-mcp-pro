#!/usr/bin/env bash
# Generate TypeScript coverage from the compiled server and real loopback tests.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p coverage
rm -f coverage/lcov.info coverage/lcov-sonar.info
# Node's test runner remaps inline source maps, including child-process data.
# The regular build configuration and smoke tests remain unchanged.
npm run build -- --sourceMap false --inlineSourceMap true
node --enable-source-maps --test --experimental-test-coverage \
  --test-coverage-include='src/**' --test-coverage-include='dist/**' \
  --test-reporter=spec --test-reporter-destination=stdout \
  --test-reporter=lcov --test-reporter-destination=coverage/lcov.info \
  test/app-smoke.test.mjs
grep -Fxq 'SF:src/server.ts' coverage/lcov.info
grep -qE '^DA:[0-9]+,[1-9][0-9]*' coverage/lcov.info
# Reject compiled paths or unexpected records rather than misattribute hits.
sources="$(grep '^SF:' coverage/lcov.info)"
while IFS= read -r record; do
  source_file="${record#SF:}"
  case "$source_file" in
    src/*.ts) ;;
    *) echo 'Unexpected Apps SDK coverage source path' >&2; exit 1 ;;
  esac
  if [[ "$source_file" == *"/../"* || "$source_file" == *"/./"* || ! -f "$source_file" ]]; then
    echo 'Invalid Apps SDK coverage source path' >&2; exit 1
  fi
done <<< "$sources"
[[ -z "$(printf '%s\n' "$sources" | sort | uniq -d)" ]]
sed 's|^SF:src/|SF:integrations/chatgpt-app/apps-sdk/src/|' coverage/lcov.info > coverage/lcov-sonar.info
[[ -s coverage/lcov-sonar.info ]]
