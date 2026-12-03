#!/bin/sh
# Verschlüsseltes Datenbank-Backup.
#   Einmalig Schlüssel erzeugen:  openssl rand -hex 32 > backup.key && chmod 600 backup.key
#   (backup.key SEPARAT und sicher aufbewahren, z. B. im Passwort-Tresor – ohne Schlüssel kein Restore!)
#   Täglich per cron:  15 2 * * * cd /opt/zeiterfassung && ./scripts/backup.sh >> backups/backup.log 2>&1
set -eu
cd "$(dirname "$0")/.."
KEY=${BACKUP_KEY_FILE:-./backup.key}
DEST=${BACKUP_DIR:-./backups}
KEEP_DAYS=${BACKUP_KEEP_DAYS:-30}
[ -r "$KEY" ] || { echo "Schlüsseldatei $KEY fehlt" >&2; exit 1; }
mkdir -p "$DEST" && chmod 700 "$DEST"
FILE="$DEST/zeit_$(date +%Y-%m-%d_%H%M).dump.enc"
docker compose exec -T db pg_dump -U zeit_owner -d zeit -Fc \
  | openssl enc -aes-256-cbc -salt -pbkdf2 -iter 600000 -pass "file:$KEY" -out "$FILE"
chmod 600 "$FILE"
# Test: lässt sich die Datei entschlüsseln und ist es ein gültiger Dump?
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:$KEY" -in "$FILE" \
  | docker compose exec -T db pg_restore --list > /dev/null
find "$DEST" -name 'zeit_*.dump.enc' -mtime +"$KEEP_DAYS" -delete
echo "$(date -Iseconds) Backup OK: $FILE"
# Zeitpunkt in der Zeiterfassung vermerken (Admin → Einrichtung zeigt ihn an)
docker compose exec -T app python -m app.cli backup-ok >/dev/null 2>&1 || true
