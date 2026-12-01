#!/bin/sh
# NFR-002: listing creation returns within 3 seconds at the 95th percentile.
#
#   tests/load/create.sh                 # 2 listings a second for 2 minutes, 6 accounts
#   RATE=4 DURATION=3m tests/load/create.sh
#   PUBLISH=1 tests/load/create.sh       # also publish: only on a cluster without real data
#
# k6 runs as a pod in the waldo namespace, like tests/load/run.sh, with the same temporary
# NetworkPolicy. It makes throwaway accounts, creates a listing with a photo for each
# iteration, and deletes the accounts at the end (a cleanup here covers a crashed run).
# The result is in reports/load/create-k6.txt; the exit status is k6's, so a failed
# threshold is non-zero. Needs kubectl with the kind-waldo context.
set -eu

K6_IMAGE="${K6_IMAGE:-grafana/k6:2.4.0}"
CTX="${KUBE_CONTEXT:-kind-waldo}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="reports/load"
mkdir -p "$OUT"
k() { kubectl --context "$CTX" -n waldo "$@"; }

cleanup() {
  k delete pod waldo-loadtest --ignore-not-found --wait=false >/dev/null 2>&1 || true
  k delete configmap waldo-loadtest --ignore-not-found >/dev/null 2>&1 || true
  k delete -f "$HERE/loadtest-netpol.yaml" --ignore-not-found >/dev/null 2>&1 || true
}
# After a crashed run the accounts are still there; their rows go, their photo files do not.
leftovers() {
  k exec waldo-postgres-0 -- psql -U waldo -d waldo -tA \
    -c "delete from users where email like 'nfr002-%@example.com'" >/dev/null 2>&1 || true
}
trap 'cleanup; leftovers' EXIT

env_yaml="        - { name: BASE_URL, value: \"${BASE_URL:-http://waldo-frontend}\" }
        - { name: PHOTO, value: /scripts/chelsea.jpg }"
for name in USERS RATE DURATION PUBLISH; do
  eval "value=\${$name:-}"
  [ -n "$value" ] && env_yaml="$env_yaml
        - { name: $name, value: \"$value\" }"
done

cleanup
k create configmap waldo-loadtest --from-file=create.js="$HERE/create.js" \
  --from-file=chelsea.jpg="$HERE/../../services/matcher/tests/images/chelsea.jpg"
k label configmap waldo-loadtest app.kubernetes.io/part-of=waldo-loadtest >/dev/null
k apply -f "$HERE/loadtest-netpol.yaml" >/dev/null

env_file=$(mktemp)
printf '%s\n' "$env_yaml" > "$env_file"
awk -v image="$K6_IMAGE" -v envfile="$env_file" '
  /image: K6_IMAGE/ { sub("K6_IMAGE", image) }
  /\/scripts\/load.js/ { sub("load.js", "create.js") }
  /env: \[\]/ { print "      env:"; while ((getline line < envfile) > 0) print line; next }
  { print }
' "$HERE/loadtest-pod.yaml" | k apply -f - >/dev/null
rm -f "$env_file"

phase=""
for _ in $(seq 1 180); do
  phase=$(k get pod waldo-loadtest -o jsonpath='{.status.phase}' 2>/dev/null || true)
  [ "$phase" = Succeeded ] || [ "$phase" = Failed ] && break
  sleep 5
done
k logs waldo-loadtest > "$OUT/create-k6.txt" 2>&1 || true
rc=$(k get pod waldo-loadtest -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}' 2>/dev/null || echo 1)
[ -n "$rc" ] || rc=1
cat "$OUT/create-k6.txt"
echo "k6 exit $rc (pod $phase)"
exit "$rc"
