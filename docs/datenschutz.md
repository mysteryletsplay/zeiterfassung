# Datenschutz-Übersicht

Grundlage für das Verzeichnis der Verarbeitungstätigkeiten (Art. 30 DSGVO), die Information der Mitarbeiter (Art. 13 DSGVO) und das Gespräch mit dem Betriebsrat bzw. dem Datenschutzbeauftragten. **Keine Rechtsberatung.** Fristen und Rechtsgrundlagen bitte vom Datenschutzbeauftragten bzw. der Steuer- oder Rechtsberatung bestätigen lassen.

## Inhalt

- [Zweck und Rechtsgrundlage](#zweck-und-rechtsgrundlage)
- [Welche Daten gespeichert werden](#welche-daten-gespeichert-werden)
- [Wer was sieht](#wer-was-sieht)
- [Atteste (Gesundheitsdaten)](#atteste-gesundheitsdaten)
- [Aufbewahrungsfristen](#aufbewahrungsfristen)
- [Protokoll](#protokoll)
- [Technische und organisatorische Maßnahmen](#technische-und-organisatorische-maßnahmen)
- [Betriebsrat](#betriebsrat)
- [Offene Punkte vor dem Start](#offene-punkte-vor-dem-start)

---

## Zweck und Rechtsgrundlage

| Zweck | Rechtsgrundlage (Vorschlag) |
|---|---|
| Arbeitszeit erfassen, Überstunden und Gleitzeit abrechnen | Art. 6 Abs. 1 lit. b und c DSGVO; Pflicht zur Zeiterfassung (BAG, Beschluss vom 13.09.2022 – 1 ABR 22/21), § 16 Abs. 2 ArbZG |
| Urlaub, Gleitzeittage, Schule, Elternzeit verwalten | Art. 6 Abs. 1 lit. b und c DSGVO; BUrlG, BEEG |
| Krankmeldungen und Atteste | Art. 9 Abs. 2 lit. b DSGVO; EFZG, AAG |
| Sicherheit des Systems (Anmeldung, Protokoll) | Art. 6 Abs. 1 lit. c und f DSGVO; Art. 32 DSGVO |

Es gibt **keine** Ortung, keine Bildschirm- oder Leistungsüberwachung und keine Weitergabe an Dritte. Alle Daten liegen auf dem eigenen Server im Firmennetz; es gibt keine Verbindung zu einem Hersteller oder einer Cloud.

## Welche Daten gespeichert werden

| Daten | Herkunft |
|---|---|
| Name, Benutzername, Personalnummer, E-Mail, Abteilung, Vorgesetzte, Rolle | Verwaltung oder einmaliger Import aus dem Active Directory |
| Eintritt, Austritt, Urlaubsanspruch, Arbeitszeitmodell, Start-Saldo, Resturlaub | Verwaltung oder Import aus der bisherigen Excel |
| Stempel (Kommen, Gehen, Pausen) mit Uhrzeit | Mitarbeiter |
| Korrekturen und Korrekturanträge mit Grund | Mitarbeiter, Vorgesetzte |
| Abwesenheiten (Art, Zeitraum, Bemerkung, Entscheidung) | Mitarbeiter, Vorgesetzte, Personal |
| Atteste / AU-Bescheinigungen (verschlüsselt) | Mitarbeiter, Personal |
| Passwort (nur als Argon2-Hash), öffentlicher Schlüssel des YubiKeys | Mitarbeiter |
| Sitzungen mit IP-Adresse und Browser | automatisch, gelöscht nach Ablauf (max. 12 h) |
| Protokoll: wer wann was getan hat, mit IP-Adresse | automatisch |

Diagnosen werden **nicht** erfasst. Bei Windows-Anmeldung wird das Windows-Passwort nicht gespeichert, nur einmal beim DC geprüft.

## Wer was sieht

| | Mitarbeiter | Vorgesetzter | Personal | Administrator |
|---|---|---|---|---|
| Eigene Zeiten, Abwesenheiten, Urlaubskonto | ✔ | ✔ | ✔ | ✔ |
| Zeiten und Abwesenheiten anderer | – | nur eigenes Team | alle | alle |
| Art der Abwesenheit anderer (Urlaub, Krank …) | nein, nur „abwesend“ in der eigenen Abteilung | eigenes Team | alle | alle |
| Krankheitstage in der Auswertung | – | – | ✔ | ✔ |
| **Attest öffnen** | – (auch das eigene nicht mehr) | – | **✔** | – |
| Protokoll | – | – | – | ✔ |

Die IT kommt auf dem Server an die Datenbank, sieht Atteste dort aber nur verschlüsselt. Der Schlüssel liegt in der `.env` außerhalb der Datenbank. Wer `.env` und Datenbank zugleich hat, könnte entschlüsseln; deshalb den Zugang zum Server auf wenige Personen beschränken und die `.env` nur im Passwort-Tresor aufbewahren.

## Atteste (Gesundheitsdaten)

Atteste sind besondere Kategorien personenbezogener Daten (Art. 9 DSGVO). Deshalb:

- Verschlüsselt gespeichert (AES-256-GCM, Schlüssel nur in der `.env`), jedes Dokument fest an seinen Datensatz gebunden (kann nicht unbemerkt vertauscht werden).
- Öffnen kann **nur die Rolle Personal**. Jeder Abruf steht im Protokoll.
- Benachrichtigungs-Mails enthalten nur den Zeitraum, nie das Dokument.
- **Automatische Löschung** nach der eingestellten Frist (Einstellungen → Regeln → „Atteste löschen nach … Monaten“, Voreinstellung 12) ab Ende der Krankheit. Der Krankheitszeitraum bleibt als Teil der Zeiterfassung erhalten, ebenso der Vermerk, dass es ein Attest gab. Die Löschung läuft alle 6 Stunden und steht im Protokoll.
- Bei gesetzlich Versicherten wird die AU in der Regel elektronisch abgerufen (eAU); ein Upload ist dann oft gar nicht nötig.

Beachten: In Backups sind gelöschte Atteste noch bis zu 30 Tage enthalten (verschlüsselt), bis das Backup selbst gelöscht wird.

## Aufbewahrungsfristen

| Daten | Übliche Frist | Grundlage | im Programm |
|---|---|---|---|
| Aufzeichnungen über Arbeitszeit, die über 8 h/Tag hinausgeht | mind. 2 Jahre | § 16 Abs. 2 ArbZG | Zeiten werden nicht automatisch gelöscht |
| Arbeitszeitnachweise bei Minijob / Branchen nach § 2a SchwarzArbG | mind. 2 Jahre | § 17 MiLoG | wie oben |
| Lohnrelevante Unterlagen (Überstunden, Urlaub, Krankheitstage als Grundlage der Lohnabrechnung) | 6 Jahre (Lohnkonto) bzw. 10 Jahre (Buchungsbelege) | § 41 EStG, § 147 AO | Monatsnachweise als Excel exportieren und mit der Lohnabrechnung ablegen |
| Atteste / AU-Bescheinigungen | 12 Monate nach Ende der Krankheit (Voreinstellung) | Zweck: Prüfung der Entgeltfortzahlung (EFZG); Fortsetzungserkrankungen innerhalb von 12 Monaten (§ 3 Abs. 1 EFZG) | einstellbar, automatische Löschung |
| … falls die Firma Erstattungen der Krankenkasse (U1) beantragt | bis 4 Jahre | Verjährung der Erstattung, § 6 AAG | Frist entsprechend verlängern |
| Ansprüche aus dem Arbeitsverhältnis allgemein | 3 Jahre ab Jahresende | § 195 BGB | – |
| Sitzungen (IP, Browser) | max. 12 Stunden | – | automatisch gelöscht |
| Protokoll | solange die Zeiterfassung genutzt wird | Nachweis der Unveränderbarkeit | wird nicht gelöscht |

**Ausgeschiedene Mitarbeiter** werden im Programm nicht gelöscht, nur deaktiviert (die Zeiten müssen aufbewahrt werden). Nach Ablauf aller Fristen müssen ihre Daten gelöscht werden; dafür gibt es noch **keine Funktion im Programm**. Bis dahin: Personal führt eine Liste der Austritte mit Löschdatum. Für die Löschung bitte rechtzeitig eine Funktion nachrüsten lassen (Nachname und E-Mail werden dann anonymisiert, die Zahlen bleiben für die Statistik).

## Protokoll

Jede Anmeldung (auch fehlgeschlagene), jeder Stempel, jede Korrektur, jeder Antrag und jede Entscheidung, jeder Export, jeder Attest-Abruf und jede Änderung an Konten oder Einstellungen wird protokolliert: Zeitpunkt, wer, was, betroffener Datensatz, IP-Adresse. Die Einträge sind hash-verkettet und durch Datenbank-Trigger gegen Änderung geschützt; nachträgliche Manipulation fällt bei der Prüfung auf.

Das Protokoll dient der Sicherheit und dem Nachweis, **nicht der Leistungs- oder Verhaltenskontrolle**. Das sollte so auch in der Betriebsvereinbarung stehen. Nur Administratoren sehen es.

## Technische und organisatorische Maßnahmen

**Technisch (im Programm, siehe [Betriebshandbuch → Sicherheit](betrieb.md#sicherheit)):**

| Schutzziel | Maßnahme |
|---|---|
| Zugangskontrolle | Passwort plus YubiKey (FIDO2) für alle; Kontosperre nach 5 Fehlversuchen; automatische Abmeldung nach 60 Min |
| Zugriffskontrolle | Rollen (Mitarbeiter, Vorgesetzter, Personal, Administrator), Vorgesetzte nur für ihr Team, Atteste nur Personal |
| Weitergabekontrolle | nur HTTPS (TLS), LDAPS bzw. StartTLS zum DC, STARTTLS zum Mailserver; Backups verschlüsselt |
| Eingabekontrolle | hash-verkettetes Protokoll; Stempel nicht lösch- oder änderbar, nur mit Grund stornierbar |
| Verfügbarkeit | tägliches, geprüftes Backup; Wiederherstellung getestet |
| Trennung | eigene Datenbank, eingeschränktes Datenbankkonto der Anwendung |
| Verschlüsselung | Atteste AES-256-GCM; Backups AES-256; gespeicherte Passwörter (Mailserver) verschlüsselt |

**Organisatorisch (von der Firma festzulegen):**

- Wer Administrator ist und wer die Rolle Personal hat, schriftlich festlegen. Administratoren sollten nicht zugleich Personal sein.
- Server-Zugang (SSH, Hypervisor) nur für die IT, mit Protokoll.
- `.env` und `backup.key` im Passwort-Tresor, Backups an einem zweiten Ort.
- Mitarbeiter informieren (Art. 13 DSGVO), z. B. mit dieser Übersicht.
- Diese Verarbeitung ins Verzeichnis der Verarbeitungstätigkeiten aufnehmen.
- Bei einem Verdacht auf Datenpanne: Datenschutzbeauftragten sofort informieren (Meldung an die Aufsichtsbehörde binnen 72 Stunden, Art. 33 DSGVO).

## Betriebsrat

Gibt es einen Betriebsrat, hat er bei der Einführung **mitzubestimmen** (§ 87 Abs. 1 Nr. 6 BetrVG, technische Einrichtung zur Überwachung von Verhalten oder Leistung; § 87 Abs. 1 Nr. 2 und 3 für Beginn, Ende, Pausen und Überstunden). Die Pflicht zur Zeiterfassung selbst steht nicht zur Disposition, wohl aber das **Wie**. In einer Betriebsvereinbarung regeln:

- Zweck: Zeiterfassung und Abwesenheitsverwaltung, keine Leistungskontrolle
- Wer was sieht (Tabelle oben)
- Auswertung nur für die Abrechnung und den Arbeitsschutz (ArbZG-Hinweise)
- Umgang mit Attesten, Löschfristen
- Regeln zu Überstunden, Gleitzeit, Verfall von Resturlaub und Plusstunden

## Offene Punkte vor dem Start

- [ ] Löschfrist für Atteste festlegen (12 Monate oder 4 Jahre, wenn U1-Erstattungen beantragt werden).
- [ ] Verfall von Resturlaub (Voreinstellung 31.03.) und Plusstunden (Voreinstellung: kein Verfall) mit Arbeitsverträgen bzw. Betriebsvereinbarung abgleichen.
- [ ] Mitarbeiter informieren (Art. 13 DSGVO).
- [ ] Betriebsrat beteiligen (falls vorhanden).
- [ ] Verzeichnis der Verarbeitungstätigkeiten ergänzen.
- [ ] Vorgehen für die Löschung ausgeschiedener Mitarbeiter festlegen.
