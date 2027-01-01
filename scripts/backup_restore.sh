#!/usr/bin/env bash
# Production-ready MongoDB backup script for CodeZero.
# Supports either:
#   1) Authenticated/remote MONGO_URI (Atlas, VPS, managed DB):
#        MONGO_URI="mongodb+srv://..." ./scripts/backup_restore.sh codezero ./backups
#   2) Docker container (self-hosted compose or local lab):
#        MONGO_CONTAINER=codezero-mongo ./scripts/backup_restore.sh codezero ./backups
# Never prints MONGO_URI or database passwords.
set -euo pipefail

DB_NAME="${1:-codezero}"
OUT_DIR="${2:-./backups}"
MONGO_CONTAINER="${MONGO_CONTAINER:-codezero-mongo}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${OUT_DIR}/${DB_NAME}-${STAMP}.archive.gz"

mkdir -p "${OUT_DIR}"

if [[ -n "${MONGO_URI:-}" ]]; then
  echo "Backing up MongoDB database '${DB_NAME}' via MONGO_URI..."
  mongodump --uri="${MONGO_URI}" --db="${DB_NAME}" --archive="${OUT_FILE}" --gzip
  ls -lh "${OUT_FILE}"
  echo "To rehearse restore into a separate DB (e.g. codezero_restore_check):"
  echo "  mongorestore --uri=\"\$MONGO_URI\" --gzip --archive=${OUT_FILE} --nsFrom='${DB_NAME}.*' --nsTo='codezero_restore_check.*'"
else
  echo "Backing up MongoDB database '${DB_NAME}' from container '${MONGO_CONTAINER}'..."
  if [[ -n "${MONGO_INITDB_ROOT_USERNAME:-}" && -n "${MONGO_INITDB_ROOT_PASSWORD:-}" ]]; then
    docker exec -e MONGO_PW="${MONGO_INITDB_ROOT_PASSWORD}" "${MONGO_CONTAINER}" \
      sh -c "mongodump --username='${MONGO_INITDB_ROOT_USERNAME}' --password=\"\$MONGO_PW\" --authenticationDatabase=admin --db='${DB_NAME}' --archive --gzip" \
      > "${OUT_FILE}"
  else
    docker exec "${MONGO_CONTAINER}" \
      mongodump --db="${DB_NAME}" --archive --gzip > "${OUT_FILE}"
  fi
  ls -lh "${OUT_FILE}"
  echo "To rehearse restore into a separate DB (e.g. codezero_restore_check):"
  echo "  docker exec -i ${MONGO_CONTAINER} mongorestore --gzip --archive --nsFrom='${DB_NAME}.*' --nsTo='codezero_restore_check.*' < ${OUT_FILE}"
fi
