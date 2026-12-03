# Zeiterfassung (on-premise)

Webbasierte Zeiterfassung für den Betrieb auf dem eigenen Server. Mitarbeiter stempeln im Browser (PC oder Handy), beantragen Urlaub und melden sich krank. Vorgesetzte genehmigen und sehen ihr Team, die Personalabteilung verwaltet Abwesenheiten und Atteste, die Verwaltung pflegt Mitarbeiter und exportiert Monatsnachweise.

## Stand: Phase 4

| Bereich | Enthalten |
|---|---|
| Stempeln | Kommen, Pause Start, Pause Ende, Gehen – beliebig oft am Tag. Uhrzeit setzt immer der Server. |
| Berechnung | Minutengenau. Soll/Ist je Tag, Woche, Monat. Überstunden-Saldo mit Startwert aus Excel. Feiertage Baden-Württemberg automatisch. Arbeitszeitmodelle mit Gültig-ab-Datum (z. B. Wechsel auf Teilzeit). |
| Pausen (§ 4 ArbZG) | Gestempelte Pausen zählen. Fehlt Pause, wird nur so viel automatisch abgezogen wie nötig (6:10 h ohne Pause → 6:00 h). Pausen unter 15 Min zählen nicht. Abschaltbar. |
| Hinweise | Pause zu kurz, mehr als 10 h, Ruhezeit unter 11 h, „Gehen“ vergessen, Arbeit an Sonn-/Feiertagen. |
| Rollen | Mitarbeiter, Vorgesetzter, Personal, Administrator. **Mehrere Vorgesetzte je Mitarbeiter** möglich, jeder davon darf korrigieren und genehmigen. |
| Korrekturen | Vorgesetzte/Admins tragen Stempel nach oder stornieren sie – immer mit Grund. Nichts wird gelöscht. |
| Verwaltung | Mitarbeiter anlegen/bearbeiten, Einmal-Passwort, Konto entsperren, Arbeitszeitmodelle. |
| Abwesenheiten | Urlaub (u), Gleitzeittag (g), Krank (k), Schule (s), Elternzeit (e); Feiertage (f) automatisch. Halbe Tage möglich. |
| Anträge | Urlaub und Gleitzeittage werden beantragt. **Jeder** eingetragene Vorgesetzte kann genehmigen oder ablehnen (Ablehnung mit Grund). E-Mail an die Vorgesetzten, E-Mail zurück an den Mitarbeiter. |
| Krankmeldung | Ohne Genehmigung. Vorgesetzte und Personal bekommen eine E-Mail (nur Zeitraum). **Attest-Upload** (PDF/JPG/PNG), verschlüsselt, **nur Personal kann es öffnen**, automatische Löschung nach Frist. |
| Urlaubskonto | Anspruch, Resturlaub Vorjahr (verfällt am 31.03., einstellbar), genommen/geplant/beantragt, verfügbar. Anträge über das Guthaben werden abgelehnt. Wochenenden, Feiertage und Krankheitstage im Urlaub (§ 9 BUrlG) zählen nicht. |
| Team-Kalender | Monatsansicht. Kollegen der Abteilung sehen nur „abwesend“, Vorgesetzte und Personal sehen die Art. |
| Korrekturanträge | Stempel vergessen oder falsch? Der Mitarbeiter beantragt auf der Tagesseite „Nachtragen“ oder „Stornieren“ (mit Grund, bis 90 Tage zurück). Vorgesetzte bekommen eine E-Mail und genehmigen unter „Anträge“ – erst dann ändert sich die Zeit. |
| Excel-Import | Übernimmt aus der bisherigen Zeitsaldo-Excel je Mitarbeiter Saldo zum Monatsende, Resturlaub, Arbeitszeitmodell und Abwesenheiten (u/k/g/s/e) – mit Vorschau. |
| Freie Tage | Tage, die der Arbeitgeber freiwillig für alle freigibt – **ganzer Tag** (Soll 0, kostet keinen Urlaub) oder **halber Tag** (Soll halbiert, Urlaub kostet dort 0,5 Tage). Schnellknopf für 24.12./31.12. als halbe Tage. Nur Personal/Admin; jede Änderung im Protokoll und sofort (auch rückwirkend) in allen Salden. |
| Auswertung | Jahresübersicht je Mitarbeiter: Ist/Soll, Saldo, Urlaub, Gleitzeittage, Krankheitstage (nur Personal/Admin), Hinweise nach ArbZG. Als Seite und Excel. Vorgesetzte sehen ihr Team. |
| Export | Monatsnachweis je Mitarbeiter als Excel und CSV (mit Abwesenheiten), Monatsübersicht aller Mitarbeiter als Excel inkl. Urlaubs-, Krankheits- und Gleitzeittagen. |
| Protokoll | Jede Aktion (Login, Stempel, Korrektur, Export, Änderung) im manipulationssicheren Protokoll. |
| Zwei-Faktor | FIDO2-Sicherheitsschlüssel (YubiKey) – **Pflicht für alle**, genau ein Schlüssel pro Person. |
| Installation | `sudo ./install.sh zeit.firma.local` – erzeugt alle Schlüssel, startet alles, richtet das Backup ein. Danach **alles im Browser**: Ersteinrichtung mit Einrichtungscode, dann der **Einrichtungs-Assistent** mit Checkliste. |
| Einstellungen | Firmenname, Regeln (Pausenabzug, halbe Tage, Verfall Resturlaub/Überstunden, Attest-Frist), Mailserver mit Testmail, Active Directory mit Verbindungstest, Zertifikat der Firma hochladen, Art der Anmeldung. Passwörter werden verschlüsselt gespeichert. |
| Active Directory | **Einmaliger Import** der Mitarbeiter aus einer AD-Gruppe (Name, Benutzername, Personalnummer, E-Mail, Abteilung, Vorgesetzter → Genehmiger) mit Vorschau – ohne Dienstkonto. Optional **Anmeldung mit dem Windows-Passwort** (plus YubiKey). |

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

