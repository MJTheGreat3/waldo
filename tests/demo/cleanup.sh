#!/bin/sh
# Deletes the demo accounts made by prepare.sh, with their listings, claims and photo files.
#
#   DEMO_PASSWORD=... tests/demo/cleanup.sh
#
# Each account is deleted through the api (DELETE /auth/me), as a user would, so its photo
# files go from storage too. A moderator may have suspended demo-bob during the demo, so he
# is reinstated first, or he could not sign in to delete himself.
set -u

CTX="${KUBE_CONTEXT:-kind-waldo}"
BASE="${BASE_URL:-http://localhost:8080}"
: "${DEMO_PASSWORD:?set DEMO_PASSWORD to the password of the demo accounts}"
JAR=$(mktemp)
trap 'rm -f "$JAR"' EXIT

kubectl --context "$CTX" -n waldo exec waldo-postgres-0 -- psql -U waldo -d waldo -qc \
  "update users set status = 'active' where email like 'demo-%@example.com'" >/dev/null
for who in alice bob mod admin; do
  email="demo-$who@example.com"
  body=$(curl -s -c "$JAR" -w '\n%{http_code}' -H 'Content-Type: application/json' \
    -d "{\"email\":\"$email\",\"password\":\"$DEMO_PASSWORD\"}" "$BASE/api/auth/login")
  csrf=$(printf '%s' "$body" | sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p')
  if [ -z "$csrf" ]; then
    case "$(printf '%s' "$body" | tail -1)" in
      429) echo "FAIL  $email (too many sign-in attempts: wait 15 minutes and run this again)" ;;
      *) echo "skip  $email (no such account, or another password)" ;;
    esac
    continue
  fi
  r=$(curl -s -o /dev/null -w '%{http_code}' -b "$JAR" -X DELETE -H "X-CSRF-Token: $csrf" \
    -H 'Content-Type: application/json' -d "{\"password\":\"$DEMO_PASSWORD\"}" "$BASE/api/auth/me")
  [ "$r" = 204 ] && echo "gone  $email" || echo "FAIL  $email ($r)"
done
