#!/bin/sh
# Gets the server ready for the demo (docs/demo.md) and says what is not.
#
#   DEMO_PASSWORD=... tests/demo/prepare.sh
#
# Checks every part the demo shows, then makes four demo accounts (or keeps them if they
# exist): demo-alice and demo-bob as users, demo-mod as a moderator, demo-admin as an admin.
# All four use DEMO_PASSWORD. Run on the server Mac from the repo root; tests/demo/cleanup.sh
# deletes the accounts and everything they made. Exit status is the number of problems.
set -u

CTX="${KUBE_CONTEXT:-kind-waldo}"
BASE="${BASE_URL:-http://localhost:8080}"
: "${DEMO_PASSWORD:?set DEMO_PASSWORD (10 or more characters) for the demo accounts}"
PROBLEMS=0
ok() { printf 'ok    %s\n' "$*"; }
bad() { printf 'FIX   %s\n' "$*"; PROBLEMS=$((PROBLEMS + 1)); }
k() { kubectl --context "$CTX" "$@"; }
psql() { k -n waldo exec waldo-postgres-0 -- psql -U waldo -d waldo -tA -c "$1" 2>/dev/null | tr -d '[:space:]'; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

echo "== The parts the demo shows"
notready=$(k -n waldo get deploy,sts --no-headers 2>/dev/null | awk '{split($2, r, "/"); if (r[1] != r[2]) print $1}')
[ -z "$notready" ] && ok "every waldo workload is ready" || bad "not ready: $notready"
served=$(curl -s --max-time 10 "$BASE/" | sed -n 's/.*waldo-version" content="\([^"]*\)".*/\1/p')
git fetch -q origin 2>/dev/null
main=$(git rev-parse --short=8 origin/main)
[ "$served" = "$main" ] && ok "the site serves main ($main)" || bad "the site serves $served, main is $main (a deploy is running or failed)"
[ "$(code "$BASE/api/health/ready")" = 200 ] && ok "the api is ready" || bad "the api is not ready"
[ "$(code http://127.0.0.1:8081/login)" = 200 ] && ok "Jenkins answers on :8081" || bad "Jenkins does not answer on :8081"
domain=$(sed -n 's/^ngrok_domain:[[:space:]]*"\{0,1\}\([^"]*\)"\{0,1\}[[:space:]]*$/\1/p' "$HOME/.waldo-secrets.yml" 2>/dev/null)
hook=$(code "https://$domain/github-webhook/")
[ "$hook" = 405 ] && ok "the GitHub webhook reaches Jenkins through ngrok" || bad "the webhook URL answers $hook, not 405: is ngrok up? (runbook)"
# A cluster made before kind-config.yaml mapped 3000 and 5601 needs port-forwards (runbook).
[ "$(code http://localhost:3000/api/health)" = 200 ] && ok "Grafana on :3000" \
  || bad "Grafana does not answer on :3000: kubectl --context $CTX -n monitoring port-forward svc/grafana 3000"
[ "$(code http://localhost:5601/api/status)" != 000 ] && ok "Kibana on :5601" \
  || bad "Kibana does not answer on :5601: kubectl --context $CTX -n logging port-forward svc/kibana 5601"
sealed=$(curl -s --max-time 5 http://127.0.0.1:8200/v1/sys/seal-status | sed -n 's/.*"sealed":\([a-z]*\).*/\1/p')
[ "$sealed" = false ] && ok "Vault is unsealed" || bad "Vault is sealed or down: unseal it (runbook, Vault)"
disk=$(docker exec waldo-control-plane df --output=pcent /var 2>/dev/null | tail -1 | tr -dc '0-9')
[ "${disk:-100}" -lt 85 ] && ok "disk at ${disk}%" || bad "disk at ${disk}%: Elasticsearch stops writing at 95 and resumes under 90 (runbook, Troubleshooting)"
[ "$(k -n waldo get hpa --no-headers 2>/dev/null | wc -l | tr -d ' ')" -ge 2 ] && ok "both HPAs exist" || bad "an HPA is missing"
[ "$(psql "select version_num from alembic_version")" = "$(ls services/api/migrations/versions | sed -n 's/^\([0-9]\{4\}\)_.*/\1/p' | sort | tail -1)" ] \
  && ok "the database is at the latest migration" || bad "the database is not at the latest migration"

echo "== Demo accounts"
for who in alice bob mod admin; do
  email="demo-$who@example.com"
  name=$(printf '%s' "$who" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')
  r=$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' \
    -d "{\"email\":\"$email\",\"password\":\"$DEMO_PASSWORD\",\"display_name\":\"$name\"}" "$BASE/api/auth/register")
  case "$r" in
    201) ok "made $email" ;;
    409) ok "$email exists" ;;
    *) bad "could not make $email ($r)" ;;
  esac
done
psql "update users set role = 'moderator' where email = 'demo-mod@example.com'" >/dev/null
psql "update users set role = 'admin' where email = 'demo-admin@example.com'" >/dev/null
psql "update users set status = 'active' where email like 'demo-%@example.com'" >/dev/null
roles=$(psql "select string_agg(split_part(email, '@', 1) || '=' || role, ',' order by email) from users where email like 'demo-%@example.com'")
ok "roles: $roles"

echo "== Photos for the matching step (from the evaluation set)"
echo "      lost:  services/matcher/eval/data/astronaut-lost.jpg"
echo "      found: services/matcher/eval/data/astronaut-found.jpg"
echo "      not the same item, for contrast: services/matcher/eval/data/brick-found.jpg"

echo
[ "$PROBLEMS" = 0 ] && echo "Ready for the demo." || echo "$PROBLEMS thing(s) to fix first."
exit "$PROBLEMS"
