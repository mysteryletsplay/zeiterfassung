# Zeiterfassung (on-premise)

Webbasierte Zeiterfassung für den Betrieb auf dem eigenen Server. Mitarbeiter stempeln im Browser (PC oder Handy), beantragen Urlaub und melden sich krank. Vorgesetzte genehmigen und sehen ihr Team, die Personalabteilung verwaltet Abwesenheiten und Atteste, Administratoren pflegen Konten und Einstellungen. Anmeldung immer mit **YubiKey**.

**Version 1.0** – Dezember 2026

![Stempeln](docs/screenshots/03-stempeln.png)

## Dokumentation

| Für wen | Dokument |
|---|---|
| alle Mitarbeiter | [Handbuch für Mitarbeiter](docs/handbuch-mitarbeiter.md) – anmelden, stempeln, Korrektur, Urlaub, krank melden |
| Vorgesetzte | [Handbuch für Vorgesetzte](docs/handbuch-vorgesetzte.md) – Anträge, Team-Kalender, Zeiten korrigieren |
| Personalabteilung | [Handbuch für Personal](docs/handbuch-personal.md) – Abwesenheiten, Atteste, Urlaubskonto, Auswertung, freie Tage, Excel-Import |
| Administratoren | [Handbuch für Administratoren](docs/handbuch-admin.md) – Einrichtungs-Assistent, Einstellungen, Konten, Rollen |
| IT / Betrieb | [Betriebshandbuch](docs/betrieb.md) – Installation, Zertifikate, Active Directory, Mail, Backup, Update, Notfälle, Sicherheit |
| Datenschutz, Betriebsrat | [Datenschutz-Übersicht](docs/datenschutz.md) – Daten, Rechte, Aufbewahrungsfristen, TOMs |

## Funktionen

