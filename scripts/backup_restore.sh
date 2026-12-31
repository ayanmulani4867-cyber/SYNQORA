#!/usr/bin/env bash
# Backup and restore rehearsal script for CodeZero MongoDB data (synthetic/local use).
set -euo pipefail

DB_NAME="${1:-codezero}"
OUT_DIR="${2:-./backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "${OUT_DIR}"

echo "Backing up MongoDB database '${DB_NAME}' from container codezero-mongo..."
docker exec codezero-mongo mongodump --db="${DB_NAME}" --archive --gzip > "${OUT_DIR}/${DB_NAME}-${STAMP}.archive.gz"
ls -lh "${OUT_DIR}/${DB_NAME}-${STAMP}.archive.gz"
echo "To rehearse restore into a separate DB (e.g. codezero_restore_check):"
echo "  docker exec -i codezero-mongo mongorestore --gzip --archive --nsFrom='${DB_NAME}.*' --nsTo='codezero_restore_check.*' < ${OUT_DIR}/${DB_NAME}-${STAMP}.archive.gz"
