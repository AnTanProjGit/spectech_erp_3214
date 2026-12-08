#!/bin/sh
set -eu

INTERVAL_HOURS="${BACKUP_INTERVAL_HOURS:-24}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

case "$INTERVAL_HOURS" in
  ''|*[!0-9]*) echo "[backup] Invalid BACKUP_INTERVAL_HOURS=$INTERVAL_HOURS" >&2; exit 1 ;;
esac
case "$RETENTION_DAYS" in
  ''|*[!0-9]*) echo "[backup] Invalid BACKUP_RETENTION_DAYS=$RETENTION_DAYS" >&2; exit 1 ;;
esac

mkdir -p /backups

run_backup() {
  stamp="$(date +%Y%m%d_%H%M%S)"
  db_file="/backups/${PGDATABASE}_${stamp}.dump"
  uploads_file="/backups/${PGDATABASE}_${stamp}_uploads.tar.gz"

  echo "[backup] Starting PostgreSQL dump: $db_file"
  pg_dump -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" \
    -Fc --no-owner --no-privileges -f "$db_file"

  base_dir="/backups/${PGDATABASE}_${stamp}_basebackup"
  echo "[backup] Starting PostgreSQL physical base backup: $base_dir"
  mkdir -p "$base_dir"
  if ! pg_basebackup -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" \
    -D "$base_dir" -Fp -Xs -P >/dev/null; then
    echo "[backup] Physical base backup failed; logical dump remains available"
    rm -r -- "$base_dir" 2>/dev/null || true
  fi

  if [ -d /uploads ]; then
    tar -C /uploads -czf "$uploads_file" . 
  fi

  find /backups -type f -name "${PGDATABASE}_*.dump" -mtime "+${RETENTION_DAYS}" -delete
  find /backups -type f -name "${PGDATABASE}_*_uploads.tar.gz" -mtime "+${RETENTION_DAYS}" -delete
  find /backups -mindepth 1 -maxdepth 1 -type d -name "${PGDATABASE}_*_basebackup" -mtime "+${RETENTION_DAYS}" -exec rm -r -- {} +
  echo "[backup] Completed retention cleanup"
}

run_backup
while true; do
  sleep $((INTERVAL_HOURS * 3600))
  run_backup
done