Fertige Software: **ein Befehl auf dem Server, alles andere im Browser.**

**Voraussetzung:** ein Linux-Server, z. B. eine VM mit Ubuntu 24.04 LTS (2 CPU, 4 GB RAM, 50 GB Platte), mit Docker
(`curl -fsSL https://get.docker.com | sudo sh`) und einem DNS-Eintrag, z. B. `zeit.firma.local` → IP des Servers.

### 1. Installieren (einmalig, ca. 5 Minuten)

```bash
sudo git clone <repo-url> /opt/zeiterfassung
cd /opt/zeiterfassung
sudo ./install.sh zeit.firma.local
```

`install.sh` erledigt alles, was auf dem Server nötig ist:
- erzeugt alle Passwörter und Schlüssel (`.env`, `backup.key`); niemand muss Passwörter ausdenken oder eintippen,
- baut und startet Datenbank, Anwendung und HTTPS (Caddy),
- richtet das **tägliche verschlüsselte Backup** ein (2:15 Uhr, Ordner `backups/`),
- legt das Stammzertifikat für die Browser als `caddy-root.crt` ab,
- zeigt am Ende die Adresse und den **Einrichtungscode** an.

> **Danach:** `.env` und `backup.key` in den Passwort-Tresor kopieren. Ohne sie lassen sich Backups und Atteste nicht wiederherstellen.
> `caddy-root.crt` per Gruppenrichtlinie an alle PCs verteilen (Computerkonfiguration → Richtlinien → Windows-Einstellungen → Sicherheitseinstellungen → Richtlinien für öffentliche Schlüssel → Vertrauenswürdige Stammzertifizierungsstellen). Wer schon ein Zertifikat aus den AD-Zertifikatsdiensten hat: als `certs/cert.pem` (mit Zwischenzertifikat) und `certs/key.pem` ablegen und `install.sh` erneut starten.

### 2. Ersteinrichtung im Browser

