#!/bin/sh
# Wiederherstellung eines Backups. ACHTUNG: überschreibt die aktuelle Datenbank!
#   ./scripts/restore.sh backups/zeit_2026-12-01_0215.dump.enc
set -eu
cd "$(dirname "$0")/.."
FILE=$1
KEY=${BACKUP_KEY_FILE:-./backup.key}
printf "Datenbank wirklich mit %s überschreiben? (ja/nein) " "$FILE"; read -r a; [ "$a" = "ja" ] || exit 1
docker compose stop app
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:$KEY" -in "$FILE" \
  | docker compose exec -T db pg_restore -U zeit_owner -d zeit --clean --if-exists --no-owner --role=zeit_owner
# Rechte des App-Kontos wiederherstellen (Restore setzt Standardrechte)
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U zeit_owner -d zeit < deploy/postgres/app-grants.sql
docker compose start app
echo "Wiederhergestellt. Protokoll-Integrität prüfen: docker compose exec app python -m app.cli check-audit"
