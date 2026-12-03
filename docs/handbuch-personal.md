# Handbuch für die Personalabteilung

Die Rolle **Personal** sieht alle Mitarbeiter, darf alle Anträge entscheiden (außer den eigenen), trägt Abwesenheiten ein und ist **die einzige Rolle, die Atteste öffnen darf**. Alles aus dem [Handbuch für Vorgesetzte](handbuch-vorgesetzte.md) gilt für dich für alle Mitarbeiter.

## Inhalt

1. [Abwesenheiten eintragen](#1-abwesenheiten-eintragen)
2. [Krankmeldungen und Atteste](#2-krankmeldungen-und-atteste)
3. [Urlaubskonto](#3-urlaubskonto)
4. [Auswertung und Export](#4-auswertung-und-export)
5. [Freie Tage (z. B. 24.12./31.12.)](#5-freie-tage-z-b-24123112)
6. [Startwerte aus der bisherigen Excel](#6-startwerte-aus-der-bisherigen-excel)
7. [Wer darf was?](#7-wer-darf-was)

---

## 1. Abwesenheiten eintragen

Kalender → auf den Namen klicken (oder in der Auswertung auf die Zahl beim Urlaub) → **Abwesenheiten** des Mitarbeiters.

![Abwesenheiten eines Mitarbeiters aus Sicht der Personalabteilung](screenshots/11-personal-abwesenheiten.png)

Unter „Abwesenheit eintragen“ wählst du die Art: **Urlaub, Gleitzeittag, Krank, Schule, Elternzeit**. Eingetragene Abwesenheiten sind sofort genehmigt; es gibt keinen Antrag. Das ist z. B. für Berufsschultage, Elternzeit oder nachträglich gemeldeten Urlaub gedacht.

**Stornieren** geht mit Grund. Gelöscht wird nie etwas; die Stornierung steht mit Grund im Protokoll.

**Wirkung auf das Zeitkonto:** Urlaub, Krank, Schule und Elternzeit setzen das Soll des Tages auf 0 (halber Tag: die Hälfte). Ein Gleitzeittag lässt das Soll stehen und baut Überstunden ab. Beantragte, noch nicht genehmigte Tage zählen noch nicht.

## 2. Krankmeldungen und Atteste

Mitarbeiter melden sich selbst krank, oder Vorgesetzte bzw. du tragen es ein. Du bekommst bei jeder Krankmeldung eine E-Mail (nur Zeitraum).

**Attest öffnen:** In der Liste der Abwesenheiten steht beim Eintrag der Dateiname als Link. Nur du siehst diesen Link; Vorgesetzte und Administratoren sehen nur „vorhanden (Datum)“. Auch der Mitarbeiter selbst kann sein Attest nach dem Hochladen nicht mehr öffnen. Jeder Abruf steht im Protokoll.

**Attest hochladen:** Bringt jemand das Attest auf Papier, kannst du es einscannen und beim Eintrag hochladen (PDF, JPG oder PNG, max. 5 MB).

**Automatische Löschung:** Nach Ablauf der Aufbewahrungsfrist (Voreinstellung **12 Monate** nach Ende der Krankheit, einstellbar unter Einstellungen → Regeln) wird das Dokument gelöscht. Der Krankheitszeitraum bleibt als Teil der Zeiterfassung erhalten, ebenso der Vermerk, dass es ein Attest gab. Welche Frist sinnvoll ist, steht in der [Datenschutz-Übersicht](datenschutz.md#aufbewahrungsfristen).

Bitte achtet darauf, dass niemand Diagnosen in Bemerkungen schreibt.

## 3. Urlaubskonto

Oben auf der Abwesenheitsseite jedes Mitarbeiters:

| Feld | Bedeutung |
|---|---|
| Anspruch | Jahresurlaub laut Mitarbeiterdaten. Im Eintritts- und Austrittsjahr anteilig (1/12 je vollem Monat, § 5 BUrlG). |
| Resturlaub Vorjahr | Übrig gebliebene Tage. Verfallen nach dem eingestellten Stichtag (Voreinstellung 31.03.), siehe unten. |
| Genommen / geplant / beantragt | Vergangene, künftige genehmigte und offene Tage |
| Noch verfügbar | Was noch beantragt werden kann. Anträge darüber hinaus werden abgelehnt. |

Krankheitstage während eines Urlaubs zählen nicht als Urlaub (§ 9 BUrlG); das rechnet das Programm automatisch.

> **Verfall von Resturlaub:** Nach der Rechtsprechung (BAG 2019) verfällt Urlaub nur, wenn der Arbeitgeber rechtzeitig und konkret auf den drohenden Verfall hingewiesen hat. Das Programm zeigt den drohenden Verfall auf der Startseite des Mitarbeiters an. Den formalen Hinweis bitte zusätzlich schriftlich geben.

## 4. Auswertung und Export

**Auswertung** zeigt die Jahresübersicht aller Mitarbeiter: Ist, Soll, Saldo, Urlaub, Gleitzeittage, Krankheitstage und Hinweise nach dem Arbeitszeitgesetz. Mit „Excel“ lädst du sie herunter.

![Auswertung](screenshots/10-auswertung.png)

Weitere Exporte:

| Export | Wo |
|---|---|
| Monatsnachweis eines Mitarbeiters (Excel, CSV) | Monat → Mitarbeiter wählen → Excel / CSV |
| Monatsübersicht aller Mitarbeiter (Excel) | Monat → „Monatsübersicht“ |

Exporte sind gegen Formel-Tricks in Excel geschützt, und jeder Export steht im Protokoll.

## 5. Freie Tage (z. B. 24.12./31.12.)

Auswertung → **Freie Tage**. Hier trägst du Tage ein, die die Firma freiwillig für alle freigibt:

- **ganzer Tag:** Soll 0, kostet keinen Urlaub
- **halber Tag:** Soll halbiert, Urlaub kostet dort nur 0,5 Tage

Der Knopf **„24.12. und 31.12. als halbe Tage eintragen“** erledigt das für ein Jahr mit einem Klick (fällt einer auf ein Wochenende, wird er übersprungen). Bitte **jedes Jahr einmal** ausführen. Änderungen wirken sofort, auch rückwirkend, in allen Salden.

![Freie Tage](screenshots/14-freie-tage.png)

Gesetzliche Feiertage in Baden-Württemberg trägt das Programm selbst ein.

## 6. Startwerte aus der bisherigen Excel

Auswertung → **Excel-Import**. Einmalig beim Umstieg: Die bisherige Zeitsaldo-Datei eines Mitarbeiters hochladen und den Mitarbeiter wählen. Die **Vorschau** zeigt je Monat den nachgerechneten Saldo und den Wert aus der Excel; Abweichungen sind rot markiert. Übernommen werden Stichtag, Start-Saldo, Resturlaub, Urlaubstage pro Jahr, Arbeitszeit Mo–Fr und die Abwesenheiten. Alle Werte lassen sich vor dem Übernehmen ändern.

![Excel-Import](screenshots/15-excel-import.png)

Nicht übernommen werden die einzelnen Kommen/Gehen-Zeiten der Vergangenheit. Die Excel-Dateien deshalb als Nachweis aufbewahren. Details: [Betriebshandbuch → Excel-Import](betrieb.md#excel-import--was-genau-passiert).

## 7. Wer darf was?

| | Mitarbeiter | Vorgesetzter (sein Team) | Personal | Administrator |
|---|---|---|---|---|
| Urlaub / Gleitzeittag beantragen | ✔ für sich | ✔ für sich | ✔ für sich | ✔ für sich |
| Anträge genehmigen/ablehnen | – | ✔ | ✔ alle | ✔ alle |
| Krank melden | ✔ für sich | ✔ | ✔ | ✔ |
| Schule, Elternzeit, Urlaub direkt eintragen | – | – | ✔ | ✔ |
| Stornieren | eigene Anträge; Urlaub vor Beginn | ✔ mit Grund | ✔ mit Grund | ✔ mit Grund |
| Attest hochladen | ✔ eigene Krankmeldung | – | ✔ | – |
| **Attest öffnen** | – | – | **✔** | – |
| Zeiten korrigieren | per Antrag | ✔ direkt | ✔ direkt | ✔ direkt |
| Team-Kalender | Abteilung, nur „abwesend“ | Team mit Art | alle mit Art | alle mit Art |
| Mitarbeiter anlegen, Einstellungen | – | – | – | ✔ |

Niemand entscheidet über den eigenen Antrag.