`https://zeit.firma.local/einrichtung` öffnen, den Einrichtungscode eingeben und den ersten Administrator anlegen.
Danach registrierst du deinen YubiKey. Dieses Konto behält immer ein eigenes Passwort und ist damit euer **Notfallzugang**.

Code verloren oder abgelaufen (gilt 7 Tage)? Auf dem Server: `docker compose exec app python -m app.cli setup-code`

### 3. Einrichtungs-Assistent

Nach dem Login zeigt die Startseite „Einrichtung noch nicht abgeschlossen“. Der **Assistent** (Einstellungen → Einrichtung) führt Schritt für Schritt durch und zeigt bei jedem Schritt, ob er erledigt ist:

Bildschirmfotos: [Ersteinrichtung](docs/screenshots/16-ersteinrichtung.png) · [Assistent](docs/screenshots/17-einrichtungs-assistent.png) · [Einstellungen](docs/screenshots/14-einstellungen.png)

| Schritt | Wo | Hinweis |
|---|---|---|
| 1. Firmenname und Regeln | Einstellungen → Allgemein / Regeln | Pausenabzug, halbe Tage, Verfall von Resturlaub (Standard 31.03.) und Überstunden, Aufbewahrung von Attesten |
| 2. Mailserver | Einstellungen → Mailserver | eintragen, speichern, **Testmail senden** |
| 3. Active Directory | Einstellungen → Active Directory | Domain-Controller, Domäne und AD-Gruppe eintragen, speichern, **AD-Verbindung testen**. Der Test sagt, was fehlt (siehe unten) |
| 4. Mitarbeiter | Mitarbeiter → Aus AD übernehmen | einmaliger Import mit Vorschau, ohne Dienstkonto |
| 5. Personal und Vorgesetzte | Mitarbeiter | Rolle „Personal“ vergeben, Genehmiger prüfen |
| 6. Startwerte (optional) | Auswertung → Excel-Import | Saldo und Resturlaub aus der bisherigen Excel |
| 7. Freie Tage (optional) | Auswertung → Freie Tage | z. B. 24.12./31.12. als halbe Tage (ein Klick) |
| 8. Anmeldung (empfohlen) | Einstellungen → Anmeldung | auf **Windows-Passwort** umstellen, erst nach dem Import |
| 9. Backup | – | zeigt, wann das letzte Backup lief (Warnung nach 2 Tagen) |

**Was der AD-Verbindungstest meldet und was zu tun ist:**

| Meldung | Lösung |
|---|---|
| „Zertifikat … wird nicht vertraut“ | Unter Einstellungen → *Zertifikat der Firma* das Stammzertifikat eurer Zertifizierungsstelle hochladen (`.cer` aus Windows geht direkt). Servername genau so eintragen, wie er im Zertifikat des DC steht. |
| „Keine Antwort … Firewall“ | Vom Server zum DC **TCP 636** freigeben (bzw. 389 bei StartTLS). |
| „Servername ist unbekannt (DNS)“ | Schreibweise prüfen oder IP-Adresse eintragen. |
| „lehnt die Verbindung ab“ | Port bzw. Verschlüsselung (LDAPS/StartTLS) prüfen. |

Das Gleiche gilt für den Mailserver: Hat er ein Zertifikat der eigenen CA, reicht dasselbe hochgeladene Stammzertifikat.

**Ohne Active Directory** geht es auch: Schritt 3 überspringen und Mitarbeiter unter Mitarbeiter → „Neuer Mitarbeiter“ anlegen. Jeder bekommt dann ein Einmal-Passwort.

**Resturlaub zum Start** = alle Urlaubstage, die im Startjahr ab dem Stichtag noch zur Verfügung stehen (Rest aus dem Vorjahr plus Rest aus dem laufenden Jahr). Ab dem Folgejahr rechnet das System selbst: Jahresanspruch plus übrig gebliebene Tage. Im Eintritts- und Austrittsjahr wird der Anspruch anteilig gerechnet (1/12 je vollem Monat, § 5 BUrlG).

