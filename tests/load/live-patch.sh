#!/bin/sh
# Live patch test: restart the api, matcher, frontend and worker one after another while
# k6 sends steady traffic through the frontend. Passes when k6 saw no failed request.
#
#   tests/load/live-patch.sh
#
# A restart is a rolling update, the same mechanism a deploy of a new image uses. Needs
# Docker (Colima) and kubectl with the kind-waldo context. Output goes to reports/live-patch/:
# k6.txt (with the threshold results) and rollout.txt (when each rollout started and ended).
set -eu

K6_IMAGE="${K6_IMAGE:-grafana/k6:2.4.0}"
CTX="${KUBE_CONTEXT:-kind-waldo}"
START_AFTER="${START_AFTER:-30}"
OUT="reports/live-patch"
mkdir -p "$OUT"
: > "$OUT/rollout.txt"

env_args="-e BASE_URL=${BASE_URL:-http://waldo-control-plane:30080}"
[ -n "${RATE:-}" ] && env_args="$env_args -e RATE=$RATE"
[ -n "${DURATION:-}" ] && env_args="$env_args -e DURATION=$DURATION"

patch() {
  sleep "$START_AFTER"
  for d in waldo-api waldo-matcher waldo-frontend waldo-worker; do
    echo "$(date -u +%H:%M:%S) restart $d" >> "$OUT/rollout.txt"
    kubectl --context "$CTX" -n waldo rollout restart "deployment/$d" >> "$OUT/rollout.txt" 2>&1
    kubectl --context "$CTX" -n waldo rollout status "deployment/$d" --timeout=300s >> "$OUT/rollout.txt" 2>&1
    echo "$(date -u +%H:%M:%S) ready   $d" >> "$OUT/rollout.txt"
  done
}

patch &
PATCH_PID=$!
trap 'kill $PATCH_PID 2>/dev/null || true' EXIT

rc=0
# shellcheck disable=SC2086
docker run --rm --network kind -v "$PWD:/repo:ro" -w /repo/tests/load $env_args \
  "$K6_IMAGE" run live-patch.js > "$OUT/k6.txt" 2>&1 || rc=$?
cat "$OUT/k6.txt"
wait "$PATCH_PID" || true
echo "--- rollouts ($OUT/rollout.txt)"
cat "$OUT/rollout.txt"
exit "$rc"
