# Handbuch für Mitarbeiter

Die Zeiterfassung läuft im Browser, am PC und am Handy. Die Adresse bekommst du von der IT, z. B. `https://zeit.firma.local`. Sie funktioniert nur im Firmennetz bzw. über VPN.

## Inhalt

1. [Erste Anmeldung](#1-erste-anmeldung)
2. [Täglich anmelden](#2-täglich-anmelden)
3. [Stempeln](#3-stempeln)
4. [Meine Zeiten: Woche, Monat, Tag](#4-meine-zeiten-woche-monat-tag)
5. [Stempel vergessen oder falsch? Korrektur beantragen](#5-stempel-vergessen-oder-falsch-korrektur-beantragen)
6. [Urlaub und Gleitzeittag beantragen](#6-urlaub-und-gleitzeittag-beantragen)
7. [Krank melden](#7-krank-melden)
8. [Team-Kalender](#8-team-kalender)
9. [Passwort ändern](#9-passwort-ändern)
10. [Häufige Fragen](#10-häufige-fragen)

---

## 1. Erste Anmeldung

Du bekommst von der Verwaltung deinen **Benutzernamen** und ein **Einmal-Passwort** und von der IT deinen **YubiKey** (Sicherheitsschlüssel).

> Meldet ihr euch mit dem **Windows-Passwort** an, gibt es kein Einmal-Passwort. Dann nimmst du einfach deinen Windows-Benutzernamen und dein Windows-Passwort, und Schritt 2 entfällt.

1. Adresse im Browser öffnen, Benutzername und Einmal-Passwort eingeben.
2. **Eigenes Passwort festlegen.** Regeln: mindestens 12 Zeichen, mindestens 3 von Kleinbuchstaben, Großbuchstaben, Ziffern und Sonderzeichen. Dein Name oder Benutzername darf nicht vorkommen. Tipp: ein Satz wie `Kaffee-Tasse-Gruen-2026`.
3. **YubiKey registrieren.** Auf „Schlüssel registrieren“ klicken, den YubiKey einstecken und antippen, wenn er blinkt. Fragt Windows nach einer PIN für den Schlüssel, gib die PIN ein, die du mit der IT festgelegt hast.

![Sicherheitsschlüssel einrichten](screenshots/02-sicherheitsschluessel.png)

Ohne registrierten Schlüssel kommst du nicht weiter. Jede Person hat **genau einen** Schlüssel.

## 2. Täglich anmelden

![Anmeldung](screenshots/01-anmelden.png)

1. Benutzername und Passwort eingeben.
2. YubiKey einstecken und antippen.

Ein gestohlenes Passwort allein reicht also niemandem. Nach **60 Minuten ohne Aktivität** wirst du automatisch abgemeldet, spätestens nach 12 Stunden.

Nach **5 falschen Passwörtern** ist das Konto 15 Minuten gesperrt. Danach geht es wieder; die Verwaltung kann die Sperre auch sofort aufheben.

## 3. Stempeln

![Stempeln](screenshots/03-stempeln.png)

Auf der Startseite stehen immer nur die Knöpfe, die gerade passen:

| Knopf | Wann |
|---|---|
| **Kommen** | bei Arbeitsbeginn |
| **Pause Start** / **Pause Ende** | für jede Pause |
| **Gehen** | bei Arbeitsende |

- Die Uhrzeit setzt immer der Server. Du kannst sie nicht verstellen.
- Du kannst beliebig oft am Tag kommen und gehen, z. B. für einen Arzttermin.
- Der Balken zeigt deinen Tag: grün = Arbeit, gelb = Pause.
- Rechts siehst du dein **Überstunden-Saldo** (Stand gestern), wie lange du heute noch bis zum Soll hast, deinen Urlaub und die Woche.

**Pausen (Arbeitszeitgesetz):** Bei mehr als 6 Stunden Arbeit sind 30 Minuten Pause Pflicht, bei mehr als 9 Stunden 45 Minuten. Pausen unter 15 Minuten zählen dabei nicht. Hast du zu wenig Pause gestempelt, zieht das Programm nur die fehlenden Minuten ab (6:10 h ohne Pause werden zu 6:00 h). Es ist trotzdem besser, die Pause richtig zu stempeln.

**Am Handy** sieht alles genauso aus. Ein YubiKey 5 NFC funktioniert auch am Handy: einfach an die Rückseite halten.

![Am Handy](screenshots/04-handy.png)

## 4. Meine Zeiten: Woche, Monat, Tag

Unter **Monat** steht jeder Tag mit Ist, Soll und Differenz, oben der Übertrag aus dem Vormonat und das Saldo am Monatsende. Mit „Vormonat“ und „Folgemonat“ blätterst du. Den Monat kannst du als Excel oder CSV herunterladen.

![Monat](screenshots/05-monat.png)

Ein Klick auf einen Tag öffnet die **Tagesansicht** mit allen Stempeln und Hinweisen, z. B.:

| Hinweis | Bedeutung |
|---|---|
| „Gehen“ fehlt | Du hast vergessen auszustempeln. Die offene Zeit zählt erst, wenn sie korrigiert ist (siehe unten). |
| Pause zu kurz – … Min automatisch abgezogen | Es fehlte gesetzliche Pause. |
| Mehr als 10 Stunden Arbeitszeit | Höchstgrenze nach § 3 ArbZG überschritten. |
| Arbeit an Sonn-/Feiertag | nur zur Information |

**So zählt das Soll:** Wochenenden und Feiertage in Baden-Württemberg haben Soll 0. Bei Urlaub, Krankheit, Schule und Elternzeit ist das Soll ebenfalls 0 (halber Tag: die Hälfte). Ein **Gleitzeittag** lässt das Soll stehen und baut damit Überstunden ab. Am 24.12. und 31.12. ist bei uns nur ein halber Tag Soll, wenn die Firma das so eingetragen hat.

## 5. Stempel vergessen oder falsch? Korrektur beantragen

Du kannst deine Stempel nicht selbst ändern. Du beantragst die Änderung, und dein Vorgesetzter genehmigt sie.

1. **Monat** → auf den Tag klicken.
2. Fehlt ein Stempel: unten bei **Korrektur beantragen** die Art (z. B. „Gehen“), die Uhrzeit und einen Grund eintragen, dann „Antrag stellen“.
3. Ist ein Stempel falsch: in der Liste beim Stempel auf **Stornierung beantragen** klicken und einen Grund angeben.

![Korrektur beantragen](screenshots/06-tag-korrektur.png)

- Deine Vorgesetzten bekommen eine E-Mail. Erst nach der Genehmigung ändert sich die Zeit.
- Solange der Antrag offen ist, kannst du ihn **zurückziehen**.
- Korrekturen sind bis **90 Tage** zurück möglich. Ältere Fehler meldest du deinem Vorgesetzten.
- Nichts wird gelöscht: Ein stornierter Stempel bleibt mit Grund sichtbar.

## 6. Urlaub und Gleitzeittag beantragen

Unter **Abwesenheiten** siehst du oben dein Urlaubskonto: Anspruch, Resturlaub aus dem Vorjahr, genommen / geplant / beantragt und was noch verfügbar ist.

![Abwesenheiten](screenshots/07-abwesenheiten.png)

1. Links „Urlaub oder Gleitzeittag beantragen“: Art wählen, Von und Bis eintragen (Bis leer = nur ein Tag), bei Bedarf „halber Tag“.
2. „Beantragen“. Deine Vorgesetzten bekommen eine E-Mail, du bekommst eine E-Mail mit der Entscheidung.

- Gezählt werden nur Arbeitstage. Wochenenden und Feiertage kosten keinen Urlaub, ein halber freier Tag (24.12./31.12.) kostet einen halben.
- Mehr Urlaub, als verfügbar ist, lässt sich nicht beantragen.
- Wirst du im Urlaub krank, melde dich krank: Diese Tage werden dir gutgeschrieben (§ 9 BUrlG).
- **Resturlaub aus dem Vorjahr verfällt am 31.03.** (wenn die Firma das so eingestellt hat). Die Startseite weist dich vorher darauf hin.
- **Stornieren:** Einen offenen Antrag kannst du jederzeit zurücknehmen, genehmigten Urlaub, solange er noch nicht begonnen hat.

## 7. Krank melden

Unter **Abwesenheiten** rechts „Krank melden“: Von, voraussichtlich bis, „Krankmeldung senden“. Eine Genehmigung ist nicht nötig. Deine Vorgesetzten und die Personalabteilung bekommen eine E-Mail, nur mit dem Zeitraum.

- **Keine Diagnose** in die Bemerkung schreiben.
- **Attest / AU-Bescheinigung** (PDF, JPG oder PNG, max. 5 MB) kannst du gleich mitschicken oder später in der Liste nachreichen („Hochladen“). Das Dokument wird verschlüsselt gespeichert. **Öffnen kann es nur die Personalabteilung**, weder dein Vorgesetzter noch die IT, und auch du selbst nicht mehr. Nach Ablauf der Aufbewahrungsfrist wird es automatisch gelöscht.
- Bei gesetzlich Versicherten ruft die Firma die AU in der Regel elektronisch bei der Krankenkasse ab (eAU). Frag im Zweifel die Personalabteilung, ob du überhaupt etwas hochladen musst.

## 8. Team-Kalender

Unter **Kalender** siehst du den Monat für deine Abteilung. Bei Kollegen steht nur „abwesend“, nicht der Grund. Vorgesetzte und Personal sehen die Art der Abwesenheit.

## 9. Passwort ändern

Oben rechts **Passwort**. Nach dem Ändern werden alle deine anderen Sitzungen (z. B. am Handy) abgemeldet.

Meldet ihr euch mit dem Windows-Passwort an, änderst du es wie gewohnt in Windows.

## 10. Häufige Fragen

**YubiKey verloren oder kaputt?** Sofort der Verwaltung oder IT melden. Sie sperrt den alten Schlüssel und gibt dir ein neues Einmal-Passwort; damit richtest du den neuen Schlüssel ein.

**Passwort vergessen?** Die Verwaltung setzt es zurück und gibt dir ein neues Einmal-Passwort.

**Ich habe vergessen auszustempeln.** Korrektur beantragen (Abschnitt 5), Art „Gehen“ mit der richtigen Uhrzeit.

**Ich habe „Kommen“ doppelt gedrückt.** Das zweite „Kommen“ wird ignoriert, du musst nichts tun.

**Der Browser meldet „Verbindung nicht sicher“.** Nicht weiterklicken, sondern der IT melden.

**Wer sieht meine Daten?** Deine Vorgesetzten sehen die Zeiten und Abwesenheiten ihres Teams, die Personalabteilung die aller Mitarbeiter. Jeder Zugriff auf ein Attest und jede Änderung steht im Protokoll. Mehr in der [Datenschutz-Übersicht](datenschutz.md).
