#!/usr/bin/env bash
# Test the running local lab's seeded routes and a disposable synthetic PR.
set -euo pipefail
base="http://127.0.0.1:${PREVIEW_PORT:-8082}"
event() {
  curl --fail --silent --show-error "$base/api/events" \
    -H "Content-Type: application/json" -d "$1"
}
cleanup() {
  event '{"action":"closed","pr":424242}' >/dev/null 2>&1 || true
}
trap cleanup EXIT
curl --fail --silent --show-error "$base/preview/101" | grep -q a1b2c3d
curl --fail --silent --show-error "$base/preview/102" | grep -q d4e5f6a
event '{"action":"opened","pr":424242,"sha":"abcdef1"}' >/dev/null
curl --fail --silent --show-error "$base/preview/424242" | grep -q abcdef1
event '{"action":"synchronize","pr":424242,"sha":"abcdef2"}' >/dev/null
curl --fail --silent --show-error "$base/preview/424242" | grep -q abcdef2
event '{"action":"closed","pr":424242}' >/dev/null
test "$(curl --silent --output /dev/null --write-out '%{http_code}' "$base/preview/424242")" = "404"
echo "Preview smoke test passed"
