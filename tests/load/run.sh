#!/bin/sh
# Drives load at the cluster and records how the HPAs react.
#
#   tests/load/run.sh                 # api only
#   MATCHER=1 tests/load/run.sh       # api and matcher
#
# k6 runs as a pod in the waldo namespace (tests/load/loadtest-pod.yaml), so requests go
# through the Services and spread over every pod the HPAs add. A temporary NetworkPolicy
# (tests/load/loadtest-netpol.yaml) lets that pod past the default deny; it, the pod and
# the ConfigMap with the script are deleted when the run ends. Needs kubectl with the
# kind-waldo context. Output goes to reports/load/: k6.txt (the k6 output with the
# threshold results) and hpa.txt (the HPA rows every 10 seconds). After the load stops it
# waits for the HPAs to scale back down, up to COOLDOWN seconds.
set -eu

K6_IMAGE="${K6_IMAGE:-grafana/k6:2.4.0}"
CTX="${KUBE_CONTEXT:-kind-waldo}"
COOLDOWN="${COOLDOWN:-420}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="reports/load"
mkdir -p "$OUT"
: > "$OUT/hpa.txt"
k() { kubectl --context "$CTX" -n waldo "$@"; }

cleanup() {
  kill "${WATCH_PID:-}" 2>/dev/null || true
  k delete pod waldo-loadtest --ignore-not-found --wait=false >/dev/null 2>&1 || true
  k delete configmap waldo-loadtest --ignore-not-found >/dev/null 2>&1 || true
  k delete -f "$HERE/loadtest-netpol.yaml" --ignore-not-found >/dev/null 2>&1 || true
}
trap cleanup EXIT

watch_hpa() {
  while true; do
    {
      date -u +%H:%M:%S
      k get hpa --no-headers
    } >> "$OUT/hpa.txt" 2>&1
    sleep 10
  done
}

k top pods >/dev/null || { echo "metrics-server is not answering"; exit 1; }

# The pod's environment, as YAML list entries.
env_yaml="        - { name: BASE_URL, value: \"${BASE_URL:-http://waldo-frontend}\" }
        - { name: PHOTO, value: /scripts/chelsea.jpg }"
[ "${MATCHER:-}" = 1 ] && env_yaml="$env_yaml
        - { name: MATCHER_URL, value: \"http://waldo-matcher:8001\" }"
[ -n "${PEAK_VUS:-}" ] && env_yaml="$env_yaml
        - { name: PEAK_VUS, value: \"$PEAK_VUS\" }"
[ -n "${HOLD:-}" ] && env_yaml="$env_yaml
        - { name: HOLD, value: \"$HOLD\" }"

cleanup
k create configmap waldo-loadtest --from-file=load.js="$HERE/load.js" \
  --from-file=chelsea.jpg="$HERE/../../services/matcher/tests/images/chelsea.jpg"
k label configmap waldo-loadtest app.kubernetes.io/part-of=waldo-loadtest >/dev/null
k apply -f "$HERE/loadtest-netpol.yaml" >/dev/null

watch_hpa &
WATCH_PID=$!

# The env lines go through a file: awk's -v takes no newlines on macOS.
env_file=$(mktemp)
printf '%s\n' "$env_yaml" > "$env_file"
awk -v image="$K6_IMAGE" -v envfile="$env_file" '
  /image: K6_IMAGE/ { sub("K6_IMAGE", image) }
  /env: \[\]/ { print "      env:"; while ((getline line < envfile) > 0) print line; next }
  { print }
' "$HERE/loadtest-pod.yaml" | k apply -f - >/dev/null
rm -f "$env_file"

# Wait for k6 to finish: its stages add up to under 10 minutes with the default HOLD.
phase=""
for _ in $(seq 1 180); do
  phase=$(k get pod waldo-loadtest -o jsonpath='{.status.phase}' 2>/dev/null || true)
  [ "$phase" = Succeeded ] || [ "$phase" = Failed ] && break
  sleep 5
done
k logs waldo-loadtest > "$OUT/k6.txt" 2>&1 || true
rc=$(k get pod waldo-loadtest -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}' 2>/dev/null || echo 1)
[ -n "$rc" ] || rc=1
cat "$OUT/k6.txt"

echo "k6 exit $rc (pod $phase). Waiting for the HPAs to scale back down (up to ${COOLDOWN}s)..."
waited=0
while [ "$waited" -lt "$COOLDOWN" ]; do
  # TARGETS prints as "cpu: 14%/70%", so the column count varies. Counted from the end the
  # row is MINPODS MAXPODS REPLICAS AGE: done when REPLICAS (NF-1) equals MINPODS (NF-3).
  if k get hpa --no-headers | awk '{ if ($(NF-1) != $(NF-3)) bad=1 } END { exit bad }'; then
    break
  fi
  sleep 10
  waited=$((waited + 10))
done
kill "$WATCH_PID" 2>/dev/null || true
echo "--- HPA timeline ($OUT/hpa.txt)"
cat "$OUT/hpa.txt"
exit "$rc"
