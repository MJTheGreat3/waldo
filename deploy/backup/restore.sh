#!/bin/sh
# Restores a backup made by backup.sh into the running cluster, replacing what is there.
#
#   deploy/backup/restore.sh <directory>
#
# This DELETES the current database contents and every photo object first. It stops the api and
# the worker while it works (so nothing writes), restores, then starts them again. The api's
# migration step runs on start and finds the restored schema already at its version. Sessions
# live in Redis and are not restored: everyone signs in again. Needs the kind-waldo context.
set -eu

CTX="${KUBE_CONTEXT:-kind-waldo}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="${1:?usage: restore.sh <backup directory>}"
[ -s "$SRC/postgres.dump" ] && [ -s "$SRC/photos.tar" ] || { echo "no postgres.dump and photos.tar in $SRC"; exit 1; }
k() { kubectl --context "$CTX" -n waldo "$@"; }
s3() { k exec -i deploy/waldo-worker -- python -c "$(cat "$HERE/s3_tool.py")" "$@"; }
wait_ready() { k rollout status "$1" --timeout=300s; }

echo "Restoring from $SRC"
# Photos first need the worker (it has the S3 settings and boto3); the database needs it stopped.
s3 wipe
k scale deployment/waldo-api deployment/waldo-worker --replicas=0
k wait --for=delete pod -l app.kubernetes.io/name=waldo-api --timeout=120s || true
k wait --for=delete pod -l app.kubernetes.io/name=waldo-worker --timeout=120s || true

k exec waldo-postgres-0 -- psql -U waldo -d waldo -v ON_ERROR_STOP=1 \
  -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public'
# --clean is not needed on an empty schema; the extension and tables come from the dump.
k exec -i waldo-postgres-0 -- pg_restore -U waldo -d waldo --no-owner --exit-on-error < "$SRC/postgres.dump"

k scale deployment/waldo-worker --replicas=1
wait_ready deployment/waldo-worker
s3 restore < "$SRC/photos.tar"
k scale deployment/waldo-api --replicas=1
wait_ready deployment/waldo-api
echo "Restored. Everyone has to sign in again."
