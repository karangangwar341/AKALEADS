#!/usr/bin/env bash
set -euo pipefail

# Daily encrypted PostgreSQL backup script for AKA Growth Engine
# Required env: PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD (or .pgpass)
# Optional env: BACKUP_DIR (default ./backups), RETENTION_DAYS (default 14), BACKUP_GPG_RECIPIENT

BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_BASE="${BACKUP_DIR}/aka_growth_engine_${TIMESTAMP}.sql.gz"

mkdir -p "${BACKUP_DIR}"
pg_dump --format=plain --no-owner --no-privileges "${PGDATABASE:-aka_growth_engine}" | gzip -9 > "${OUT_BASE}"

if [[ -n "${BACKUP_GPG_RECIPIENT:-}" ]]; then
  gpg --batch --yes --encrypt --recipient "${BACKUP_GPG_RECIPIENT}" --output "${OUT_BASE}.gpg" "${OUT_BASE}"
  rm -f "${OUT_BASE}"
  echo "Encrypted backup created: ${OUT_BASE}.gpg"
else
  echo "Backup created (set BACKUP_GPG_RECIPIENT to encrypt): ${OUT_BASE}"
fi

find "${BACKUP_DIR}" -type f -name "aka_growth_engine_*.sql.gz*" -mtime +"${RETENTION_DAYS}" -delete
