# Zeiterfassung (on-premise)

Webbasierte Zeiterfassung für den Betrieb auf dem eigenen Server. Mitarbeiter stempeln im Browser (PC oder Handy), Vorgesetzte sehen ihr Team, die Verwaltung pflegt Mitarbeiter und exportiert Monatsnachweise.

## Stand: Phase 1

| Bereich | Enthalten |
|---|---|
| Stempeln | Kommen, Pause Start, Pause Ende, Gehen – beliebig oft am Tag. Uhrzeit setzt immer der Server. |
| Berechnung | Minutengenau. Soll/Ist je Tag, Woche, Monat. Überstunden-Saldo mit Startwert aus Excel. Feiertage Baden-Württemberg automatisch. Arbeitszeitmodelle mit Gültig-ab-Datum (z. B. Wechsel auf Teilzeit). |
| Pausen (§ 4 ArbZG) | Gestempelte Pausen zählen. Fehlt Pause, wird nur so viel automatisch abgezogen wie nötig (6:10 h ohne Pause → 6:00 h). Pausen unter 15 Min zählen nicht. Abschaltbar. |
| Hinweise | Pause zu kurz, mehr als 10 h, Ruhezeit unter 11 h, „Gehen“ vergessen, Arbeit an Sonn-/Feiertagen. |
| Rollen | Mitarbeiter, Vorgesetzter, Administrator. **Mehrere Vorgesetzte je Mitarbeiter** möglich, jeder davon darf korrigieren. |
| Korrekturen | Vorgesetzte/Admins tragen Stempel nach oder stornieren sie – immer mit Grund. Nichts wird gelöscht. |
| Verwaltung | Mitarbeiter anlegen/bearbeiten, Einmal-Passwort, Konto entsperren, Arbeitszeitmodelle. |
| Export | Monatsnachweis je Mitarbeiter als Excel und CSV, Monatsübersicht aller Mitarbeiter als Excel. |
| Protokoll | Jede Aktion (Login, Stempel, Korrektur, Export, Änderung) im manipulationssicheren Protokoll. |

## Sicherheit

**Anmeldung**
- Passwörter mit Argon2id (64 MiB, 3 Durchläufe)
- Mindestens 12 Zeichen, Passwortwechsel beim ersten Login erzwungen
- Kontosperre nach 5 Fehlversuchen (15 Min) und zusätzliche Drosselung je IP
- Immer dieselbe Fehlermeldung, damit sich keine Benutzernamen erraten lassen

**Sitzungen**
- Serverseitig gespeichert, im Cookie steht nur ein Zufallstoken (`__Host-`-Cookie, `Secure`, `HttpOnly`, `SameSite=Lax`)
- Abmeldung nach 60 Min Inaktivität, spätestens nach 12 h
- Neues Token bei jedem Login, Passwortwechsel beendet alle anderen Sitzungen

**Angriffe über den Browser**
- CSRF-Token in jedem Formular plus Origin-Prüfung bei jeder schreibenden Anfrage
- Strenge Content-Security-Policy (kein Inline-JavaScript, keine fremden Quellen, kein CDN)
- HSTS, `X-Frame-Options: DENY` und weitere Sicherheits-Header

**Manipulationsschutz**
- Stempel können in der Datenbank weder gelöscht noch verändert werden, nur storniert. Datenbank-Trigger verhindern das auch beim Zugriff am Programm vorbei.
- Das Protokoll ist hash-verkettet: Jede nachträgliche Änderung fällt auf (Admin → Protokoll, oder `python -m app.cli check-audit`).
- Die App nutzt ein eingeschränktes Datenbankkonto ohne Recht, das Protokoll zu ändern oder Tabellen zu löschen. Migrationen laufen mit einem separaten Besitzer-Konto.

**Exporte**
- Excel/CSV sind gegen Formel-Injection geschützt (ein Name wie `=HYPERLINK(...)` wird nicht ausgeführt).

**Betrieb**
- Container laufen ohne Root, mit schreibgeschütztem Dateisystem und ohne Linux-Capabilities
- Die Datenbank liegt in einem internen Netz ohne Zugang nach außen
- Nur Caddy ist erreichbar (Port 443), Port 80 leitet auf HTTPS um
- Keine API-Dokumentation öffentlich

**Empfehlungen für den Server**
- Nur aus dem Firmennetz/VPN erreichbar machen, **nicht** ins Internet stellen
- Festplatte verschlüsseln (LUKS bzw. BitLocker beim Hypervisor)
- Regelmäßige Updates (`docker compose pull && docker compose up -d --build`)
- Vor dem Produktivstart eine externe Sicherheitsprüfung (Pentest) durchführen lassen

