# Betriebshandbuch (IT)

Alles, was auf dem Server passiert: Installation, Netzwerk, Active Directory, Mail, Backup, Wiederherstellung, Update und Notfälle. Was in der Oberfläche eingestellt wird, steht im [Handbuch für Administratoren](handbuch-admin.md).

## Inhalt

- [Überblick](#überblick)
- [Voraussetzungen](#voraussetzungen)
- [Installation](#installation)
- [Netzwerk, DNS und Zertifikate](#netzwerk-dns-und-zertifikate)
- [Active Directory](#active-directory)
- [E-Mail](#e-mail)
- [Backup](#backup)
- [Wiederherstellung](#wiederherstellung)
- [Update](#update)
- [Umzug auf einen neuen Server](#umzug-auf-einen-neuen-server)
- [Notfälle](#notfälle)
- [Befehle auf dem Server](#befehle-auf-dem-server)
- [Fehlerbehebung](#fehlerbehebung)
- [Sicherheit](#sicherheit)
- [Excel-Import – was genau passiert](#excel-import--was-genau-passiert)
- [Konfiguration in der .env](#konfiguration-in-der-env)

---

## Überblick

```
Browser (PC/Handy) ──HTTPS 443──▶ Caddy ──▶ Anwendung (Python) ──▶ PostgreSQL 16
                                                 │
                                                 ├──LDAPS 636──▶ Domain-Controller (optional)
                                                 └──SMTP 587───▶ Mailserver (optional)
```

Drei Docker-Container auf einem Linux-Server:

| Container | Aufgabe | von außen erreichbar |
|---|---|---|
| `caddy` | HTTPS, leitet Port 80 auf 443 um | ja, Port 80 und 443 |
| `app` | die Zeiterfassung | nein |
| `db` | Datenbank, in einem internen Netz ohne Zugang nach außen | nein |

Wichtige Dateien im Installationsordner (z. B. `/opt/zeiterfassung`):

| Datei / Ordner | Inhalt | Sichern? |
|---|---|---|
| `.env` | Datenbank-Passwörter, `ATTEST_KEY` (verschlüsselt Atteste und gespeicherte Passwörter wie das des Mailservers) | **ja, im Passwort-Tresor** |
| `backup.key` | Schlüssel der Backups | **ja, im Passwort-Tresor, getrennt von den Backups** |
| `backups/` | tägliche verschlüsselte Backups | auf NAS / zweiten Server kopieren |
| `caddy-root.crt` | Stammzertifikat für die Browser | kann jederzeit neu geholt werden |
| `certs/` | eigenes Serverzertifikat (optional) | ja, falls genutzt |

## Voraussetzungen

- Linux-Server, z. B. VM mit **Ubuntu 24.04 LTS**, 2 CPU, 4 GB RAM, 50 GB Platte. Für 10–200 Mitarbeiter reicht das.
- **Docker** mit Compose-Plugin: `curl -fsSL https://get.docker.com | sudo sh`
- Ein **DNS-Eintrag**, z. B. `zeit.firma.local` → IP des Servers.
- Festplatte verschlüsselt (LUKS oder BitLocker beim Hypervisor).
- Der Server ist nur aus dem Firmennetz bzw. VPN erreichbar, **nicht** aus dem Internet.

## Installation

```bash
sudo git clone <repo-url> /opt/zeiterfassung
cd /opt/zeiterfassung
sudo ./install.sh zeit.firma.local
```

`install.sh`
- erzeugt alle Passwörter und Schlüssel (`.env`, `backup.key`),
- baut und startet die drei Container (beim ersten Mal einige Minuten),
- richtet das tägliche Backup um 2:15 Uhr ein (`/etc/cron.d/zeiterfassung`),
- legt das Stammzertifikat für die Browser als `caddy-root.crt` ab,
- zeigt die Adresse und den **Einrichtungscode** an.

Danach:
1. `.env` und `backup.key` in den Passwort-Tresor kopieren.
2. `caddy-root.crt` per Gruppenrichtlinie verteilen (siehe nächster Abschnitt).
3. Im Browser `https://zeit.firma.local/einrichtung` öffnen, Einrichtungscode eingeben, ersten Administrator anlegen und YubiKey registrieren. Danach führt der **Einrichtungs-Assistent** durch den Rest ([Handbuch für Administratoren](handbuch-admin.md#1-einrichtungs-assistent)).

Der Einrichtungscode gilt 7 Tage und nur, solange es noch kein Konto gibt. Neuer Code: `docker compose exec app python -m app.cli setup-code`

`install.sh` darf jederzeit erneut laufen: Vorhandene Schlüssel bleiben unverändert. So funktionieren auch Updates (siehe unten).

<details><summary>Ohne install.sh (von Hand)</summary>

```bash
cp .env.example .env && chmod 600 .env
openssl rand -hex 32     # einmal für OWNER_DB_PASSWORD, einmal für APP_DB_PASSWORD
openssl rand -base64 32  # für ATTEST_KEY
nano .env                # SITE_HOST, beide Passwörter und ATTEST_KEY eintragen
openssl rand -hex 32 > backup.key && chmod 600 backup.key
docker compose up -d --build
docker compose exec app python -m app.cli setup-code
```
Backup per cron: `15 2 * * * cd /opt/zeiterfassung && ./scripts/backup.sh >> backups/backup.log 2>&1`
</details>

## Netzwerk, DNS und Zertifikate

| Richtung | Port | wofür |
|---|---|---|
| Clients → Server | TCP 443 (und 80, leitet um) | Browser |
| Server → Domain-Controller | TCP 636 (LDAPS) bzw. 389 (StartTLS) | AD-Import, Windows-Anmeldung |
| Server → Mailserver | TCP 587 (STARTTLS) bzw. 465 | Benachrichtigungen |

Immer über den **DNS-Namen** aufrufen, nicht über die IP: Der YubiKey ist an den Namen gebunden.

**HTTPS-Zertifikat**, zwei Möglichkeiten:

1. **Caddy-eigene Zertifizierungsstelle** (Standard): `caddy-root.crt` per Gruppenrichtlinie an alle PCs verteilen: Computerkonfiguration → Richtlinien → Windows-Einstellungen → Sicherheitseinstellungen → Richtlinien für öffentliche Schlüssel → **Vertrauenswürdige Stammzertifizierungsstellen**. Handys: Zertifikat per MDM verteilen oder einmal installieren.
2. **Zertifikat aus euren AD-Zertifikatsdiensten**: als `certs/cert.pem` (mit Zwischenzertifikat) und `certs/key.pem` ablegen und `install.sh` erneut ausführen. Dann ist auf Firmen-PCs nichts zu verteilen.

## Active Directory

Alles wird im Browser unter **Einstellungen** eingetragen; auf dem Server ist dafür nichts nötig. Das Programm **liest nur** und schreibt nie ins AD. **Ein Dienstkonto ist nicht nötig.**

| Feld | Beispiel | Hinweis |
|---|---|---|
| Domain-Controller | `dc01.firma.local` | Name, wie er im Zertifikat des DC steht |
| Port / Verschlüsselung | `636` / LDAPS | alternativ 389 mit StartTLS. **Unverschlüsseltes LDAP ist absichtlich nicht möglich.** |
| Domäne | `firma.local` | wird an den Windows-Benutzernamen angehängt |
| Suchbasis | leer | leer = aus der Domäne (`DC=firma,DC=local`) |
| AD-Gruppe | `Zeiterfassung` | Name oder DN. Mitglieder verschachtelter Gruppen werden mitgelesen. |

Danach „AD-Verbindung testen“. Hat der DC ein Zertifikat eurer eigenen Zertifizierungsstelle, unter *Zertifikat der Firma* deren Stammzertifikat hochladen.

### Diese Felder müssen im AD gefüllt sein

| AD-Feld (Attribut) | Anzeige in „AD-Benutzer und -Computer“ | wird zu | Pflicht |
|---|---|---|---|
| `sAMAccountName` | Benutzeranmeldename (Prä-Windows 2000) | Benutzername | ja |
| `userPrincipalName` | Benutzeranmeldename | Windows-Anmeldung | ja |
| `givenName` | Vorname | Vorname | ja |
| `sn` | Nachname | Nachname | ja |
| `mail` | E-Mail | E-Mail für Anträge | ja |
| `employeeID` (oder `employeeNumber`) | Attribut-Editor | Personalnummer | ja |
| `department` | Organisation → Abteilung | Abteilung (Team-Kalender) | empfohlen |
| `manager` | Organisation → Vorgesetzter | Genehmiger | empfohlen |

`employeeID` sieht man nur im Reiter **Attribut-Editor** (Ansicht → Erweiterte Features). Fehlt ein Pflichtfeld, zeigt die Import-Vorschau „fehlt: …“, und die Person wird nicht angelegt. Im AD deaktivierte Konten werden nicht angelegt.

### Einmaliger Import

Mitarbeiter → „Aus AD übernehmen“. Der Admin meldet sich mit **seinem eigenen** Windows-Konto an; das Passwort wird nur für diese Abfrage benutzt und nicht gespeichert. Die Daten werden **nur einmal** übernommen. Ein erneuter Import legt nur neue Personen an und überschreibt nie etwas.

### Anmeldung mit dem Windows-Passwort

Einstellungen → Anmeldung → „Windows-Passwort“. **Erst nach dem Import umstellen.**

| | Windows-Passwort (empfohlen) | eigenes Passwort |
|---|---|---|
| Passwörter für Mitarbeiter | eins weniger, keine Einmal-Passwörter | zweites Passwort |
| Austritt / Sperre im AD | kommt **sofort** nicht mehr rein | muss zusätzlich hier gesperrt werden |
| Passwortregeln | wie im AD | eigene Regeln (12 Zeichen, 3 Zeichenarten) |
| DC nicht erreichbar | Anmeldung nicht möglich (außer Notfall-Admin) | unabhängig |
| YubiKey | Pflicht | Pflicht |

Der Server prüft das Passwort mit einer verschlüsselten Anmeldung am DC und vergisst es sofort wieder. Angemeldet wird mit `m.muster`, `FIRMA\m.muster` oder `m.muster@firma.local`. Nach 5 Fehlversuchen sperrt die Zeiterfassung das Konto für 15 Minuten, also bevor die AD-Sperre greift.

Das gilt nur für Konten mit **AD-Anmeldename** (beim Import gesetzt). **Mindestens ein Administrator ohne AD-Anmeldename** bleibt als Notfallzugang, falls der DC ausfällt.

> Getestet wurde gegen einen LDAP-Server mit LDAPS und StartTLS. Die AD-Besonderheiten (Anmeldung als `benutzer@domäne`, verschachtelte Gruppen) bitte beim ersten Einrichten mit dem Verbindungstest und der Import-Vorschau prüfen.

## E-Mail

Einstellungen → **Mailserver**: Server, Port, Benutzer, Passwort, Absender eintragen, speichern, „Testmail senden“. Empfohlen ist ein eigenes Funktionspostfach, z. B. `zeiterfassung@firma.de`.

- Port 587 = STARTTLS, 465 = direkte TLS-Verbindung. Das Zertifikat des Mailservers wird **immer** geprüft. Stammt es von eurer eigenen Zertifizierungsstelle, reicht das unter *Zertifikat der Firma* hochgeladene Stammzertifikat.
- „StartTLS verwenden“ nur bei einem internen Relay ohne Anmeldung abschalten, sonst gehen Passwörter unverschlüsselt durchs Netz.
- Mails gehen im Hintergrund raus. Fällt der Mailserver aus, geht in der Zeiterfassung nichts verloren; der Fehler steht im Log (`docker compose logs app`).
- Ohne Mailserver läuft alles, nur ohne Benachrichtigungen.

**Welche Mails es gibt:** Antrag (an die Vorgesetzten, ohne Vorgesetzte an Personal) · Entscheidung (an den Mitarbeiter) · Korrekturantrag und Entscheidung · Krankmeldung (an Vorgesetzte und Personal, nur Zeitraum, nie das Attest) · Stornierung · Testmail.

## Backup

`install.sh` richtet ein tägliches Backup um 2:15 Uhr ein. `scripts/backup.sh`
1. sichert die Datenbank mit `pg_dump`,
2. verschlüsselt sie mit `backup.key` (AES-256),
3. prüft, ob sich die Datei wieder entschlüsseln und lesen lässt,
4. löscht Backups, die älter als 30 Tage sind,
5. vermerkt den Zeitpunkt in der Zeiterfassung (der Assistent warnt, wenn das letzte Backup älter als 2 Tage ist).

Von Hand: `sudo ./scripts/backup.sh`. Protokoll: `backups/backup.log`.

**Wichtig:**
- Den Ordner `backups/` zusätzlich auf ein NAS oder einen zweiten Server kopieren (z. B. per Veeam, rsync oder Hyper-V-/VMware-Backup der VM).
- `backup.key` **und** `.env` getrennt davon im Passwort-Tresor. Ohne `backup.key` lässt sich kein Backup öffnen, ohne `ATTEST_KEY` aus der `.env` kein Attest und kein gespeichertes Mailserver-Passwort.
- Einmal im Jahr eine Wiederherstellung auf einer Test-VM üben.

## Wiederherstellung

```bash
cd /opt/zeiterfassung
sudo ./scripts/restore.sh backups/zeit_2026-12-01_0215.dump.enc
```

Das Skript fragt nach („ja“ eintippen), hält die Anwendung an, spielt das Backup ein, setzt die Rechte des eingeschränkten Datenbankkontos wieder und startet die Anwendung. Danach:

```bash
docker compose exec app python -m app.cli check-audit
```

muss „OK: … Einträge geprüft“ melden.

> Getestet: Datenbank komplett gelöscht → Wiederherstellung → alle Daten, Protokoll-Kette, Schutz-Trigger und Rechte wieder da, Atteste lesbar.

## Update

```bash
cd /opt/zeiterfassung
sudo ./scripts/backup.sh
sudo git pull
sudo ./install.sh
```

`install.sh` baut die neue Version, behält alle Schlüssel und Daten, und Datenbank-Änderungen laufen beim Start automatisch. Sicherheitsupdates: Betriebssystem mit `sudo apt update && sudo apt upgrade`. Die Basis-Images (Postgres, Caddy, Python) einmal im Monat auffrischen:

```bash
sudo docker compose pull db caddy
sudo docker compose build --pull app
sudo docker compose up -d
```

## Umzug auf einen neuen Server

1. Auf dem neuen Server Docker installieren und das Repository nach `/opt/zeiterfassung` holen.
2. `.env` und `backup.key` aus dem Tresor dorthin kopieren (`chmod 600`).
3. `sudo ./install.sh` (erkennt die vorhandene `.env` und erzeugt keine neuen Schlüssel).
4. Letztes Backup nach `backups/` kopieren und `sudo ./scripts/restore.sh backups/<datei>` ausführen.
5. DNS-Eintrag auf den neuen Server umstellen. Bei Caddy-eigenem Zertifikat das neue `caddy-root.crt` verteilen (oder vorher `certs/` mitnehmen).

Die YubiKeys funktionieren weiter, solange der DNS-Name gleich bleibt.

## Notfälle

| Notfall | Lösung |
|---|---|
| Einziger Admin hat seinen YubiKey verloren | `docker compose exec app python -m app.cli reset-2fa --username <name>` – danach meldet er sich mit Passwort an und registriert einen neuen Schlüssel. |
| Kein Admin kann sich mehr anmelden (Passwort vergessen) | `docker compose exec app python -m app.cli create-admin --username notfall --email it@firma.de --first-name Notfall --last-name Admin --personnel-no 0` zeigt ein Einmal-Passwort. Danach in der Oberfläche das alte Konto reparieren und das Notfallkonto deaktivieren. |
| Domain-Controller ausgefallen (Windows-Anmeldung) | Der Admin ohne AD-Anmeldename kommt weiter rein. Für einen längeren Ausfall: Einstellungen → Anmeldung → „Eigenes Passwort“ und den Mitarbeitern per „Passwort zurücksetzen“ Einmal-Passwörter geben. |
| Einrichtungscode abgelaufen | `docker compose exec app python -m app.cli setup-code` |
| Verdacht auf Manipulation | `docker compose exec app python -m app.cli check-audit` bzw. Admin → Protokoll. Meldet die Prüfung einen Bruch, Backup sichern und den Fall untersuchen. |
| `.env` verloren | Aus dem Tresor zurückholen. Ohne `ATTEST_KEY` sind Atteste und gespeicherte Passwörter nicht mehr lesbar; Datenbank-Passwörter lassen sich neu setzen. |
| `backup.key` verloren | Neuen Schlüssel erzeugen (`openssl rand -hex 32 > backup.key`), alte Backups sind dann nicht mehr lesbar. Sofort ein neues Backup machen. |

Alle Befehle im Installationsordner ausführen, mit `sudo` falls nötig. Jede dieser Aktionen steht im Protokoll.

## Befehle auf dem Server

| Befehl | Zweck |
|---|---|
| `docker compose ps` | Laufen alle drei Container? |
| `docker compose logs app --since 1h` | Log der Anwendung |
| `docker compose restart app` | Anwendung neu starten |
| `docker compose exec app python -m app.cli check-audit` | Protokoll-Kette prüfen |
| `docker compose exec app python -m app.cli purge-attests` | Abgelaufene Atteste sofort löschen (läuft sonst automatisch alle 6 Stunden) |
| `docker compose exec app python -m app.cli reset-2fa --username <name>` | Sicherheitsschlüssel eines Kontos entfernen |
| `docker compose exec app python -m app.cli create-admin …` | Notfall-Administrator anlegen |
| `docker compose exec app python -m app.cli setup-code` | Einrichtungscode (nur solange es kein Konto gibt) |
| `./scripts/backup.sh` / `./scripts/restore.sh <datei>` | Backup / Wiederherstellung |

## Fehlerbehebung

| Problem | Ursache / Lösung |
|---|---|
| Browser: „Verbindung nicht sicher“ | `caddy-root.crt` ist auf dem PC nicht verteilt, oder die Seite wurde über die IP statt den DNS-Namen aufgerufen. |
| YubiKey wird nicht angenommen | Seite über den DNS-Namen aufrufen (`SITE_HOST` in der `.env`). Bei einer Namensänderung müssen alle Schlüssel neu registriert werden. |
| Keine Mails | Einstellungen → „Testmail senden“, Meldung lesen; `docker compose logs app \| grep -i mail`. |
| AD-Test schlägt fehl | Die Meldung nennt die Ursache (Zertifikat, Firewall, DNS, Port), siehe [Admin-Handbuch](handbuch-admin.md#2-einstellungen). |
| Assistent warnt „Backup älter als 2 Tage“ | `backups/backup.log` ansehen, `sudo ./scripts/backup.sh` von Hand starten. Läuft cron? (`ls /etc/cron.d/zeiterfassung`) |
| Anwendung startet nicht | `docker compose logs app`. Häufig: Platte voll (`df -h`) oder `.env` beschädigt. |
| `install.sh`: „dependency db failed to start“ | `docker compose logs db`. Platte voll oder Datenbankordner beschädigt; im Zweifel neu installieren und Backup einspielen. |

## Sicherheit

**Anmeldung**
- Passwörter mit Argon2id; mindestens 12 Zeichen und 3 Zeichenarten, kein Name; Wechsel beim ersten Login erzwungen.
- **YubiKey (FIDO2) für alle Pflicht**, genau einer pro Person, phishing-sicher (antwortet nur der echten Adresse), Erkennung geklonter Schlüssel.
- Kontosperre nach 5 Fehlversuchen (15 Min) und Drosselung je IP; immer dieselbe Fehlermeldung.
- Sitzungen serverseitig, Cookie nur mit Zufallstoken (`__Host-`, `Secure`, `HttpOnly`, `SameSite`), Abmeldung nach 60 Min Inaktivität bzw. 12 h.

**Browser**
- CSRF-Token in jedem Formular plus Herkunftsprüfung bei jeder schreibenden Anfrage.
- Strenge Content-Security-Policy (kein Inline-JavaScript, keine fremden Quellen), HSTS, `X-Frame-Options: DENY` u. a.

**Daten**
- Stempel und Abwesenheiten können nicht gelöscht, nur storniert werden. Datenbank-Trigger verhindern Änderungen auch am Programm vorbei.
- Protokoll hash-verkettet, nachträgliche Änderungen fallen auf.
- Die Anwendung nutzt ein eingeschränktes Datenbankkonto ohne Recht, Protokoll oder Stempel zu löschen; Migrationen laufen mit einem getrennten Besitzer-Konto.
- Atteste mit AES-256-GCM verschlüsselt; der Schlüssel liegt nur in der `.env`, nicht in der Datenbank.
- Excel/CSV-Exporte gegen Formel-Injection geschützt.

**Betrieb**
- Container ohne Root, mit schreibgeschütztem Dateisystem und ohne Linux-Capabilities.
- Datenbank und Anwendung nicht von außen erreichbar, nur Caddy (443).
- Unverschlüsseltes LDAP ist nicht möglich, Zertifikate von DC und Mailserver werden immer geprüft.

**Geprüft vor der Übergabe** (Dezember 2026): 123 automatische Tests, Installation mit `install.sh` auf frischem System, Browsertest aller Rollen mit Sicherheitsschlüssel (57 Prüfungen), Backup und Wiederherstellung, Mailversand mit STARTTLS und eigener Zertifizierungsstelle, Prüfung der Bibliotheken auf bekannte Sicherheitslücken (keine).

**Empfehlung:** Vor dem Produktivstart eine externe Sicherheitsprüfung (Pentest) durchführen lassen.

## Excel-Import – was genau passiert

- Gelesen wird die bisherige Vorlage „Zeitsaldo“: ein Blatt je Monat (auch ausgeblendete) und das Blatt „Urlaub JJJJ“. Die Datei wird nur im Arbeitsspeicher gelesen, nicht gespeichert (max. 3 MB, Schutz gegen manipulierte Dateien).
- Der Saldo wird **wie in der Excel** nachgerechnet: Ein Tag zählt erst mit eingetragener Pause, „g“ zählt 0 Stunden gegen das Soll, u/k/f/e/s zählen weder Ist noch Soll, ein von Hand überschriebener „Übertrag Vormonat“ wird berücksichtigt. Die Vorschau zeigt je Monat den nachgerechneten Saldo und den Wert, den Excel zuletzt angezeigt hat; Abweichungen sind rot markiert.
- Übernommen werden: „Zeiterfassung zählt ab“ (Tag nach dem Stichtag), Start-Saldo, Resturlaub (Anspruch + Übertrag laut Urlaubsblatt minus „u“-Tage bis zum Stichtag), Urlaubstage pro Jahr, Arbeitszeitmodell (Mo–Fr) und die Abwesenheiten als genehmigte Einträge. Alle Werte lassen sich in der Vorschau ändern.
- **Nicht** übernommen werden die einzelnen Kommen/Gehen-Zeiten der Vergangenheit. Die Excel-Dateien deshalb als Nachweis aufbewahren.
- „f“ an Tagen, die kein gesetzlicher Feiertag sind (z. B. 24.12./31.12.), wird als Hinweis angezeigt. Diese Tage unter Auswertung → Freie Tage eintragen.

**Resturlaub zum Start** = alle Urlaubstage, die im Startjahr ab dem Stichtag noch zur Verfügung stehen (Rest aus dem Vorjahr plus Rest aus dem laufenden Jahr). Ab dem Folgejahr rechnet das System selbst.

## Konfiguration in der .env

Normalerweise ist hier nichts von Hand nötig. `install.sh` legt die Datei an; Firmenname, Regeln, Mailserver und AD kommen aus der Oberfläche (Werte dort haben Vorrang). Nach einer Änderung: `sudo ./install.sh` oder `docker compose up -d`.

| Variable | Standard | Bedeutung |
|---|---|---|
| `SITE_HOST` | – | DNS-Name des Servers. **Nach dem Start nicht mehr ändern**, sonst müssen alle YubiKeys neu registriert werden. |
| `TLS_MODE` | `internal` | `internal` = Caddy-eigene CA, `files` = Zertifikat in `certs/` (setzt `install.sh` selbst) |
| `OWNER_DB_PASSWORD`, `APP_DB_PASSWORD` | zufällig | Datenbank-Passwörter |
| `ATTEST_KEY` | zufällig | Schlüssel für Atteste und gespeicherte Passwörter. **Nie ändern oder verlieren.** |
| `REQUIRE_2FA_ROLES` | `admin,manager,hr,employee` | Rollen mit YubiKey-Pflicht |
| `SESSION_IDLE_MINUTES` | `60` | Abmeldung nach Inaktivität |
| `ATTEST_MAX_MB` | `5` | Maximale Dateigröße eines Attests |

Die übrigen Variablen in `.env.example` (Regeln, SMTP) gelten nur, solange in der Oberfläche nichts eingetragen ist.
