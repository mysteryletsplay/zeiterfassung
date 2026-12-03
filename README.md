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
| Zwei-Faktor | FIDO2-Sicherheitsschlüssel (YubiKey) – **Pflicht für alle**, genau ein Schlüssel pro Person. |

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

**Sicherheitsschlüssel (FIDO2/WebAuthn, z. B. YubiKey)**
- Nach dem Passwort muss der Schlüssel angetippt werden. Ein gestohlenes Passwort allein reicht dann nicht.
- Phishing-sicher: Der Schlüssel antwortet nur der echten Adresse (`SITE_HOST`), nicht einer nachgebauten Seite.
- **Pflicht für alle Mitarbeiter** (`REQUIRE_2FA_ROLES=admin,manager,employee`). Ohne Schlüssel ist nach dem Login nur die Einrichtungsseite erreichbar.
- **Genau ein Schlüssel pro Person.** Ein zweiter wird abgelehnt. Mitarbeiter können ihren Schlüssel nicht selbst entfernen.
- Erkennung geklonter Schlüssel über den Signaturzähler. Fehlversuche zählen zur Kontosperre.
- In der Mitarbeiterliste sieht die Verwaltung, wer noch „kein Schlüssel“ eingerichtet hat.

**Schlüssel verloren oder defekt**

1. Admin → Mitarbeiter → „Sicherheitsschlüssel zurücksetzen“. Der alte Schlüssel wird gesperrt, alle Sitzungen enden, und es entsteht ein **neues Einmal-Passwort**.
2. Das Einmal-Passwort persönlich übergeben. Der Mitarbeiter meldet sich an, setzt ein eigenes Passwort und registriert den neuen Schlüssel.
3. Warum ein neues Passwort? Sonst könnte jemand, der das alte Passwort kennt, in der Zwischenzeit seinen eigenen Schlüssel registrieren.

Ein Admin kann seinen eigenen Schlüssel nicht selbst zurücksetzen. Das übernimmt ein zweiter Admin. **Empfehlung: mindestens zwei Admin-Konten.** Im Notfall (einziger Admin, Schlüssel weg) direkt auf dem Server:
`docker compose exec app python -m app.cli reset-2fa --username <name>`
- YubiKey 5 NFC funktioniert auch am Handy (an die Rückseite halten). Voraussetzung ist immer HTTPS mit dem richtigen Servernamen, nicht über die IP-Adresse.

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

6. **YubiKeys:** Jeder Mitarbeiter bekommt einen eigenen YubiKey und registriert ihn beim ersten Login, direkt nach dem Passwortwechsel. Der erste Admin macht das genauso.

7. **Mitarbeiter anlegen:** Admin → Mitarbeiter → „Neuer Mitarbeiter“. Startwerte aus der bisherigen Excel eintragen: Saldo zum Stichtag und Resturlaub. Vorgesetzte zuordnen, mehrere sind möglich.

## E-Mail-Benachrichtigungen (später eintragen)

Ab Phase 2 verschickt das System E-Mails, z. B. „Urlaubsantrag von …“ an die Vorgesetzten, „Urlaub genehmigt“ an den Mitarbeiter und Krankmeldungen an die Vorgesetzten. Die Zugangsdaten des Mailservers werden **von Hand** in die `.env` eingetragen, die Vorlage steht unten in `.env.example`:

| Variable | Beispiel | Bedeutung |
|---|---|---|
| `SMTP_HOST` | `mail.firma.local` | Mailserver (z. B. Exchange) |
| `SMTP_PORT` | `587` | Port, meist 587 (STARTTLS) |
| `SMTP_STARTTLS` | `true` | Verschlüsselung zum Mailserver |
| `SMTP_USER` / `SMTP_PASSWORD` | `zeiterfassung@firma.de` | Konto zum Versenden (eigenes Funktionspostfach empfohlen) |
| `SMTP_FROM` | `Zeiterfassung <zeiterfassung@firma.de>` | Absender |

