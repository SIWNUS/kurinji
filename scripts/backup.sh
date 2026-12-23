#!/usr/bin/env bash
# Saves both databases and all uploaded files into one folder, and checks that the copy can be read.
#   scripts/backup.sh                              the local installation, into ./backups
#   FILE=compose.prod.yml KEEP_DAYS=30 scripts/backup.sh /mnt/backup
# The encryption keys (FIELD_ENCRYPTION_KEYS) are not in the backup. Keep them somewhere else; without them bank and ID numbers cannot be read.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
to="${1:-backups}/$(date -u +%Y%m%d-%H%M%S)"
dc() { docker compose -f "${FILE:-compose.yml}" "$@"; }
mkdir -p "$to.part"
trap 'rm -rf "$to.part"' EXIT
dc exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$to.part/live.dump"
dc exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" '"${PRACTICE_DB:-hrms_practice}" > "$to.part/practice.dump"
dc exec -T api tar -C /data/files -czf - . > "$to.part/files.tar.gz"
dc exec -T db pg_restore -l < "$to.part/live.dump" > /dev/null
dc exec -T db pg_restore -l < "$to.part/practice.dump" > /dev/null
tar -tzf "$to.part/files.tar.gz" > /dev/null
(cd "$to.part" && sha256sum -- * > SHA256SUMS)
mv "$to.part" "$to"
trap - EXIT
if [ -n "${KEEP_DAYS:-}" ]; then   # only folders this script made, never anything else in the target
  find "$(dirname "$to")" -maxdepth 1 -type d -regextype posix-extended -regex '.*/[0-9]{8}-[0-9]{6}' -mtime "+$KEEP_DAYS" -exec rm -rf {} +
fi
echo "Saved in $to"
