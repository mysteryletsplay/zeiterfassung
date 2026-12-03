#!/usr/bin/env bash
# Zeiterfassung – Installation mit einem Befehl.
#
#   sudo ./install.sh zeit.firma.local
#
# Erzeugt alle Passwörter und Schlüssel selbst (.env, backup.key), startet das System,
# richtet das tägliche Backup ein und zeigt den Einrichtungscode für den Browser an.
# Alles Weitere (Mailserver, Active Directory, Mitarbeiter …) wird danach im Browser eingetragen.
# Erneut ausführen ist gefahrlos: vorhandene Schlüssel bleiben unverändert (= Update).
set -euo pipefail
cd "$(dirname "$0")"
DIR=$(pwd)

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mFehler: %s\033[0m\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- Voraussetzungen
command -v docker >/dev/null || fail "Docker ist nicht installiert (https://docs.docker.com/engine/install/)."
docker compose version >/dev/null 2>&1 || fail "Das Docker-Compose-Plugin fehlt (Paket docker-compose-plugin)."
command -v openssl >/dev/null || fail "openssl fehlt (apt install openssl)."
docker info >/dev/null 2>&1 || fail "Kein Zugriff auf Docker – bitte mit sudo ausführen."

# ---------------------------------------------------------------- .env
set_env() {  # set_env NAME WERT  (ersetzt die Zeile oder hängt sie an)
  if grep -q "^$1=" .env; then
    sed -i "s|^$1=.*|$1=$2|" .env
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
}
get_env() { grep "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2-; }

HOST=${1:-}
if [ -f .env ]; then
  say "Vorhandene .env gefunden – Schlüssel bleiben unverändert (Update)."
  [ -n "$HOST" ] && set_env SITE_HOST "$HOST"
  HOST=$(get_env SITE_HOST)
else
  if [ -z "$HOST" ]; then
    read -rp "Name des Servers im Netz (DNS), z. B. zeit.firma.local: " HOST
  fi
  [[ "$HOST" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || fail "Ungültiger Servername: '$HOST'"
  umask 077
  cp .env.example .env
  chmod 600 .env
  set_env SITE_HOST "$HOST"
  set_env OWNER_DB_PASSWORD "$(openssl rand -hex 32)"
  set_env APP_DB_PASSWORD "$(openssl rand -hex 32)"
  set_env ATTEST_KEY "$(openssl rand -base64 32)"
  say "Passwörter und Schlüssel erzeugt (.env)."
fi
[ -n "$HOST" ] || fail "SITE_HOST fehlt in .env"

# Eigenes Zertifikat vorhanden? Sonst erzeugt Caddy eine eigene Zertifizierungsstelle.
if [ -f certs/cert.pem ] && [ -f certs/key.pem ]; then
  set_env TLS_MODE files
else
  set_env TLS_MODE internal
fi

if [ ! -f backup.key ]; then
  (umask 077 && openssl rand -hex 32 > backup.key)
  say "Backup-Schlüssel erzeugt (backup.key)."
fi
mkdir -p backups && chmod 700 backups

# ---------------------------------------------------------------- Start
say "Baue und starte die Zeiterfassung (beim ersten Mal einige Minuten) …"
docker compose up -d --build

printf 'Warte auf den Start '
for _ in $(seq 1 90); do
  if docker compose exec -T app python -c \
      "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)" \
      >/dev/null 2>&1; then
    OK=1; break
  fi
  printf '.'; sleep 2
done
echo
[ "${OK:-}" = 1 ] || fail "Die Anwendung startet nicht. Details: docker compose logs app"

# ---------------------------------------------------------------- Backup (täglich 2:15 Uhr)
if [ -w /etc/cron.d ]; then
  cat > /etc/cron.d/zeiterfassung <<EOF
# Zeiterfassung: tägliches verschlüsseltes Backup (angelegt von install.sh)
15 2 * * * root cd $DIR && ./scripts/backup.sh >> backups/backup.log 2>&1
EOF
  chmod 644 /etc/cron.d/zeiterfassung
  BACKUP_MSG="Tägliches Backup um 2:15 Uhr eingerichtet (Ordner backups/)."
else
  BACKUP_MSG="Backup NICHT eingerichtet (kein Root). Bitte: sudo ./install.sh erneut ausführen."
fi

# ---------------------------------------------------------------- Browser-Zertifikat
ROOT_MSG=""
if [ "$(get_env TLS_MODE)" = internal ]; then
  for _ in $(seq 1 15); do
    if docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt >/dev/null 2>&1; then
      ROOT_MSG="Stammzertifikat für die Browser: $DIR/caddy-root.crt – per Gruppenrichtlinie an alle PCs verteilen
  (Computerkonfiguration → Richtlinien → Windows-Einstellungen → Sicherheitseinstellungen →
   Richtlinien für öffentliche Schlüssel → Vertrauenswürdige Stammzertifizierungsstellen)."
      break
    fi
    sleep 2
  done
  [ -n "$ROOT_MSG" ] || ROOT_MSG="Stammzertifikat noch nicht erzeugt – später: docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt"
fi

# ---------------------------------------------------------------- Einrichtungscode
CODE=$(docker compose exec -T app python -m app.cli setup-code 2>/dev/null | tr -d '\r' || true)

say "Fertig."
echo "  Adresse:  https://$HOST"
if [ -n "$CODE" ]; then
  echo "  Ersteinrichtung:  https://$HOST/einrichtung"
  printf '  Einrichtungscode: \033[1m%s\033[0m   (7 Tage gültig, nur für den ersten Administrator)\n' "$CODE"
else
  echo "  Die Ersteinrichtung ist schon erledigt – normal anmelden."
fi
echo "  $BACKUP_MSG"
[ -n "$ROOT_MSG" ] && echo "  $ROOT_MSG"
cat <<EOF

  WICHTIG: Die Dateien .env und backup.key in den Passwort-Tresor kopieren.
  Ohne sie lassen sich Backups und Atteste nicht wiederherstellen.

  Alles Weitere (Mailserver, Active Directory, Mitarbeiter, Regeln) im Browser:
  Der Einrichtungs-Assistent führt nach dem ersten Login Schritt für Schritt durch.
EOF
