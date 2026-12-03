# Handbuch für Administratoren

Administratoren verwalten Konten und Einstellungen. Alles hier geht im Browser. Was auf dem Server passiert (Installation, Backup, Update, Notfälle), steht im [Betriebshandbuch](betrieb.md).

Administratoren sehen alle Zeiten und Abwesenheiten, aber **keine Atteste**. Die öffnet nur die Rolle Personal.

## Inhalt

1. [Einrichtungs-Assistent](#1-einrichtungs-assistent)
2. [Einstellungen](#2-einstellungen)
3. [Mitarbeiter anlegen](#3-mitarbeiter-anlegen)
4. [Rollen und Vorgesetzte](#4-rollen-und-vorgesetzte)
5. [Arbeitszeit ändern (z. B. Teilzeit)](#5-arbeitszeit-ändern-z-b-teilzeit)
6. [Austritt](#6-austritt)
7. [Passwort vergessen, Schlüssel verloren, Konto gesperrt](#7-passwort-vergessen-schlüssel-verloren-konto-gesperrt)
8. [Protokoll](#8-protokoll)
9. [Checkliste für den Jahreswechsel](#9-checkliste-für-den-jahreswechsel)

---

## 1. Einrichtungs-Assistent

Einstellungen → **Einrichtung**. Bis alle Pflichtschritte erledigt sind, zeigt deine Startseite „Einrichtung noch nicht abgeschlossen“. Jeder Schritt hat einen Knopf, der direkt an die richtige Stelle führt, und einen Haken, sobald er erledigt ist.

![Einrichtungs-Assistent](screenshots/17-einrichtung.png)

| Schritt | Erledigt, wenn … |
|---|---|
| Administrator mit Sicherheitsschlüssel | dein YubiKey registriert ist |
| Firmenname und Regeln | ein Firmenname eingetragen ist |
| Mailserver | eine Testmail erfolgreich war |
| Active Directory (optional) | der Verbindungstest erfolgreich war |
| Mitarbeiter anlegen | es außer dir weitere Konten gibt |
| Personalabteilung und Vorgesetzte | es jemanden mit Rolle „Personal“ und Mitarbeiter mit Vorgesetzten gibt |
| Startwerte aus Excel (optional) | ein Excel-Import gelaufen ist |
| Freie Tage (optional) | für das laufende Jahr freie Tage eingetragen sind |
| Anmeldung mit Windows-Passwort (optional) | die Anmeldung umgestellt ist |
| Tägliches Backup | das letzte Backup jünger als 2 Tage ist |

„Einrichtung abschließen“ blendet den Hinweis auf der Startseite aus. Der Assistent bleibt unter Einstellungen erreichbar, und das Backup-Datum kannst du dort jederzeit nachsehen.

## 2. Einstellungen

![Einstellungen](screenshots/16-einstellungen.png)

| Abschnitt | Inhalt |
|---|---|
| **Allgemein** | Firmenname (oben links, in Mails, beim Sicherheitsschlüssel) |
| **Regeln** | Gesetzliche Pause automatisch abziehen · halbe Urlaubs-/Gleitzeittage erlauben · Resturlaub verfällt nach (TT.MM., leer = nie) · Plusstunden verfallen zum Jahreswechsel · Atteste löschen nach (Monaten) |
| **Mailserver (SMTP)** | Server, Port (587 = STARTTLS, 465 = SSL/TLS), Benutzer, Passwort, Absender. Danach unten „Testmail senden“. Leerer Server = keine Mails. |
| **Active Directory** | Domain-Controller, Port, Verschlüsselung (LDAPS oder StartTLS), Domäne, Suchbasis, AD-Gruppe. Danach „AD-Verbindung testen“. |
| **Anmeldung** | Eigenes Passwort der Zeiterfassung oder Windows-Passwort. Der YubiKey ist in beiden Fällen Pflicht. |
| **Zertifikat der Firma** | Stammzertifikat eurer eigenen Zertifizierungsstelle hochladen (`.cer` aus Windows, `.crt` oder `.pem`), wenn DC oder Mailserver ein Zertifikat von ihr haben. |

- Passwörter (z. B. des Mailservers) werden verschlüsselt gespeichert und nie wieder angezeigt. Leer lassen = unverändert.
- Ändert man Mailserver- oder AD-Einstellungen, muss der jeweilige Test neu laufen; der Status oben rechts zeigt „noch nicht getestet“.
- Jede Änderung steht im Protokoll.

**Was der AD-Verbindungstest meldet:**

| Meldung | Lösung |
|---|---|
| Zertifikat wird nicht vertraut | Unter *Zertifikat der Firma* das Stammzertifikat hochladen. Servername genau so eintragen, wie er im Zertifikat des DC steht. |
| Keine Antwort … Firewall | Vom Server zum DC TCP 636 (bzw. 389 bei StartTLS) freigeben lassen. |
| Servername ist unbekannt (DNS) | Schreibweise prüfen oder IP-Adresse eintragen. |
| lehnt die Verbindung ab | Port bzw. Verschlüsselung prüfen. |

Mehr zu AD und Mail im [Betriebshandbuch](betrieb.md#active-directory).

## 3. Mitarbeiter anlegen

![Mitarbeiterliste](screenshots/12-mitarbeiter.png)

**Aus dem AD übernehmen** (empfohlen, wenn das AD verbunden ist): Mitarbeiter → „Aus AD übernehmen“. Du meldest dich mit deinem eigenen Windows-Konto an, siehst eine Vorschau aller Mitglieder der AD-Gruppe mit Status (neu, schon vorhanden, im AD deaktiviert, fehlt: …) und wählst aus, wen du anlegst, mit Eintrittsdatum und Rolle. Die Daten werden **nur einmal** übernommen und danach nur hier gepflegt. Welche AD-Felder gefüllt sein müssen, steht im [Betriebshandbuch](betrieb.md#diese-felder-müssen-im-ad-gefüllt-sein).

**Von Hand:** Mitarbeiter → „Neuer Mitarbeiter“.

![Mitarbeiter bearbeiten](screenshots/13-mitarbeiter-bearbeiten.png)

| Feld | Hinweis |
|---|---|
| Benutzername | wie im AD, z. B. `j.weber` |
| AD-Anmeldename (UPN) | nur bei Windows-Anmeldung, z. B. `j.weber@firma.local`. Leer = eigenes Passwort (z. B. für den Notfall-Admin). |
| Rolle, Vorgesetzte | siehe nächster Abschnitt |
| Eintrittsdatum | für den anteiligen Urlaub im ersten Jahr |
| Urlaubstage pro Jahr | voller Jahresanspruch |
| Saldo zählt ab | ab diesem Tag rechnet das Zeitkonto |
| Start-Saldo, Resturlaub zum Start | Werte zum Stichtag, z. B. aus der Excel (oder per Excel-Import) |
| Arbeitszeit Mo–So | Sollstunden je Wochentag, z. B. `8:00` |

Nach „Anlegen“ zeigt das Programm ein **Einmal-Passwort**. Gib es persönlich weiter, nicht per E-Mail. Beim ersten Login setzt der Mitarbeiter ein eigenes Passwort und registriert seinen YubiKey. In der Mitarbeiterliste siehst du, wer noch „kein Schlüssel“ hat.

## 4. Rollen und Vorgesetzte

| Rolle | Darf |
|---|---|
| Mitarbeiter | stempeln, eigene Zeiten sehen, Urlaub beantragen, krank melden, Korrekturen beantragen |
| Vorgesetzter | dazu: Anträge seines Teams entscheiden, Zeiten seines Teams korrigieren, Team-Kalender mit Art |
| Personal | dazu für alle Mitarbeiter: Abwesenheiten eintragen, Auswertung mit Krankheitstagen, freie Tage, Excel-Import, **Atteste öffnen** |
| Administrator | alles außer Atteste öffnen: Konten, Einstellungen, Protokoll |

**Vorgesetzte (Genehmiger)** trägst du beim Mitarbeiter ein, mehrere sind möglich (Strg + Klick). Jeder davon darf genehmigen. Wer als Vorgesetzter eingetragen ist, sollte auch die Rolle „Vorgesetzter“ haben. Sonst fehlen ihm in der Navigation „Anträge“ und „Auswertung“. Hat ein Mitarbeiter keinen Vorgesetzten, gehen seine Anträge an die Personalabteilung.

Ein Administrator könnte sich selbst die Rolle Personal geben und dann Atteste öffnen. Das steht im Protokoll. Legt deshalb am besten fest, wer welche Rolle hat.

## 5. Arbeitszeit ändern (z. B. Teilzeit)

Mitarbeiter → Person → **Arbeitszeitmodelle** → „Gültig ab“ und neue Stunden je Wochentag → „Modell hinzufügen“. Frühere Zeiträume bleiben unverändert, das Saldo rechnet bis zum Stichtag mit dem alten Modell.

## 6. Austritt

Mitarbeiter → Person → **Austrittsdatum** eintragen. Der Urlaubsanspruch im Austrittsjahr wird anteilig gerechnet. Ab dem Austritt „Konto aktiv“ abwählen; das Konto kann sich dann nicht mehr anmelden, alle Daten bleiben erhalten. Bei Windows-Anmeldung reicht es auch, das Konto im AD zu deaktivieren: Die Person kommt sofort nicht mehr rein.

Gelöscht werden Mitarbeiter nicht, weil die Zeiten aufbewahrt werden müssen (siehe [Datenschutz](datenschutz.md)).

## 7. Passwort vergessen, Schlüssel verloren, Konto gesperrt

Alles unter Mitarbeiter → Person → **Zugang**:

| Problem | Knopf | Was passiert |
|---|---|---|
| Passwort vergessen | Passwort zurücksetzen | Neues Einmal-Passwort, alle Sitzungen enden |
| YubiKey verloren/defekt | Sicherheitsschlüssel zurücksetzen | Alter Schlüssel gesperrt, alle Sitzungen enden, neues Einmal-Passwort. Damit richtet die Person den neuen Schlüssel ein. |
| Konto gesperrt (5 Fehlversuche) | Sperre aufheben | sofort wieder anmelden (sonst automatisch nach 15 Min) |

Warum beim Schlüssel auch ein neues Passwort? Sonst könnte jemand, der das alte Passwort kennt, in der Zwischenzeit seinen eigenen Schlüssel registrieren.

Deinen eigenen Schlüssel kannst du nicht selbst zurücksetzen. Das macht ein zweiter Administrator. **Legt deshalb mindestens zwei Administrator-Konten an**, davon mindestens eins ohne AD-Anmeldename (Notfallzugang, falls der DC ausfällt). Gibt es keinen zweiten Admin mehr: [Betriebshandbuch → Notfälle](betrieb.md#notfälle).

## 8. Protokoll

**Protokoll** zeigt die letzten 300 Einträge: wer wann was getan hat (Anmeldung, Stempel, Korrektur, Antrag, Entscheidung, Export, Attest-Abruf, Einstellungsänderung). Die Einträge sind hash-verkettet. Oben steht, ob die Kette lückenlos ist; jede nachträgliche Änderung in der Datenbank würde dort auffallen.

![Protokoll](screenshots/19-protokoll.png)

## 9. Checkliste für den Jahreswechsel

- [ ] **Freie Tage** für das neue Jahr eintragen (Auswertung → Freie Tage → „24.12. und 31.12. als halbe Tage eintragen“).
- [ ] Bis Ende März: Mitarbeiter mit Resturlaub schriftlich auf den Verfall hinweisen (siehe [Handbuch Personal](handbuch-personal.md#3-urlaubskonto)).
- [ ] Prüfen, ob sich Urlaubsanspruch oder Arbeitszeit von Mitarbeitern ändert.
- [ ] Im Assistenten nachsehen, ob das Backup täglich läuft.
