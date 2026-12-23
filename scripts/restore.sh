#!/usr/bin/env bash
# Replaces the databases and files with a backup. Everything recorded since that backup is lost.
#   scripts/restore.sh backups/20260401-023000
#   FILE=compose.prod.yml scripts/restore.sh /mnt/backup/20260401-023000
set -euo pipefail
cd "$(dirname "$0")/.."
from="${1:?Name the backup folder}"
dc() { docker compose -f "${FILE:-compose.yml}" "$@"; }
(cd "$from" && sha256sum --quiet -c SHA256SUMS)
if [ "${YES:-}" != 1 ]; then
  read -r -p "This replaces all current records with the backup $(basename "$from"). Type RESTORE to go on: " answer
  [ "$answer" = RESTORE ] || { echo "Nothing was changed."; exit 1; }
fi
dc stop web api worker beat
load() {   # into a new database first, so a damaged backup never destroys the current one
  dc exec -T db sh -c 'dropdb --if-exists -U "$POSTGRES_USER" restoring && createdb -U "$POSTGRES_USER" restoring'
  dc exec -T db sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d restoring' < "$from/$1"
  dc exec -T db sh -c 'n="'"$2"'"; n="${n:-$POSTGRES_DB}"; dropdb --force --if-exists -U "$POSTGRES_USER" "$n" && psql -q -U "$POSTGRES_USER" -d postgres -c "ALTER DATABASE restoring RENAME TO \"$n\""'
}
load live.dump ""
load practice.dump "${PRACTICE_DB:-hrms_practice}"
dc run --rm -T --no-deps api sh -c 'find /data/files -mindepth 1 -delete && tar -C /data/files -xzf -' < "$from/files.tar.gz"
dc exec -T redis sh -c 'redis-cli FLUSHALL' > /dev/null   # remembered answers belong to the old data
dc up -d
echo "Restored $from."
