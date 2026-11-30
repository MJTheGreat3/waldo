#!/bin/sh
# Drives load at the cluster and records how the HPAs react.
#
#   tests/load/run.sh                 # api only
#   MATCHER=1 tests/load/run.sh       # api and matcher
#
# Needs Docker (Colima) and kubectl with the kind-waldo context. Output goes to
# reports/load/: k6.txt (the k6 output with the threshold results), and hpa.txt with the HPA rows every 10 seconds.
# After the load stops it waits for the HPAs to scale back down, up to COOLDOWN seconds.
set -eu

K6_IMAGE="${K6_IMAGE:-grafana/k6:2.4.0}"
CTX="${KUBE_CONTEXT:-kind-waldo}"
COOLDOWN="${COOLDOWN:-420}"
OUT="reports/load"
mkdir -p "$OUT"
: > "$OUT/hpa.txt"

cleanup() { kill ${WATCH_PID:-} ${FWD_PID:-} 2>/dev/null || true; }
trap cleanup EXIT

watch_hpa() {
  while true; do
    {
      date -u +%H:%M:%S
      kubectl --context "$CTX" -n waldo get hpa --no-headers
    } >> "$OUT/hpa.txt" 2>&1
    sleep 10
  done
}

env_args="-e BASE_URL=${BASE_URL:-http://waldo-control-plane:30080}"
if [ "${MATCHER:-}" = 1 ]; then
  # Loopback only: the k6 container reaches it through host-gateway, and the LAN does not.
  kubectl --context "$CTX" -n waldo port-forward --address 127.0.0.1 svc/waldo-matcher 18001:8001 >/dev/null &
  FWD_PID=$!
  sleep 3
  env_args="$env_args -e MATCHER_URL=http://host.docker.internal:18001"
fi
[ -n "${PEAK_VUS:-}" ] && env_args="$env_args -e PEAK_VUS=$PEAK_VUS"
[ -n "${HOLD:-}" ] && env_args="$env_args -e HOLD=$HOLD"

kubectl --context "$CTX" top pods -n waldo >/dev/null || { echo "metrics-server is not answering"; exit 1; }
watch_hpa &
WATCH_PID=$!

rc=0
# The kind network reaches the frontend NodePort on the node container. The repo is
# mounted so the script can read the photo.
# shellcheck disable=SC2086
docker run --rm --network kind --add-host host.docker.internal:host-gateway \
  -v "$PWD:/repo:ro" -w /repo/tests/load $env_args \
  "$K6_IMAGE" run load.js > "$OUT/k6.txt" 2>&1 || rc=$?
cat "$OUT/k6.txt"

echo "k6 exit $rc. Waiting for the HPAs to scale back down (up to ${COOLDOWN}s)..."
waited=0
while [ "$waited" -lt "$COOLDOWN" ]; do
  # TARGETS prints as "cpu: 14%/70%", so the column count varies. Counted from the end the
  # row is MINPODS MAXPODS REPLICAS AGE: done when REPLICAS (NF-1) equals MINPODS (NF-3).
  if kubectl --context "$CTX" -n waldo get hpa --no-headers | awk '{ if ($(NF-1) != $(NF-3)) bad=1 } END { exit bad }'; then
    break
  fi
  sleep 10
  waited=$((waited + 10))
done
kill "$WATCH_PID" 2>/dev/null || true
echo "--- HPA timeline ($OUT/hpa.txt)"
cat "$OUT/hpa.txt"
exit "$rc"
