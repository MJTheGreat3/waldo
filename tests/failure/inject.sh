#!/bin/sh
# Failure injection from SRS section 11: break one thing at a time on the running cluster,
# check what a user sees and what the system does, restore it, and check it recovers.
#
#   tests/failure/inject.sh            # every scenario
#   tests/failure/inject.sh matcher    # one: crash matcher storage database worker release
#
# Run it on the server Mac from the repo root. It needs kubectl (context kind-waldo), helm,
# curl, and the frontend on http://localhost:8080. It makes a throwaway account and
# listings, and deletes them at the end. The release scenario runs a deliberately broken
# `helm upgrade --atomic`. Results go to reports/failure/results.txt and the script exits
# non-zero if any check failed. Everything it stops is started again, also on Ctrl-C.
set -u

CTX="${KUBE_CONTEXT:-kind-waldo}"
BASE="${BASE_URL:-http://localhost:8080}"
CHART="${CHART:-deploy/helm/waldo}"
OUT="reports/failure"
PHOTO="${PHOTO:-services/matcher/tests/images/chelsea.jpg}"
WORK=$(mktemp -d)
EMAIL="failure-injection-$$@example.com"
PASSWORD="Fail-Inject-$$-pass"
mkdir -p "$OUT"
: > "$OUT/results.txt"
FAILED=0

k() { kubectl --context "$CTX" -n waldo "$@"; }
say() { printf '%s\n' "$*" | tee -a "$OUT/results.txt"; }
ok() { say "PASS  $*"; }
bad() { say "FAIL  $*"; FAILED=$((FAILED + 1)); }
info() { say "      $*"; }
sql() { k exec waldo-postgres-0 -- psql -U waldo -d waldo -tA -c "$1" 2>/dev/null | tr -d '[:space:]'; }
redis() { k exec waldo-redis-0 -- redis-cli "$@" 2>/dev/null | tr -d '[:space:]'; }
iso() { date -u -v-"$1"d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d "$1 days ago" +%Y-%m-%dT%H:%M:%SZ; }

# Status code of a call as the signed-in user; the body goes to $WORK/body.
call() {
  method=$1; path=$2; shift 2
  curl -s -o "$WORK/body" -w '%{http_code}' -X "$method" -b "$WORK/jar" -c "$WORK/jar" \
    -H "X-CSRF-Token: ${CSRF:-}" --max-time 20 "$@" "$BASE/api$path" || echo 000
}

wait_for() { # seconds, description, condition (shell code, run again every round)
  limit=$1; what=$2; cond=$3
  i=0
  while [ "$i" -lt "$limit" ]; do
    if eval "$cond" >/dev/null 2>&1; then return 0; fi
    sleep 3; i=$((i + 3))
  done
  say "      timed out after ${limit}s waiting for $what"
  return 1
}

ready() { # deployment or statefulset has all replicas ready
  k rollout status "$1" --timeout=5s >/dev/null 2>&1
}
embeddings_of() {
  sql "select count(*) from photo_embeddings e join listing_photos p on p.id = e.photo_id where p.listing_id = '$1'"
}
http_code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$BASE$1"; }
pods_of() { k get pods -l "app.kubernetes.io/name=$1" --no-headers 2>/dev/null | wc -l | tr -d ' '; }

restore() {
  k scale deployment/waldo-matcher deployment/waldo-worker --replicas=1 >/dev/null 2>&1
  k scale statefulset/waldo-storage statefulset/waldo-postgres --replicas=1 >/dev/null 2>&1
}
cleanup() {
  restore
  for r in statefulset/waldo-postgres statefulset/waldo-storage deployment/waldo-matcher deployment/waldo-worker; do
    wait_for 240 "$r" "ready $r" || true
  done
  # Deleting the account through the api removes the photo files too. The SQL delete is the
  # fallback: it cleans the rows but leaves any photo files in storage.
  if signin >/dev/null 2>&1; then
    call DELETE /auth/me -H 'Content-Type: application/json' -d "{\"password\":\"$PASSWORD\"}" >/dev/null
  fi
  [ -n "$(sql 'select 1')" ] && sql "delete from users where email like 'failure-injection-%'" >/dev/null
  rm -rf "$WORK"
}
trap cleanup EXIT

