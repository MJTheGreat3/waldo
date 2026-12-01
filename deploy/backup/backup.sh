#!/bin/sh
# Backs up what Waldo cannot rebuild: the Postgres database and the photos in object storage.
#
#   deploy/backup/backup.sh [directory]      default: ~/waldo-backups/<UTC timestamp>
#
# Writes postgres.dump (pg_dump custom format), photos.tar and manifest.txt. Photos are copied
# first, then the database: a photo row is written only after its objects, so a dump taken
# second never refers to an object the tar lacks (the other order could). The directory holds
# personal data (emails, password hashes, listings, photos) and is created with mode 700.
# With VAULT=1 it also saves Vault's data volume (vault-data.tar.gz); see docs/runbook.md for
# what is and is not backed up. Needs kubectl with the kind-waldo context.
set -eu

CTX="${KUBE_CONTEXT:-kind-waldo}"
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="${1:-$HOME/waldo-backups/$(date -u +%Y%m%dT%H%M%SZ)}"
k() { kubectl --context "$CTX" -n waldo "$@"; }
psql() { k exec waldo-postgres-0 -- psql -U waldo -d waldo -tA -c "$1" | tr -d '[:space:]'; }

umask 077
mkdir -p "$DEST"
echo "Backing up to $DEST"

k exec -i deploy/waldo-worker -- python -c "$(cat "$HERE/s3_tool.py")" backup > "$DEST/photos.tar"
k exec waldo-postgres-0 -- pg_dump -U waldo -d waldo --format=custom > "$DEST/postgres.dump"

if [ "${VAULT:-0}" = 1 ]; then
  DOCKER_CONTEXT="${DOCKER_CONTEXT:-colima}" docker run --rm --entrypoint tar \
    -v waldo-vault-data:/vault/file:ro "${VAULT_IMAGE:-hashicorp/vault:2.2.2}" \
    czf - -C /vault/file . > "$DEST/vault-data.tar.gz"
fi

{
  echo "taken     $(date -u +%FT%TZ)"
  echo "migration $(psql 'select version_num from alembic_version')"
  for t in users listings listing_photos matches claims; do
    echo "rows      $t $(psql "select count(*) from $t")"
  done
  echo "objects   $(k exec -i deploy/waldo-worker -- python -c "$(cat "$HERE/s3_tool.py")" count)"
  ( cd "$DEST" && shasum -a 256 postgres.dump photos.tar | sed 's/^/sha256    /' )
} > "$DEST/manifest.txt"
cat "$DEST/manifest.txt"
echo "$DEST"
