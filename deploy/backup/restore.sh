#!/bin/sh
# Restores a backup made by backup.sh into the running cluster, replacing what is there.
#
#   deploy/backup/restore.sh <directory>
#
# This DELETES the current database contents and every photo object, but only after the backup
# has been checked: its checksums must match the manifest and both files must be readable. It
# stops the api first (so nothing is uploaded while photos are replaced) and the worker while
# the schema is replaced, restores, then starts them again. The api's migration step runs on
# start and finds the restored schema already at its version. Redis is not touched: a session
# whose account is in the backup keeps working, one whose account is not (created after the
# backup) gets a 401 and has to sign in again or register again. Needs the kind-waldo context.
set -eu

CTX="${KUBE_CONTEXT:-kind-waldo}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="${1:?usage: restore.sh <backup directory>}"
k() { kubectl --context "$CTX" -n waldo "$@"; }
s3() { k exec -i deploy/waldo-worker -- python -c "$(cat "$HERE/s3_tool.py")" "$@"; }
wait_ready() { k rollout status "$1" --timeout=300s; }
stopped() { k wait --for=delete pod -l "app.kubernetes.io/name=$1" --timeout=120s || true; }

# Nothing is deleted until the backup is known to be whole.
[ -s "$SRC/postgres.dump" ] && [ -s "$SRC/photos.tar" ] && [ -s "$SRC/manifest.txt" ] \
  || { echo "no postgres.dump, photos.tar and manifest.txt in $SRC"; exit 1; }
( cd "$SRC" && sed -n 's/^sha256    //p' manifest.txt | shasum -a 256 -c - ) \
  || { echo "the backup does not match its checksums: it is damaged, nothing was changed"; exit 1; }
# pg_restore is in the Postgres pod, not on this Mac.
k exec -i waldo-postgres-0 -- pg_restore --list < "$SRC/postgres.dump" > /dev/null \
  || { echo "postgres.dump cannot be read, nothing was changed"; exit 1; }
tar -tf "$SRC/photos.tar" > /dev/null || { echo "photos.tar cannot be read, nothing was changed"; exit 1; }

echo "Restoring from $SRC"
# The worker has the S3 settings and boto3, so it does the photo work; the api goes first so
# that no upload lands between the wipe and the restore.
k scale deployment/waldo-api --replicas=0
stopped waldo-api
s3 wipe
k scale deployment/waldo-worker --replicas=0
stopped waldo-worker

k exec waldo-postgres-0 -- psql -U waldo -d waldo -v ON_ERROR_STOP=1 \
  -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public'
# The extension and the tables come from the dump.
k exec -i waldo-postgres-0 -- pg_restore -U waldo -d waldo --no-owner --exit-on-error < "$SRC/postgres.dump"

# Back to 1, which is what the chart sets for both today (the api's autoscaler takes over from
# there). If worker.replicas changes in the chart, change this too.
k scale deployment/waldo-worker --replicas=1
wait_ready deployment/waldo-worker
s3 restore < "$SRC/photos.tar"
k scale deployment/waldo-api --replicas=1
wait_ready deployment/waldo-api
echo "Restored."