Danach `docker compose up -d` ausführen. Ist kein `SMTP_HOST` gesetzt, läuft alles ohne E-Mails weiter. Anträge sind dann nur in der Anwendung sichtbar.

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
pytest                                   # 60 Tests: Rechenkern, Sicherheit, FIDO2, Rechte, Export
```

## Fahrplan

- **Phase 2 – Abwesenheiten:**
  - Arten aus der bisherigen Excel: Gleitzeit (g), Krank (k), Urlaub (u), Feiertag (f, automatisch), Elternzeit (e), Schule (s)
  - Urlaub per Antrag. Genehmigen darf **jeder** eingetragene Vorgesetzte. E-Mail an die Vorgesetzten und die Rückmeldung an den Mitarbeiter laufen über das System.
  - Krankmeldung braucht **keine Genehmigung**, die Vorgesetzten werden nur informiert (Zeitraum, **ohne** Attest). Optional kann ein **Attest bzw. eine AU-Bescheinigung hochgeladen** werden (siehe unten).
  - Neue Rolle **Personal** (Personalabteilung). Sie sieht Atteste und Abwesenheiten aller Mitarbeiter.
  - Urlaubskonto mit Resturlaub
  - Team-Kalender
- **Phase 3:** Korrekturanträge durch Mitarbeiter, Excel-Import der bisherigen Zeitsaldo-Dateien, weitere Auswertungen.
- **Phase 4:** optional ein Stempel-Terminal mit RFID.
- **Zum Schluss:** Anmeldung über Active Directory (siehe unten).

### Attest-Upload (geplant für Phase 2)

Atteste sind Gesundheitsdaten (Art. 9 DSGVO) und werden deshalb besonders geschützt:
- Nur PDF/JPG/PNG und begrenzte Größe. Dateien werden verschlüsselt gespeichert, nicht im Klartext auf der Platte.
- **Einsehen darf nur die Rolle „Personal“.** Vorgesetzte und Admins (IT) sehen das Dokument nicht, nur den Krankheitszeitraum. Jeder Abruf wird protokolliert.
- **Automatische Löschung** des Dokuments nach Ablauf der Aufbewahrungsfrist (`ATTEST_RETENTION_MONTHS`). Der Krankheitszeitraum selbst bleibt als Teil der Zeiterfassung erhalten.

**Aufbewahrungsfrist – was das Gesetz sagt:** Für Atteste/AU-Bescheinigungen gibt es **keine eigene gesetzliche Aufbewahrungsfrist**. Nach DSGVO (Art. 5 und 17) gilt: aufbewahren, solange es für den Zweck nötig ist, danach löschen. Maßgebliche Zwecke:

| Zweck | Zeitraum |
|---|---|
| Prüfung der Entgeltfortzahlung, Fortsetzungserkrankungen (EFZG § 3: 6 Wochen, 6- bzw. 12-Monats-Fristen) | 12 Monate |
| Erstattung über die U1-Umlage (nur Betriebe bis 30 Mitarbeiter), Verjährung nach § 6 AAG | 4 Jahre nach Ende des Kalenderjahres |
| Abwehr von Lohnansprüchen (regelmäßige Verjährung § 195 BGB) | 3 Jahre nach Ende des Kalenderjahres |

**Voreinstellung:** Löschung **12 Monate** nach Ende der Krankheit. Nehmt ihr am U1-Verfahren teil, ist eine längere Frist sinnvoll. Die endgültige Frist bitte mit eurem Datenschutzbeauftragten bzw. Steuerberater festlegen und in der `.env` eintragen. Sie steht auch im Verarbeitungsverzeichnis.
- Hinweis: Bei gesetzlich Versicherten ruft der Arbeitgeber die AU seit 2023 elektronisch bei der Krankenkasse ab (eAU). Der Upload ist vor allem für Privatversicherte, Kind-krank-Bescheinigungen oder ärztliche Atteste gedacht.

### Noch offene Entscheidungen (als Einstellung vorgesehen)

| Thema | Stand |
|---|---|
| Überstunden verfallen zum Jahresende? | **Noch offen.** Wird als Schalter gebaut, Standard: kein Verfall. Ein Verfall sollte im Arbeitsvertrag bzw. in einer Betriebsvereinbarung geregelt sein. |
| Resturlaub verfällt zum 31.03.? | Vorläufig **ja**, als Einstellung änderbar |
| Halbe Urlaubstage | Vorläufig **ja**, als Einstellung änderbar |
| Mailserver | Wird später von Hand eingetragen (siehe „E-Mail-Benachrichtigungen“) |

## Active Directory (zum Schluss)

Geplant ist die Anmeldung mit dem Windows-Passwort über LDAPS gegen das AD, weiterhin mit dem YubiKey als zweitem Faktor. Vorbereitet ist bereits:
- Der Benutzername in der Zeiterfassung entspricht dem AD-Anmeldenamen (`sAMAccountName`).
- Lokale Konten bleiben als Notzugang für Admins erhalten.

Später nötig:
- Adresse des Domänencontrollers (`ldaps://dc.firma.local`)
- Ein Dienstkonto mit Leserechten
- Optional eine AD-Gruppe, deren Mitglieder sich anmelden dürfen
