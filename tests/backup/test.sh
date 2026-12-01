#!/bin/sh
# Backup and restore test: put known data in, back it up, destroy it, restore it, and check
# that everything that was there is back and the app works.
#
#   tests/backup/test.sh
#
# Run on the server Mac from the repo root, when nothing else is using the cluster: the restore
# stops the api and the worker for a minute or two. It makes a throwaway account with one
# listing and one photo, deletes them at the end, and writes reports/backup/results.txt (exit
# status non-zero if any check failed). The backup it takes is kept in reports/backup/data
# (mode 700), with the throwaway account in it; delete that directory when you are done.
set -u

CTX="${KUBE_CONTEXT:-kind-waldo}"
BASE="${BASE_URL:-http://localhost:8080}"
PHOTO="${PHOTO:-services/matcher/tests/images/chelsea.jpg}"
OUT="reports/backup"
DATA="$OUT/data"
WORK=$(mktemp -d)
EMAIL="backup-test-$$@example.com"
PASSWORD="Backup-Test-$$-pass"
mkdir -p "$OUT"
: > "$OUT/results.txt"
FAILED=0

k() { kubectl --context "$CTX" -n waldo "$@"; }
say() { printf '%s\n' "$*" | tee -a "$OUT/results.txt"; }
ok() { say "PASS  $*"; }
bad() { say "FAIL  $*"; FAILED=$((FAILED + 1)); }
psql() { k exec waldo-postgres-0 -- psql -U waldo -d waldo -tA -c "$1" 2>/dev/null | tr -d '[:space:]'; }
sha() { shasum -a 256 | cut -d' ' -f1; }
id_of() { sed -n 's/.*"id":"\([^"]*\)".*/\1/p' "$1" | head -1; }
iso() { date -u -v-"$1"d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d "$1 days ago" +%Y-%m-%dT%H:%M:%SZ; }