| Bereich | Enthalten |
|---|---|
| Stempeln | Kommen, Pause Start, Pause Ende, Gehen – beliebig oft am Tag. Die Uhrzeit setzt immer der Server. Am PC und am Handy. |
| Berechnung | Minutengenau. Soll/Ist je Tag, Woche, Monat. Überstunden-Saldo. Feiertage Baden-Württemberg automatisch. Arbeitszeitmodelle mit Gültig-ab-Datum (z. B. Wechsel auf Teilzeit). |
| Pausen (§ 4 ArbZG) | Fehlt Pause, wird nur so viel abgezogen wie nötig (6:10 h ohne Pause → 6:00 h). Hinweise bei mehr als 10 h, Ruhezeit unter 11 h, vergessenem „Gehen“, Arbeit an Sonn-/Feiertagen. |
| Korrekturen | Mitarbeiter beantragen Nachtragen/Stornieren (bis 90 Tage zurück), Vorgesetzte genehmigen oder korrigieren direkt – immer mit Grund, nichts wird gelöscht. |
| Abwesenheiten | Urlaub und Gleitzeittag (mit Antrag), Krank (ohne Antrag), Schule, Elternzeit. Halbe Tage. Urlaubskonto mit Resturlaub und Verfall. |
| Freie Tage | 24.12. und 31.12. als halbe Tage mit einem Klick, weitere freie Tage frei eintragbar. |
| Atteste | Upload durch Mitarbeiter oder Personal, verschlüsselt, **nur Personal kann sie öffnen**, automatische Löschung nach Frist. |
| Team-Kalender | Kollegen sehen nur „abwesend“, Vorgesetzte und Personal die Art. |
| Auswertung, Export | Jahresübersicht mit ArbZG-Hinweisen, Monatsnachweis (Excel/CSV), Monatsübersicht aller Mitarbeiter. |
| Excel-Import | Startwerte aus der bisherigen Zeitsaldo-Excel mit Vorschau und Abgleich. |
| Rollen | Mitarbeiter, Vorgesetzter, Personal, Administrator. Mehrere Vorgesetzte je Mitarbeiter. |
| Active Directory | Einmaliger Import aus einer AD-Gruppe, optional Anmeldung mit dem Windows-Passwort. Ohne Dienstkonto, nur lesend. |
| E-Mail | Anträge, Entscheidungen, Krankmeldungen, Stornierungen. |
| Sicherheit | YubiKey (FIDO2) für alle Pflicht, manipulationssicheres Protokoll, verschlüsselte Backups. Details im [Betriebshandbuch](docs/betrieb.md#sicherheit). |
| Einrichtung | `install.sh`, danach alles im Browser: Ersteinrichtung mit Einrichtungscode und Einrichtungs-Assistent. |

## Schnellstart

Voraussetzungen: Linux-Server mit Docker, DNS-Eintrag (z. B. `zeit.firma.local`). Ausführlich im [Betriebshandbuch](docs/betrieb.md#installation).

```bash
sudo git clone <repo-url> /opt/zeiterfassung
cd /opt/zeiterfassung
sudo ./install.sh zeit.firma.local
```

1. `.env` und `backup.key` in den Passwort-Tresor kopieren.
2. `caddy-root.crt` per Gruppenrichtlinie als vertrauenswürdige Stammzertifizierungsstelle verteilen (oder eigenes Zertifikat nach `certs/`).
3. `https://zeit.firma.local/einrichtung` öffnen, angezeigten Einrichtungscode eingeben, ersten Administrator anlegen, YubiKey registrieren.
4. Der Einrichtungs-Assistent führt durch Firmenname, Mailserver, Active Directory, Mitarbeiter, Rollen, Excel-Import, freie Tage und Backup.

![Einrichtungs-Assistent](docs/screenshots/17-einrichtung.png)

**Update:** `sudo ./scripts/backup.sh && sudo git pull && sudo ./install.sh`

## Vor dem Produktivstart

- [ ] Am echten Domain-Controller den Verbindungstest und die Import-Vorschau prüfen (getestet wurde gegen einen LDAP-Server, nicht gegen ein echtes AD).
- [ ] Regeln unter Einstellungen → Regeln bestätigen: Verfall Resturlaub (Voreinstellung 31.03.), Verfall Plusstunden (Voreinstellung: nein), halbe Urlaubstage (ja), Löschfrist Atteste (12 Monate).
- [ ] Freie Tage für das laufende Jahr eintragen (24.12./31.12.).
- [ ] Mindestens zwei Administratoren, einer davon ohne AD-Anmeldename (Notfallzugang).
- [ ] Wiederherstellung eines Backups einmal auf einer Test-VM üben.
- [ ] Datenschutz: Mitarbeiter informieren, Betriebsrat beteiligen, siehe [offene Punkte](docs/datenschutz.md#offene-punkte-vor-dem-start).
- [ ] Empfehlung: externe Sicherheitsprüfung (Pentest).

## Entwicklung

Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16, Caddy. Oberfläche serverseitig mit Jinja2, ohne fremde JavaScript-Bibliotheken.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
# PostgreSQL lokal: DB "zeit" und "zeit_test", Benutzer "zeit"/"devpass"
alembic upgrade head
python -m scripts.demo_data              # Demo-Daten (nur Testsystem!)
COOKIE_SECURE=false uvicorn app.main:app --reload
pytest                                   # 123 Tests
```

| Ordner | Inhalt |
|---|---|
| `app/` | Anwendung: `timecalc.py` Rechenkern, `absences.py`, `corrections.py`, `attest.py`, `ad.py`, `sysconfig.py`, `routes/` |
| `app/templates/`, `app/static/` | Oberfläche |
| `alembic/` | Datenbank-Migrationen (laufen beim Start automatisch) |
| `deploy/` | Caddy, Datenbank-Initialisierung, Rechte des App-Kontos |
| `scripts/` | `backup.sh`, `restore.sh`, Demo-Daten |
| `tests/` | automatische Tests |
| `docs/` | Handbücher und Bildschirmfotos |

Ideen für später: Stempel-Terminal mit RFID, Monatsabschluss (Sperren abgeschlossener Monate), Zeiten pro Projekt, Löschfunktion für ausgeschiedene Mitarbeiter nach Fristablauf.