<details><summary>Ohne install.sh (von Hand)</summary>

```bash
cp .env.example .env && chmod 600 .env
openssl rand -hex 32     # einmal für OWNER_DB_PASSWORD, einmal für APP_DB_PASSWORD
openssl rand -base64 32  # für ATTEST_KEY
nano .env                # SITE_HOST, beide Passwörter und ATTEST_KEY eintragen
openssl rand -hex 32 > backup.key && chmod 600 backup.key
docker compose up -d --build
docker compose exec app python -m app.cli setup-code    # Einrichtungscode
```
Backup per cron: `15 2 * * * cd /opt/zeiterfassung && ./scripts/backup.sh >> backups/backup.log 2>&1`
</details>

## E-Mail-Benachrichtigungen

**So geht's:** Einstellungen → Abschnitt „Mailserver (SMTP)“ ausfüllen, speichern, „Testmail senden“. Das Passwort wird dort verschlüsselt gespeichert (Schlüssel aus `ATTEST_KEY`, liegt nur in der `.env`) und nie wieder angezeigt. Die Variablen in der `.env` (unten) funktionieren weiterhin; ein Wert aus der Oberfläche hat Vorrang.

Das System verschickt E-Mails: „Antrag: Urlaub …“ an die Vorgesetzten (hat jemand keine, an Personal), „Urlaub genehmigt/abgelehnt“ an den Mitarbeiter, Krankmeldungen an Vorgesetzte und Personal (nur Zeitraum, ohne Bemerkung und ohne Attest) sowie Hinweise bei Stornierungen. Mails werden erst nach dem Speichern im Hintergrund verschickt; fällt der Mailserver aus, geht in der Zeiterfassung nichts verloren (der Fehler steht im Log: `docker compose logs app`). Die Zugangsdaten des Mailservers werden **von Hand** in die `.env` eingetragen, die Vorlage steht unten in `.env.example`:

| Variable | Beispiel | Bedeutung |
|---|---|---|
| `SMTP_HOST` | `mail.firma.local` | Mailserver (z. B. Exchange) |
| `SMTP_PORT` | `587` | Port, meist 587 (STARTTLS) |
| `SMTP_STARTTLS` | `true` | Verschlüsselung zum Mailserver |
| `SMTP_USER` / `SMTP_PASSWORD` | `zeiterfassung@firma.de` | Konto zum Versenden (eigenes Funktionspostfach empfohlen) |
| `SMTP_FROM` | `Zeiterfassung <zeiterfassung@firma.de>` | Absender |
| `SMTP_CA_FILE` | `/mail-ca/ca.pem` | Veraltet – besser unter Einstellungen → *Zertifikat der Firma* hochladen |

Port 465 wird automatisch mit direkter TLS-Verbindung genutzt, 587 mit STARTTLS. Das Zertifikat des Mailservers wird immer geprüft. `SMTP_STARTTLS=false` nur bei einem internen Relay ohne Anmeldung verwenden, sonst gehen Passwörter unverschlüsselt durchs Netz.

Danach `docker compose up -d` ausführen. Ist kein `SMTP_HOST` gesetzt, läuft alles ohne E-Mails weiter. Anträge sind dann nur in der Anwendung sichtbar.

## Backup

```bash
openssl rand -hex 32 > backup.key && chmod 600 backup.key   # einmalig
./scripts/backup.sh                                          # erzeugt backups/zeit_<datum>.dump.enc
```

