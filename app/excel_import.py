"""Import der bisherigen Excel-Vorlage "Zeitsaldo" (ein Arbeitsblatt je Monat + Blatt "Urlaub JJJJ").

Aufbau eines Monatsblatts (so wie in der Vorlage):
  G2 Monat, G3 Jahr, G4 Name, G5 Personalnummer
  G6/I6 Übertrag Vormonat (Stunden / Minuten, Vorzeichen in beiden Teilen)
  G7..G11 / I7..I11 Soll Mo..Fr (Stunden / Minuten)
  G12/I12 aktueller Saldo (Stunden / Minuten)
  Zeilen 17-47: B Tag, C Anfang Std. oder Kürzel (g/k/u/f/e/s), D Anfang Min.,
                E Ende Std., F Ende Min., G Pause Std., H Pause Min.

Die Rechnung der Vorlage wird nachgebildet: Ein Tag zählt erst, wenn die Pause eingetragen ist.
"g" (Gleitzeit) zählt 0 Stunden Ist gegen das normale Soll. k/u/f/e/s zählen weder Ist noch Soll.
Der Übertrag eines Monats ist der Saldo des Vormonats, außer er wurde im Blatt von Hand überschrieben.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta

from openpyxl import load_workbook

from app.holidays import public_holidays

MONTH_NAMES = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
               "Oktober", "November", "Dezember"]
CODES = {"u": "vacation", "k": "sick", "g": "flextime", "s": "school", "e": "parental"}
MAX_BYTES = 3 * 1024 * 1024
MAX_UNCOMPRESSED = 60 * 1024 * 1024  # Schutz vor "Zip-Bomben"


class ImportError_(Exception):
    pass


@dataclass
class DayEntry:
    day: date
    code: str | None  # u/k/g/s/e/f oder None bei Arbeitszeit
    ist: int = 0  # Minuten
    soll: int = 0


@dataclass
class MonthData:
    month: int
    days: list[DayEntry] = field(default_factory=list)
    carry_override: int | None = None  # von Hand eingetragener Übertrag (Minuten)
    cached_saldo: int | None = None  # Saldo, den Excel zuletzt angezeigt hat

    @property
    def diff(self) -> int:
        return sum(d.ist - d.soll for d in self.days)

    @property
    def has_entries(self) -> bool:
        return any(d.code is not None or d.ist or d.soll for d in self.days)


@dataclass
class ParsedFile:
    name: str
    personnel_no: str
    year: int
    schedule: list[int]  # Mo..So in Minuten (Sa/So = 0)
    months: dict[int, MonthData]
    vacation_carry: float | None
    vacation_year: float | None
    warnings: list[str] = field(default_factory=list)

    def saldo_end(self, month: int) -> int:
        """Saldo am Monatsende, gerechnet wie die Vorlage."""
        saldo = 0
        for m in range(1, month + 1):
            md = self.months.get(m)
            if md is None:
                continue
            if md.carry_override is not None:
                saldo = md.carry_override
            saldo += md.diff
        return saldo

    def last_month_with_entries(self) -> int | None:
        filled = [m for m, md in self.months.items() if md.has_entries]
        return max(filled) if filled else None

    def entries(self) -> list[DayEntry]:
        return [d for m in sorted(self.months) for d in self.months[m].days]

    def vacation_days_until(self, last: date) -> float:
        return float(sum(1 for d in self.entries() if d.code == "u" and d.day <= last))

    def absences(self, state: str = "BW") -> list[tuple[str, date, date]]:
        """Zusammenhängende Abwesenheiten (Art, von, bis). Wochenenden/Feiertage überbrücken."""
        hol = public_holidays(state, self.year)
        out: list[list] = []
        for d in self.entries():
            kind = CODES.get(d.code or "")
            if kind is None:
                continue
            if out and out[-1][0] == kind and _only_free_days_between(out[-1][2], d.day, hol):
                out[-1][2] = d.day
            else:
                out.append([kind, d.day, d.day])
        return [(k, a, b) for k, a, b in out]


def _only_free_days_between(a: date, b: date, hol: dict) -> bool:
    d = a + timedelta(days=1)
    while d < b:
        if d.weekday() < 5 and d not in hol:
            return False
        d += timedelta(days=1)
    return True


def _num(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip().replace(",", "."))
        except ValueError:
            return None
    return None


def _hm(h, m) -> int | None:
    hn, mn = _num(h), _num(m)
    if hn is None and mn is None:
        return None
    return round((hn or 0) * 60 + (mn or 0))


def _check_zip(data: bytes) -> None:
    if len(data) > MAX_BYTES:
        raise ImportError_("Datei zu groß (max. 3 MB)")
    if not data.startswith(b"PK\x03\x04"):
        raise ImportError_("Keine Excel-Datei (.xlsx)")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNCOMPRESSED:
                raise ImportError_("Datei ist entpackt zu groß")
    except zipfile.BadZipFile:
        raise ImportError_("Datei ist beschädigt")


def parse(data: bytes) -> ParsedFile:
    _check_zip(data)
    try:
        raw = load_workbook(io.BytesIO(data), data_only=False, read_only=False)
        cached = load_workbook(io.BytesIO(data), data_only=True, read_only=False)
    except Exception:
        raise ImportError_("Datei konnte nicht gelesen werden")
    sheets = [n for n in MONTH_NAMES if n in raw.sheetnames]
    if not sheets:
        raise ImportError_("Keine Monatsblätter (Januar … Dezember) gefunden - ist das die Zeitsaldo-Vorlage?")
    first = cached[sheets[0]]
    year = _num(first["G3"].value)
    if year is None or not 2000 <= year <= 2100:
        raise ImportError_("Jahr (Feld G3) nicht gefunden")
    year = int(year)
    name = str(first["G4"].value or "").strip()
    pno = first["G5"].value
    pno = "" if pno in (None, 0, "0") else str(pno).strip()
    if isinstance(pno, str) and pno.endswith(".0"):
        pno = pno[:-2]
    schedule = [_hm(first[f"G{r}"].value, first[f"I{r}"].value) or 0 for r in range(7, 12)] + [0, 0]

    pf = ParsedFile(name=name, personnel_no=pno, year=year, schedule=schedule, months={},
                    vacation_carry=None, vacation_year=None)
    for sheet_name in sheets:
        m = MONTH_NAMES.index(sheet_name) + 1
        ws_raw, ws = raw[sheet_name], cached[sheet_name]
        md = MonthData(month=m)
        g6, i6 = ws_raw["G6"].value, ws_raw["I6"].value
        if not (isinstance(g6, str) and g6.startswith("=")) or not (isinstance(i6, str) and i6.startswith("=")):
            # von Hand eingetragen (mind. ein Teil ist kein Verweis auf den Vormonat)
            gh = _num(ws["G6"].value) if isinstance(g6, str) and g6.startswith("=") else _num(g6)
            im = _num(ws["I6"].value) if isinstance(i6, str) and i6.startswith("=") else _num(i6)
            md.carry_override = round((gh or 0) * 60 + (im or 0))
        cg, ci = _num(ws["G12"].value), _num(ws["I12"].value)
        if cg is not None or ci is not None:
            md.cached_saldo = round((cg or 0) * 60 + (ci or 0))
        sched_m = [_hm(ws[f"G{r}"].value, ws[f"I{r}"].value) for r in range(7, 12)]
        sched_m = [s if s is not None else schedule[i] for i, s in enumerate(sched_m)]
        for row in range(17, 48):
            dnum = _num(ws.cell(row, 2).value)
            if dnum is None:
                continue
            try:
                d = date(year, m, int(dnum))
            except ValueError:
                continue
            c = ws.cell(row, 3).value
            code = c.strip().lower() if isinstance(c, str) else None
            target = sched_m[d.weekday()] if d.weekday() < 5 else 0
            if code == "g":
                md.days.append(DayEntry(d, "g", 0, target))
                continue
            if code in ("u", "k", "f", "e", "s"):
                md.days.append(DayEntry(d, code))
                continue
            if code:  # z. B. "-" -> ignorieren
                continue
            start = _hm(c, ws.cell(row, 4).value)
            end = _hm(ws.cell(row, 5).value, ws.cell(row, 6).value)
            pause_h, pause_m = ws.cell(row, 7).value, ws.cell(row, 8).value
            if start is None or end is None or pause_m is None:
                continue  # Vorlage zählt den Tag erst mit eingetragener Pause
            pause = _hm(pause_h, pause_m) or 0
            ist = end - start - pause
            if ist < 0:
                pf.warnings.append(f"{d.strftime('%d.%m.%Y')}: Ende vor Anfang - Tag ignoriert")
                continue
            md.days.append(DayEntry(d, None, ist, target))
        pf.months[m] = md

    vac_name = next((n for n in cached.sheetnames if n.lower().startswith("urlaub")), None)
    if vac_name:
        v = cached[vac_name]
        pf.vacation_carry = _num(v["I5"].value)
        pf.vacation_year = _num(v["I6"].value)
    for md in pf.months.values():
        for d in md.days:
            if d.code == "f" and d.day not in public_holidays("BW", year):
                pf.warnings.append(f"{d.day.strftime('%d.%m.%Y')}: als Feiertag (f) markiert, ist aber kein "
                                   "gesetzlicher Feiertag in BW - bitte unter „Freie Tage“ als ganzen oder "
                                   "halben freien Tag eintragen")
    return pf