signup() {
  code=$(curl -s -o "$WORK/body" -w '%{http_code}' -c "$WORK/jar" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$EMAIL\",\"display_name\":\"Failure Injection\",\"password\":\"$PASSWORD\"}" \
    "$BASE/api/auth/register")
  CSRF=$(sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p' "$WORK/body")
  [ "$code" = 201 ] && [ -n "$CSRF" ]
}

signin() {
  code=$(curl -s -o "$WORK/body" -w '%{http_code}' -c "$WORK/jar" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" "$BASE/api/auth/login")
  CSRF=$(sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p' "$WORK/body")
  [ "$code" = 200 ] && [ -n "$CSRF" ]
}

new_listing() { # kind -> id in $LISTING
  code=$(call POST /listings -H 'Content-Type: application/json' -d "{\"kind\":\"$1\",\"title\":\"Failure test $1\",\"description\":\"A grey umbrella left near the library.\",\"category\":\"other\",\"area\":\"Library\",\"occurred_from\":\"$(iso 3)\",\"occurred_to\":\"$(iso 2)\"}")
  LISTING=$(sed -n 's/.*"id":"\([^"]*\)".*/\1/p' "$WORK/body" | head -1)
  [ "$code" = 201 ] && [ -n "$LISTING" ]
}

upload() { call POST "/listings/$1/photos" -F "file=@$PHOTO;type=image/jpeg"; }
publish() { call POST "/listings/$1/publish"; }

# ---------------------------------------------------------------- scenarios

scenario_crash() {
  say "== Pod crash: delete the api pod"
  old=$(k get pod -l app.kubernetes.io/name=waldo-api -o jsonpath='{.items[0].metadata.name}')
  k delete pod "$old" --wait=false >/dev/null
  # The Service keeps routing to a pod only while it is ready, so the replacement must be
  # ready before the api answers again.
  if wait_for 120 "the api to answer" '[ "$(http_code /api/listings)" = 200 ]'; then
    ok "the api answers again after its pod was deleted"
  else
    bad "the api did not answer within 120 s of its pod being deleted"
  fi
  # The old pod keeps serving through its preStop delay, so the api can answer before it is
  # gone; wait until it is, then the remaining ready pod is the replacement.
  wait_for 120 "the old api pod to go" '! k get pod "$old" >/dev/null 2>&1' || true
  new=$(k get pod -l app.kubernetes.io/name=waldo-api \
    -o jsonpath='{range .items[?(@.status.containerStatuses[0].ready==true)]}{.metadata.name}{"\n"}{end}' | head -1)
  [ -n "$new" ] && [ "$new" != "$old" ] && ok "Kubernetes made a replacement pod ($old -> $new)" || bad "no replacement pod"
  info "restarts of pods in the namespace: $(k get pods --no-headers | awk '{s+=$4} END {print s+0}')"
}

scenario_matcher() {
  say "== Matching service unavailable: scale the matcher to 0"
  k scale deployment/waldo-matcher --replicas=0 >/dev/null
  wait_for 60 "the matcher to stop" '[ "$(pods_of waldo-matcher)" = 0 ]'
  new_listing lost || { bad "could not create a listing"; return; }
  code=$(upload "$LISTING"); [ "$code" = 201 ] && ok "photo upload works with the matcher down" || bad "photo upload returned $code"
  code=$(publish "$LISTING"); [ "$code" = 200 ] && ok "publishing works with the matcher down" || bad "publish returned $code"
  matcher_listing=$LISTING
  sleep 25
  n=$(embeddings_of "$matcher_listing")
  [ "$n" = 0 ] && ok "no embedding yet: the job is waiting for the matcher" || bad "an embedding exists although the matcher is down ($n)"
  info "queue: $(redis llen rq:queue:default) waiting, $(redis zcard rq:scheduled:default) scheduled for retry, $(redis zcard rq:failed:default) failed"
  say "   restore: matcher back to 1"
  k scale deployment/waldo-matcher --replicas=1 >/dev/null
  wait_for 180 "the matcher" "ready deployment/waldo-matcher"
  # The retries are after 10 s, 60 s and 300 s, so the first one after the restore may take a minute.
  if wait_for 400 "the retried job" '[ "$(embeddings_of "$matcher_listing")" -ge 1 ]'; then
    ok "the job retried and the photo has its embedding"
  else
    bad "no embedding 400 s after the matcher came back"
  fi
}

scenario_storage() {
  say "== Image storage unavailable: scale storage to 0"
  new_listing found || { bad "could not create a listing"; return; }
  storage_listing=$LISTING
  k scale statefulset/waldo-storage --replicas=0 >/dev/null
  wait_for 60 "storage to stop" '[ "$(pods_of waldo-storage)" = 0 ]'
  code=$(upload "$storage_listing")
  if [ "$code" = 503 ]; then ok "the upload fails with 503"; else bad "the upload returned $code, expected 503"; fi
  info "message: $(sed -n 's/.*"detail":"\([^"]*\)".*/\1/p' "$WORK/body")"
  n=$(sql "select count(*) from listing_photos where listing_id = '$storage_listing'")
  [ "$n" = 0 ] && ok "no broken photo row was left on the listing" || bad "$n photo rows on the listing after a failed upload"
  say "   restore: storage back to 1"
  k scale statefulset/waldo-storage --replicas=1 >/dev/null
  wait_for 240 "storage" "ready statefulset/waldo-storage"
  wait_for 90 "the upload to work again" '[ "$(upload "$storage_listing")" = 201 ]' \
    && ok "the same upload works after storage is back" || bad "the upload still fails after storage is back"
}

scenario_database() {
  say "== Database unavailable: scale postgres to 0"
  before=$(http_code /api/listings)
  k scale statefulset/waldo-postgres --replicas=0 >/dev/null
  # Readiness fails, so the api pod leaves the Service.
  if wait_for 90 "the api to go unready" '[ "$(k get pod -l app.kubernetes.io/name=waldo-api -o jsonpath="{.items[0].status.containerStatuses[0].ready}")" = false ]'; then
    ok "the api's readiness fails when the database is down"
  else
    bad "the api stayed ready with the database down"
  fi
  code=$(curl -s -o "$WORK/body" -D "$WORK/headers" -w '%{http_code}' --max-time 20 "$BASE/api/listings")
  if [ "$code" = 503 ]; then
    ok "a request gets a controlled 503"
    grep -qi '^retry-after:' "$WORK/headers" && ok "it carries Retry-After" || bad "the 503 has no Retry-After"
    info "body: $(cat "$WORK/body")"
  else
    bad "a request got $code with the database down (before: $before), expected 503"
  fi
  say "   restore: postgres back to 1"
  k scale statefulset/waldo-postgres --replicas=1 >/dev/null
  wait_for 240 "postgres" "ready statefulset/waldo-postgres"
  if wait_for 180 "the api to answer" '[ "$(http_code /api/listings)" = 200 ]'; then
    ok "the api answers again with no manual step"
  else
    bad "the api did not recover"
  fi
  n=$(sql "select count(*) from users where email = '$EMAIL'")
  [ "$n" = 1 ] && ok "the data survived the restart" || bad "the test account is gone after the database restart"
}

scenario_worker() {
  say "== Queue/worker failure: scale the worker to 0"
  k scale deployment/waldo-worker --replicas=0 >/dev/null
  wait_for 60 "the worker to stop" '[ "$(pods_of waldo-worker)" = 0 ]'
  new_listing lost || { bad "could not create a listing"; return; }
  upload "$LISTING" >/dev/null; publish "$LISTING" >/dev/null
  new_listing found || { bad "could not create a second listing"; return; }
  upload "$LISTING" >/dev/null; publish "$LISTING" >/dev/null
  sleep 5
  q=$(redis llen rq:queue:default)
  [ "${q:-0}" -ge 1 ] && ok "the backlog is visible: $q job(s) waiting in the queue" || bad "no job waiting in the queue with the worker down"
  say "   restore: worker back to 1"
  k scale deployment/waldo-worker --replicas=1 >/dev/null
  wait_for 120 "the worker" "ready deployment/waldo-worker"
  wait_for 300 "the queue to drain" '[ "$(redis llen rq:queue:default)" = 0 ]' \
    && ok "the queue drained after the worker came back" || bad "the queue did not drain"
  d=$(sql "select count(*) - count(distinct (lost_listing_id, found_listing_id)) from matches")
  [ "$d" = 0 ] && ok "no duplicate matches" || bad "$d duplicate match rows"
}

scenario_release() {
  say "== Bad release: helm upgrade to an image tag that does not exist"
  rev=$(helm --kube-context "$CTX" -n waldo history waldo -o json | sed -n 's/.*"revision":\([0-9]*\).*/\1/p' | tail -1)
  info "revision before: $rev"
  helm --kube-context "$CTX" upgrade waldo "$CHART" -n waldo --reuse-values \
    --set image.tag=does-not-exist --atomic --timeout 150s >"$WORK/helm.txt" 2>&1
  code=$?
  tail -3 "$WORK/helm.txt" | while IFS= read -r l; do info "$l"; done
  [ "$code" != 0 ] && ok "the broken upgrade failed (helm exit $code)" || bad "helm accepted a release that cannot start"
  now=$(helm --kube-context "$CTX" -n waldo list -f '^waldo$' -o json | sed -n 's/.*"status":"\([a-z-]*\)".*/\1/p')
  [ "$now" = deployed ] && ok "the release is back to 'deployed' (rolled back)" || bad "the release status is '$now'"
  info "history: $(helm --kube-context "$CTX" -n waldo history waldo | tail -3 | awk '{print $1, $7, $8}' | tr '\n' ';')"
  not_ready=$(k get deploy --no-headers | awk '{split($2, a, "/"); if (a[1] != a[2]) n++} END {print n+0}')
  [ "$not_ready" = 0 ] && ok "every deployment is fully available after the rollback" || bad "$not_ready deployment(s) not fully available"
  [ "$(http_code /)" = 200 ] && ok "the site still answers" || bad "the site does not answer"
}

# ---------------------------------------------------------------- run

signup || { say "FAIL  could not sign up on $BASE (is the frontend on 8080?)"; exit 1; }
say "Failure injection, $(date -u +%FT%TZ), account $EMAIL"

wanted="${*:-crash matcher storage database worker release}"
for s in $wanted; do
  "scenario_$s" || bad "scenario $s stopped early"
  # A restart of the database ends the session store's sessions only if Redis restarted,
  # but sign in again if a call says otherwise.
  [ "$(call GET /auth/me)" = 200 ] || signin || true
done

say ""
[ "$FAILED" = 0 ] && say "All checks passed." || say "$FAILED check(s) failed."
exit "$([ "$FAILED" = 0 ] && echo 0 || echo 1)"