- `backup.key` **zusätzlich getrennt** aufbewahren (Passwort-Tresor). Ohne ihn lässt sich nichts wiederherstellen.
- Täglich per cron: `15 2 * * * cd /opt/zeiterfassung && ./scripts/backup.sh >> backups/backup.log 2>&1`
- Den Ordner `backups/` zusätzlich auf NAS oder einen zweiten Server kopieren.
- Atteste sind im Backup enthalten, aber mit `ATTEST_KEY` verschlüsselt. Den Schlüssel deshalb ebenfalls getrennt aufbewahren.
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
pytest                                   # 99 Tests: Rechenkern, Sicherheit, FIDO2, Rechte, Export, Abwesenheiten, Korrekturen, Import
```

## Fahrplan

- **Phase 2 – Abwesenheiten:** ✅ erledigt (siehe Tabelle oben und „Abwesenheiten“ unten)
- **Phase 3 – Korrekturanträge, Excel-Import, Auswertungen:** ✅ erledigt (siehe „Excel-Import“ unten)
- **Phase 4 – Einstellungen, Active Directory:** ✅ erledigt (siehe „Active Directory“ unten). Am echten DC noch nicht getestet – beim ersten Einrichten die Vorschau des Imports prüfen.
- **Optional:** Stempel-Terminal mit RFID, Monatsabschluss (Sperren abgeschlossener Monate), Zeiten pro Projekt/Ticket.

### Abwesenheiten – wer darf was?

| | Mitarbeiter | Vorgesetzter (für sein Team) | Personal | Administrator |
|---|---|---|---|---|
| Urlaub / Gleitzeittag beantragen | ✔ (für sich) | ✔ (für sich) | ✔ (für sich) | ✔ (für sich) |
| Anträge genehmigen/ablehnen | – | ✔ | ✔ (alle) | ✔ (alle) |
| Krank melden | ✔ (für sich) | ✔ | ✔ | ✔ |
| Schule, Elternzeit, Urlaub direkt eintragen | – | – | ✔ | ✔ |
| Stornieren | eigene Anträge; genehmigten Urlaub, solange er nicht begonnen hat | ✔ (mit Grund) | ✔ (mit Grund) | ✔ (mit Grund) |
| Attest hochladen | ✔ (eigene Krankmeldung) | – | ✔ | – |
| **Attest öffnen** | – | – | **✔** | – |
| Team-Kalender | Abteilung: nur „abwesend“ | Team mit Art | alle mit Art | alle mit Art |

Niemand kann über den eigenen Antrag entscheiden. Abwesenheiten werden nie gelöscht, nur storniert; die App-Datenbankrolle hat auf diese Tabellen kein DELETE-Recht. Jeder Antrag, jede Entscheidung, jeder Attest-Upload und jeder Attest-Abruf steht im Protokoll.

**Auswirkung auf das Zeitkonto:** Urlaub, Krank, Schule und Elternzeit setzen das Soll des Tages auf 0 (halber Tag: die Hälfte). Ein **Gleitzeittag** lässt das Soll stehen und baut damit Überstunden ab. Beantragte, noch nicht genehmigte Tage zählen noch nicht.

**Einstellungen in der `.env`:**

| Variable | Standard | Bedeutung |
|---|---|---|
| `ALLOW_HALF_DAYS` | `true` | Halbe Urlaubs-/Gleitzeit-/Krankheitstage |
| `VACATION_CARRYOVER_UNTIL` | `03-31` | Resturlaub aus dem Vorjahr verfällt nach diesem Tag. Leer = verfällt nie |
| `OVERTIME_EXPIRES_YEAR_END` | `false` | Plusstunden verfallen zum Jahreswechsel (Minusstunden bleiben) |
| `ATTEST_KEY` | leer | Schlüssel für die Attest-Verschlüsselung (`openssl rand -base64 32`). Leer = Upload abgeschaltet |
| `ATTEST_RETENTION_MONTHS` | `12` | Löschfrist für Atteste nach Ende der Krankmeldung |
| `ATTEST_MAX_MB` | `5` | Maximale Dateigröße |

### Atteste

Atteste sind Gesundheitsdaten (Art. 9 DSGVO) und werden deshalb besonders geschützt:
- Nur PDF/JPG/PNG (geprüft am Dateiinhalt, nicht an der Endung), max. 5 MB.
- Verschlüsselt mit AES-256-GCM. Der Schlüssel (`ATTEST_KEY`) liegt nur in der `.env` des Servers, nicht in der Datenbank. Ein gestohlener Datenbank-Dump allein reicht also nicht.
- **Einsehen darf nur die Rolle „Personal“.** Vorgesetzte und Admins (IT) sehen das Dokument nicht, nur den Krankheitszeitraum und dass ein Attest vorliegt. Jeder Abruf wird protokolliert. Hinweis: Ein Admin könnte sich selbst die Rolle Personal geben; das steht dann im Protokoll.
- **Automatische Löschung** des Dokuments nach Ablauf der Aufbewahrungsfrist (`ATTEST_RETENTION_MONTHS`, Prüfung beim Start und alle 6 Stunden, manuell: `docker compose exec app python -m app.cli purge-attests`). Der Krankheitszeitraum selbst bleibt als Teil der Zeiterfassung erhalten, ebenso der Nachweis, dass es ein Attest gab.
- Bitte keine Diagnosen in die Bemerkung schreiben – die Oberfläche weist darauf hin.

**Aufbewahrungsfrist – was das Gesetz sagt:** Für Atteste/AU-Bescheinigungen gibt es **keine eigene gesetzliche Aufbewahrungsfrist**. Nach DSGVO (Art. 5 und 17) gilt: aufbewahren, solange es für den Zweck nötig ist, danach löschen. Maßgebliche Zwecke:

| Zweck | Zeitraum |
|---|---|
| Prüfung der Entgeltfortzahlung, Fortsetzungserkrankungen (EFZG § 3: 6 Wochen, 6- bzw. 12-Monats-Fristen) | 12 Monate |
| Erstattung über die U1-Umlage (nur Betriebe bis 30 Mitarbeiter), Verjährung nach § 6 AAG | 4 Jahre nach Ende des Kalenderjahres |
| Abwehr von Lohnansprüchen (regelmäßige Verjährung § 195 BGB) | 3 Jahre nach Ende des Kalenderjahres |

**Voreinstellung:** Löschung **12 Monate** nach Ende der Krankheit. Nehmt ihr am U1-Verfahren teil, ist eine längere Frist sinnvoll. Die endgültige Frist bitte mit eurem Datenschutzbeauftragten bzw. Steuerberater festlegen und in der `.env` eintragen. Sie steht auch im Verarbeitungsverzeichnis.
- Hinweis: Bei gesetzlich Versicherten ruft der Arbeitgeber die AU seit 2023 elektronisch bei der Krankenkasse ab (eAU). Der Upload ist vor allem für Privatversicherte, Kind-krank-Bescheinigungen oder ärztliche Atteste gedacht.

### Excel-Import – was genau passiert

- Gelesen wird die bisherige Vorlage „Zeitsaldo“: ein Blatt je Monat (auch ausgeblendete) und das Blatt „Urlaub JJJJ“. Die Datei wird nur im Arbeitsspeicher gelesen, nicht gespeichert (max. 3 MB, Schutz gegen manipulierte Dateien).
- Der Saldo wird **wie in der Excel** nachgerechnet: Ein Tag zählt erst mit eingetragener Pause, „g“ zählt 0 Stunden gegen das Soll, u/k/f/e/s zählen weder Ist noch Soll, ein von Hand überschriebener „Übertrag Vormonat“ wird berücksichtigt. Die Vorschau zeigt je Monat den nachgerechneten Saldo und den Wert, den Excel zuletzt angezeigt hat; Abweichungen sind rot markiert.
- Übernommen werden: „Zeiterfassung zählt ab“ (Tag nach dem Stichtag), Start-Saldo, Resturlaub (Anspruch + Übertrag laut Urlaubsblatt minus „u“-Tage bis zum Stichtag), Urlaubstage pro Jahr, Arbeitszeitmodell (Mo–Fr) und die Abwesenheiten als genehmigte Einträge. Alle Werte lassen sich in der Vorschau ändern.
- **Nicht** übernommen werden die einzelnen Kommen/Gehen-Zeiten der Vergangenheit (die Excel kennt keine Pausenzeitpunkte). Die Excel-Dateien deshalb als Nachweis aufbewahren.
- „f“ an Tagen, die kein gesetzlicher Feiertag sind (z. B. 24.12./31.12.), wird als Hinweis angezeigt. Diese Tage unter **Auswertung → Freie Tage** als halbe (oder ganze) freie Tage eintragen.

### Noch offene Entscheidungen (unter Einstellungen → Regeln umschaltbar)

| Thema | Stand |
|---|---|
| Überstunden verfallen zum Jahresende? | **Noch offen.** Schalter „Plusstunden verfallen zum Jahreswechsel“, Standard: kein Verfall. Ein Verfall sollte im Arbeitsvertrag bzw. in einer Betriebsvereinbarung geregelt sein. |
| Resturlaub verfällt zum 31.03.? | Vorläufig **ja** (Einstellung „Resturlaub verfällt nach dem“ = 31.03.; leer = verfällt nie). Achtung: Nach der Rechtsprechung (BAG 2019) verfällt Urlaub nur, wenn der Arbeitgeber rechtzeitig darauf hingewiesen hat. Das Programm zeigt den drohenden Verfall auf dem Dashboard an; den formalen Hinweis bitte zusätzlich schriftlich geben. |
| Halbe Urlaubstage | Vorläufig **ja** (Schalter unter Regeln) |
| 24.12. und 31.12. | Bei euch halbe Arbeitstage. Einmal je Jahr unter **Auswertung → Freie Tage** mit dem Knopf „24.12. und 31.12. als halbe Tage eintragen“ anlegen (fällt einer auf ein Wochenende, wird er übersprungen). |
| Mailserver | Im Browser unter Einstellungen → Mailserver (siehe „E-Mail-Benachrichtigungen“) |

## Active Directory

Alles wird im Browser unter **Einstellungen** eingetragen; auf dem Server muss dafür nichts angefasst werden. Der Einrichtungs-Assistent führt durch die Reihenfolge.

### 1. Einstellungen

| Feld | Beispiel | Hinweis |
|---|---|---|
| Domain-Controller | `dc01.firma.local` | Name, wie er im Zertifikat des DC steht |
| Port / Verschlüsselung | `636` / LDAPS | alternativ 389 mit StartTLS. **Unverschlüsseltes LDAP ist absichtlich nicht möglich.** |
| Domäne | `firma.local` | wird an den Windows-Benutzernamen angehängt (`benutzer@firma.local`) |
| Suchbasis | leer | leer = aus der Domäne (`DC=firma,DC=local`) |
| AD-Gruppe | `Zeiterfassung` | Name oder DN. Alle Mitglieder (auch über verschachtelte Gruppen) werden gelesen. |

Danach **„AD-Verbindung testen“**. Stammt das Zertifikat des DC von eurer eigenen Zertifizierungsstelle, unter *Zertifikat der Firma* deren Stammzertifikat hochladen (`.cer`/`.crt`/`.pem`). Die Firewall muss vom Server zum DC **TCP 636** (bzw. 389 bei StartTLS) erlauben. Das Programm liest nur und schreibt nie ins AD.

### 2. Diese Felder müssen im AD gefüllt sein

| AD-Feld (Attribut) | Anzeige in „AD-Benutzer und -Computer“ | wird zu | Pflicht |
|---|---|---|---|
| `sAMAccountName` | Benutzeranmeldename (Prä-Windows 2000) | Benutzername | ja |
| `userPrincipalName` | Benutzeranmeldename | Windows-Anmeldung | ja |
| `givenName` | Vorname | Vorname | ja |
| `sn` | Nachname | Nachname | ja |
| `mail` | E-Mail | E-Mail für Anträge/Genehmigungen | ja |
| `employeeID` (oder `employeeNumber`) | Attribut-Editor | Personalnummer | ja |
| `department` | Organisation → Abteilung | Abteilung (für den Team-Kalender) | empfohlen |
| `manager` | Organisation → Vorgesetzter | Genehmiger | empfohlen |

`employeeID` wird in der Oberfläche von „AD-Benutzer und -Computer“ nur im Reiter **Attribut-Editor** angezeigt (Ansicht → Erweiterte Features einschalten). Fehlt ein Pflichtfeld, zeigt die Vorschau „fehlt: …“ und die Person wird nicht angelegt. Im AD deaktivierte Konten werden nicht angelegt.

### 3. Einmaliger Import (ohne Dienstkonto)

Admin → Mitarbeiter → **„Aus AD übernehmen“**. Dort meldest du dich mit **deinem eigenen** Windows-Benutzernamen und -Passwort an (jedes normale AD-Konto darf die Gruppe lesen). Das Passwort wird nur für diese Abfrage benutzt und nirgends gespeichert. Ein Dienstkonto ist nicht nötig.

- Die Vorschau zeigt alle Gruppenmitglieder mit Status: **neu**, **schon vorhanden**, **im AD deaktiviert** oder **fehlt: …**. Angelegt wird erst nach „Ausgewählte anlegen“.
- Je Person werden Eintrittsdatum und Rolle gewählt. Wer im AD bei anderen als `manager` eingetragen ist, ist als „Vorgesetzter“ vorbelegt.
- Arbeitszeit (Mo–Fr 8 Std.) und Urlaub (30 Tage) sind Standardwerte. Danach je Person anpassen oder den Excel-Import nutzen.
- Der AD-Vorgesetzte wird als Genehmiger eingetragen, wenn er in der Zeiterfassung existiert. Weitere Genehmiger trägst du im Mitarbeiterformular ein.
- **Die Daten werden nur einmal gezogen.** Danach werden sie nur noch in der Zeiterfassung gepflegt. Ein erneuter Import legt nur neue Personen an und überschreibt nie etwas. Austritte trägst du hier ein (Austrittsdatum / inaktiv).

### 4. Anmeldung: eigenes Passwort oder Windows-Passwort

Einstellbar unter Einstellungen → Anmeldung. **Empfehlung: Windows-Passwort.**

| | Windows-Passwort (empfohlen) | eigenes Passwort |
|---|---|---|
| Passwörter für Mitarbeiter | eins weniger, kein Einmal-Passwort verteilen | zweites Passwort |
| Austritt / Sperre im AD | kommt **sofort** nicht mehr rein | muss zusätzlich hier gesperrt werden |
| Passwortregeln, Ablauf | wie im AD (Gruppenrichtlinie) | eigene Regeln der Zeiterfassung |
| DC nicht erreichbar | Anmeldung nicht möglich (außer Notfall-Admin) | unabhängig |
| YubiKey | Pflicht | Pflicht |

So funktioniert es: Beim Login prüft der Server das Passwort mit einer verschlüsselten Anmeldung am DC (LDAPS) und vergisst es sofort wieder. Danach kommt wie bisher der YubiKey. Angemeldet wird mit dem Windows-Benutzernamen (`m.muster`, `FIRMA\m.muster` oder `m.muster@firma.local`). Das Konto wird hier nach 5 Fehlversuchen für 15 Minuten gesperrt, also bevor die AD-Sperre greift.

Das gilt nur für Konten mit **AD-Anmeldename** (wird beim AD-Import gesetzt, im Mitarbeiterformular änderbar). Konten ohne AD-Anmeldename behalten ihr eigenes Passwort. **Lege mindestens einen Administrator ohne AD-Verknüpfung als Notfallzugang an** (z. B. den ersten Admin aus der Installation). Die Einstellungsseite warnt, wenn keiner da ist.

Reihenfolge (zeigt auch der Assistent): Einstellungen eintragen → Verbindung testen → Import → Anmeldung auf „Windows-Passwort“ stellen. Wer schon ein Einmal-Passwort hatte, meldet sich ab dann einfach mit dem Windows-Passwort an.