call() { # method path [curl args] -> status; body in $WORK/body
  method=$1; path=$2; shift 2
  curl -s -o "$WORK/body" -w '%{http_code}' -X "$method" -b "$WORK/jar" -c "$WORK/jar" \
    -H "X-CSRF-Token: ${CSRF:-}" --max-time 30 "$@" "$BASE/api$path" || echo 000
}
login_body() { printf '{"email":"%s","password":"%s"}' "$EMAIL" "$PASSWORD"; }
signin() {
  code=$(curl -s -o "$WORK/body" -w '%{http_code}' -c "$WORK/jar" -H 'Content-Type: application/json' \
    -d "$(login_body)" "$BASE/api/auth/login")
  CSRF=$(sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p' "$WORK/body")
  [ "$code" = 200 ] && [ -n "$CSRF" ]
}
wait_for() { # seconds, condition
  i=0
  while [ "$i" -lt "$1" ]; do eval "$2" >/dev/null 2>&1 && return 0; sleep 3; i=$((i + 3)); done
  return 1
}

cleanup() {
  signin >/dev/null 2>&1 && call DELETE /auth/me -H 'Content-Type: application/json' \
    -d "{\"password\":\"$PASSWORD\"}" >/dev/null
  psql "delete from users where email = '$EMAIL'" >/dev/null
  rm -rf "$WORK"
}
trap cleanup EXIT

say "Backup and restore test, $(date -u +%FT%TZ)"

# ---- 1. known data
code=$(curl -s -o "$WORK/body" -w '%{http_code}' -c "$WORK/jar" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"display_name\":\"Backup Test\",\"password\":\"$PASSWORD\"}" \
  "$BASE/api/auth/register")
CSRF=$(sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p' "$WORK/body")
[ "$code" = 201 ] || { say "FAIL  could not register on $BASE ($code)"; exit 1; }
call POST /listings -H 'Content-Type: application/json' -d "{\"kind\":\"found\",\"title\":\"Backup test umbrella\",\"description\":\"A grey umbrella found near the library.\",\"category\":\"other\",\"area\":\"Library\",\"occurred_from\":\"$(iso 3)\",\"occurred_to\":\"$(iso 2)\"}" >/dev/null
LISTING=$(id_of "$WORK/body")
call POST "/listings/$LISTING/photos" -F "file=@$PHOTO;type=image/jpeg" >/dev/null
PHOTO_ID=$(id_of "$WORK/body")
[ "$(call POST "/listings/$LISTING/publish")" = 200 ] || { say "FAIL  could not publish the test listing"; exit 1; }
BEFORE_SHA=$(curl -s "$BASE/api/photos/$PHOTO_ID" | sha)
say "      test listing $LISTING, photo $PHOTO_ID, photo sha256 $(printf %s "$BEFORE_SHA" | cut -c1-12)..."

# ---- 2. back up
rm -rf "$DATA"
T0=$(date +%s)
sh deploy/backup/backup.sh "$DATA" > "$WORK/backup.log" 2>&1 \
  && ok "backup finished in $(($(date +%s) - T0)) s ($(wc -c < "$DATA/postgres.dump" | tr -d ' ') bytes of database, $(wc -c < "$DATA/photos.tar" | tr -d ' ') bytes of photos)" \
  || { bad "backup failed"; tail -5 "$WORK/backup.log"; exit 1; }
# Matches and claims can change after a backup (the worker is still matching), so only the
# tables this test writes are compared.
grep -E '^(migration|objects|rows +(users|listings|listing_photos) )' "$DATA/manifest.txt" > "$WORK/before.txt"

# ---- 3. destroy
psql "delete from listings where id = '$LISTING'" >/dev/null
psql "delete from users where email = '$EMAIL'" >/dev/null
k exec -i deploy/waldo-worker -- python -c "$(cat deploy/backup/s3_tool.py)" wipe 2>/dev/null
gone=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/listings/$LISTING")
[ "$gone" = 404 ] && ok "the data is gone: the listing answers 404" || bad "the listing answers $gone after the data was deleted"
signin && bad "the test account can still sign in after it was deleted" || ok "the test account cannot sign in"

# ---- 4. restore
T1=$(date +%s)
sh deploy/backup/restore.sh "$DATA" > "$WORK/restore.log" 2>&1 \
  && ok "restore finished in $(($(date +%s) - T1)) s" \
  || { bad "restore failed"; tail -8 "$WORK/restore.log"; exit 1; }

# ---- 5. verify
wait_for 120 '[ "$(curl -s -o /dev/null -w "%{http_code}" "$BASE/api/listings")" = 200 ]' \
  && ok "the api answers" || bad "the api does not answer after the restore"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/listings/$LISTING")" = 200 ] \
  && ok "the test listing is back" || bad "the test listing is not back"
signin && ok "the test account signs in with its old password" || bad "the test account cannot sign in"
AFTER_SHA=$(curl -s "$BASE/api/photos/$PHOTO_ID" | sha)
[ "$BEFORE_SHA" = "$AFTER_SHA" ] && ok "the photo is byte for byte the same" || bad "the photo differs after the restore"
{
  echo "migration $(psql 'select version_num from alembic_version')"
  for t in users listings listing_photos; do echo "rows      $t $(psql "select count(*) from $t")"; done
  echo "objects   $(k exec -i deploy/waldo-worker -- python -c "$(cat deploy/backup/s3_tool.py)" count 2>/dev/null)"
} > "$WORK/after.txt"
# The manifest pads names with spaces; compare words only.
norm() { sed 's/  */ /g' "$1"; }
if [ "$(norm "$WORK/before.txt")" = "$(norm "$WORK/after.txt")" ]; then
  ok "migration version, row counts and object count are the same as before"
else
  bad "counts differ"; diff "$WORK/before.txt" "$WORK/after.txt" | sed 's/^/      /' | tee -a "$OUT/results.txt"
fi

say ""
[ "$FAILED" = 0 ] && say "All checks passed." || say "$FAILED check(s) failed."
exit "$([ "$FAILED" = 0 ] && echo 0 || echo 1)"
