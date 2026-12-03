#!/bin/sh
set -e
# Datenbank-Schema aktualisieren (mit Besitzer-Konto), danach App mit eingeschränktem Konto starten
alembic upgrade head
unset MIGRATION_DATABASE_URL
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${WORKERS:-2}" \
  --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-*}" --no-server-header