## Installation

Voraussetzung ist ein Linux-Server, z. B. eine VM mit Ubuntu 24.04 LTS, 2 CPU, 4 GB RAM und 50 GB Platte, mit installiertem Docker Engine und Compose-Plugin.

1. **DNS-Eintrag** anlegen, z. B. `zeit.firma.local` → IP des Servers.

2. **Code auf den Server holen und Passwörter erzeugen:**
   ```bash
   git clone <repo-url> /opt/zeiterfassung && cd /opt/zeiterfassung
   cp .env.example .env && chmod 600 .env
   openssl rand -hex 32   # einmal für OWNER_DB_PASSWORD, einmal für APP_DB_PASSWORD
   nano .env              # SITE_HOST, COMPANY_NAME und beide Passwörter eintragen
   ```

3. **Zertifikat** (eine der beiden Varianten):
   - **Empfohlen bei Active Directory:** Zertifikat für `zeit.firma.local` über die AD-Zertifikatsdienste ausstellen. Als `certs/cert.pem` (inkl. Zwischenzertifikat) und `certs/key.pem` ablegen, dann in `.env` `TLS_MODE=files` setzen.
   - **Ohne eigene CA:** `TLS_MODE=internal`. Caddy erzeugt dann eine eigene CA. Deren Stammzertifikat per Gruppenrichtlinie an alle PCs verteilen (siehe Schritt 5).

4. **Starten und ersten Admin anlegen:**
   ```bash
   docker compose up -d --build
   docker compose exec app python -m app.cli create-admin \
     --username admin --email it@firma.de --first-name Vorname --last-name Nachname --personnel-no 1
   ```
   Das Einmal-Passwort wird nur einmal angezeigt. Beim ersten Login muss es geändert werden.

5. **Nur bei `TLS_MODE=internal`:** Stammzertifikat holen und per GPO verteilen (Computerkonfiguration → Windows-Einstellungen → Sicherheitseinstellungen → Richtlinien für öffentliche Schlüssel → Vertrauenswürdige Stammzertifizierungsstellen):
   ```bash
   docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
   ```

6. **Mitarbeiter anlegen:** Admin → Mitarbeiter → „Neuer Mitarbeiter“. Startwerte aus der bisherigen Excel eintragen: Saldo zum Stichtag und Resturlaub. Vorgesetzte zuordnen, mehrere sind möglich.

## Backup

```bash
openssl rand -hex 32 > backup.key && chmod 600 backup.key   # einmalig
./scripts/backup.sh                                          # erzeugt backups/zeit_<datum>.dump.enc
```

- `backup.key` **zusätzlich getrennt** aufbewahren (Passwort-Tresor). Ohne ihn lässt sich nichts wiederherstellen.
- Täglich per cron: `15 2 * * * cd /opt/zeiterfassung && ./scripts/backup.sh >> backups/backup.log 2>&1`
- Den Ordner `backups/` zusätzlich auf NAS oder einen zweiten Server kopieren.
- Wiederherstellen: `./scripts/restore.sh backups/<datei>.dump.enc`

## Update

```bash
cd /opt/zeiterfassung && ./scripts/backup.sh && git pull && docker compose up -d --build
```

Datenbank-Migrationen laufen beim Start automatisch.

## Entwicklung

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
# PostgreSQL lokal: DB "zeit" und "zeit_test", Benutzer "zeit"/"devpass"
alembic upgrade head
python -m scripts.demo_data              # Demo-Daten (nur Testsystem!)
COOKIE_SECURE=false uvicorn app.main:app --reload
pytest                                   # 47 Tests: Rechenkern, Sicherheit, Rechte, Export
```

## Fahrplan

- **Phase 2:** Abwesenheiten (Urlaub, Krank, Gleitzeit, Schule, Elternzeit) mit Antrag und Genehmigung per E-Mail. Jeder eingetragene Vorgesetzte kann genehmigen. Urlaubskonto mit Übertrag und Verfall zum 31.03. Krankmeldung informiert die Vorgesetzten. Team-Kalender.
- **Phase 3:** Korrekturanträge durch Mitarbeiter, Excel-Import der bisherigen Zeitsaldo-Dateien, weitere Auswertungen.
- **Phase 4:** Anmeldung über Active Directory (LDAP), Zwei-Faktor-Anmeldung für Admins und Vorgesetzte, optional Stempel-Terminal mit RFID.
