"""Rechenkern der Zeiterfassung (reine Funktionen, ohne Datenbank).

Regeln:
- Ein Tag wird für sich ausgewertet (keine Schichtarbeit). Ist am Tagesende noch
  "Kommen" oder "Pause" offen, fehlt ein "Gehen": die offene Strecke zählt nicht,
  bis sie korrigiert ist. Heute zählt eine laufende Strecke bis "jetzt".
- Gerechnet wird minutengenau (Sekunden werden abgeschnitten).
- Pausen nach § 4 ArbZG: über 6 h Arbeit mind. 30 Min, über 9 h mind. 45 Min.
  Nur Pausenabschnitte von mindestens 15 Minuten zählen als gesetzliche Pause.
  Fehlt Pause, wird (wenn aktiviert) nur so viel abgezogen wie nötig, damit der
  Tag die Regel erfüllt – z. B. 6:10 h ohne Pause -> 10 Min Abzug -> 6:00 h.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

MIN_BREAK_CHUNK = 15  # Minuten, § 4 Satz 2 ArbZG
MAX_DAILY_WORK = 10 * 60  # § 3 ArbZG
MIN_REST = 11 * 60  # § 5 ArbZG


def seconds_between(a: datetime, b: datetime) -> int:
    """Echte vergangene Sekunden (über UTC, damit die Zeitumstellung stimmt)."""
    return int((b.astimezone(timezone.utc) - a.astimezone(timezone.utc)).total_seconds())


def required_break(work_minutes: int) -> int:
    if work_minutes > 9 * 60:
        return 45
    if work_minutes > 6 * 60:
        return 30
    return 0


def auto_deduction(work_minutes: int, legal_break_minutes: int) -> int:
    """Kleinster Abzug d, sodass Pause + d die Pausenpflicht für (Arbeit - d) erfüllt."""
    for d in range(0, 46):
        if legal_break_minutes + d >= required_break(work_minutes - d):
            return d
    return 45  # pragma: no cover - mathematisch nicht erreichbar


@dataclass(frozen=True)
class Event:
    kind: str  # in | break_start | break_end | out
    ts: datetime  # timezone-aware
    id: int | None = None


@dataclass(frozen=True)
class Segment:
    kind: str  # work | break
    start: datetime
    end: datetime
    running: bool = False  # heute noch offen (bis "jetzt" gerechnet)

    @property
    def seconds(self) -> int:
        return max(0, seconds_between(self.start, self.end))


class ScheduleLike(Protocol):
    valid_from: date

    def minutes_for_weekday(self, weekday: int) -> int: ...


@dataclass
class DayResult:
    day: date
    segments: list[Segment] = field(default_factory=list)
    work_minutes: int = 0  # gestempelte Arbeitszeit
    break_minutes: int = 0  # alle Lücken zwischen erstem Kommen und letztem Gehen
    legal_break_minutes: int = 0  # davon Abschnitte >= 15 Min
    deduction_minutes: int = 0  # automatisch abgezogene Pause
    net_minutes: int = 0  # zählt für den Saldo
    target_minutes: int = 0
    holiday: str | None = None
    half_free: str | None = None  # halber freier Tag (Name), Soll halbiert
    absence: str | None = None  # vacation | flextime | sick | school | parental
    absence_half: bool = False
    scheduled_minutes: int = 0  # Soll laut Arbeitszeitmodell, vor Abwesenheiten
    status: str = "off"  # off | working | break  (nur heute relevant)
    missing_out: bool = False
    warnings: list[str] = field(default_factory=list)
    first_start: datetime | None = None
    last_end: datetime | None = None

    @property
    def diff_minutes(self) -> int:
        return self.net_minutes - self.target_minutes


def build_day(
    day_events: Sequence[Event],
    *,
    tz: ZoneInfo,
    now: datetime | None = None,
    auto_break: bool = True,
) -> DayResult:
    """Wertet die (nach Zeit sortierten) Stempel eines Tages aus."""
    day = day_events[0].ts.astimezone(tz).date() if day_events else None
    res = DayResult(day=day)  # type: ignore[arg-type]
    state = "off"
    open_since: datetime | None = None
    segments: list[Segment] = []

    def warn(msg: str) -> None:
        if msg not in res.warnings:
            res.warnings.append(msg)

    for ev in day_events:
        t = ev.ts
        if ev.kind == "in":
            if state == "off":
                state, open_since = "work", t
            elif state == "break":
                segments.append(Segment("break", open_since, t))  # type: ignore[arg-type]
                state, open_since = "work", t
            else:
                warn("Doppeltes 'Kommen' ignoriert")
        elif ev.kind == "break_start":
            if state == "work":
                segments.append(Segment("work", open_since, t))  # type: ignore[arg-type]
                state, open_since = "break", t
            else:
                warn("'Pause Start' ohne vorheriges 'Kommen' ignoriert")
        elif ev.kind == "break_end":
            if state == "break":
                segments.append(Segment("break", open_since, t))  # type: ignore[arg-type]
                state, open_since = "work", t
            else:
                warn("'Pause Ende' ohne 'Pause Start' ignoriert")
        elif ev.kind == "out":
            if state == "work":
                segments.append(Segment("work", open_since, t))  # type: ignore[arg-type]
            elif state == "break":
                segments.append(Segment("break", open_since, t))  # type: ignore[arg-type]
            else:
                warn("'Gehen' ohne 'Kommen' ignoriert")
            state, open_since = "off", None

    if state != "off" and open_since is not None:
        is_today = now is not None and now.astimezone(tz).date() == day
        if is_today:
            segments.append(Segment(state, open_since, now, running=True))  # type: ignore[arg-type]
            res.status = "working" if state == "work" else "break"
        else:
            res.missing_out = True
            warn("'Gehen' fehlt – offene Zeit zählt erst nach Korrektur")

    res.segments = segments
    work_secs = sum(s.seconds for s in segments if s.kind == "work")
    res.work_minutes = work_secs // 60

    work_segs = [s for s in segments if s.kind == "work"]
    if work_segs:
        res.first_start = work_segs[0].start
        res.last_end = work_segs[-1].end
        # Lücken zwischen Arbeitsabschnitten = Pausen (egal ob über Pause-Knopf oder Gehen/Kommen)
        gaps = [
            seconds_between(a.end, b.start) // 60 for a, b in zip(work_segs, work_segs[1:])
        ]
        res.break_minutes = sum(gaps)
        res.legal_break_minutes = sum(g for g in gaps if g >= MIN_BREAK_CHUNK)
        short = [g for g in gaps if 0 < g < MIN_BREAK_CHUNK]
        if short:
            warn("Pausen unter 15 Min zählen nicht als gesetzliche Pause")

    finished = res.status == "off"
    need = required_break(res.work_minutes)
    if res.legal_break_minutes < need:
        if auto_break and finished:
            res.deduction_minutes = auto_deduction(res.work_minutes, res.legal_break_minutes)
            if res.deduction_minutes:
                warn(f"Pause zu kurz – {res.deduction_minutes} Min automatisch abgezogen")
        elif not auto_break and finished:
            warn("Gesetzliche Pause nicht eingehalten")
    res.net_minutes = res.work_minutes - res.deduction_minutes
    if res.net_minutes > MAX_DAILY_WORK:
        warn("Mehr als 10 Stunden Arbeitszeit (§ 3 ArbZG)")
    return res


def group_by_day(events: Iterable[Event], tz: ZoneInfo) -> dict[date, list[Event]]:
    out: dict[date, list[Event]] = {}
    for ev in sorted(events, key=lambda e: (e.ts, e.id or 0)):
        out.setdefault(ev.ts.astimezone(tz).date(), []).append(ev)
    return out


def schedule_for(day: date, schedules: Sequence[ScheduleLike]) -> ScheduleLike | None:
    current = None
    for s in sorted(schedules, key=lambda s: s.valid_from):
        if s.valid_from <= day:
            current = s
    return current


def daterange(start: date, end: date) -> Iterable[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def compute_days(
    start: date,
    end: date,
    events: Iterable[Event],
    *,
    schedules: Sequence[ScheduleLike],
    holidays: dict[date, str],
    tz: ZoneInfo,
    entry_date: date,
    exit_date: date | None = None,
    now: datetime | None = None,
    auto_break: bool = True,
    absences: dict[date, tuple[str, bool]] | None = None,
    half_days: dict[date, str] | None = None,
) -> list[DayResult]:
    """Tagesergebnisse inkl. Soll für einen Zeitraum (beide Grenzen inklusive).

    absences: Tag -> (Art, halber Tag). Urlaub, Krank, Schule und Elternzeit setzen das Soll
    auf 0 (halber Tag: auf die Hälfte). Ein Gleitzeittag lässt das Soll stehen und baut so
    Überstunden ab.
    """
    absences = absences or {}
    half_days = half_days or {}
    by_day = group_by_day(events, tz)
    results: list[DayResult] = []
    prev_end: datetime | None = None
    # Ruhezeit am ersten Tag braucht das Ende des Vortags
    prev_day_events = by_day.get(start - timedelta(days=1))
    if prev_day_events:
        prev_end = build_day(prev_day_events, tz=tz, now=now, auto_break=auto_break).last_end

    for d in daterange(start, end):
        evs = by_day.get(d, [])
        r = build_day(evs, tz=tz, now=now, auto_break=auto_break) if evs else DayResult(day=d)
        r.day = d
        employed = d >= entry_date and (exit_date is None or d <= exit_date)
        r.holiday = holidays.get(d)
        sched = schedule_for(d, schedules)
        if employed and sched is not None and r.holiday is None:
            r.target_minutes = sched.minutes_for_weekday(d.weekday())
            if d in half_days:
                r.half_free = half_days[d]
                r.target_minutes //= 2
        r.scheduled_minutes = r.target_minutes
        if employed and d in absences:
            r.absence, r.absence_half = absences[d]
            if r.absence != "flextime" and r.holiday is None:
                # halbtags abwesend an einem halb freien Tag = ganzer Rest frei
                r.target_minutes = r.target_minutes // 2 if r.absence_half and not r.half_free else 0
        if r.work_minutes and (r.holiday or d.weekday() == 6):
            r.warnings.append("Arbeit an Sonn-/Feiertag")
        if r.first_start and prev_end:
            rest = seconds_between(prev_end, r.first_start) // 60
            if rest < MIN_REST:
                r.warnings.append(f"Ruhezeit nur {rest // 60}:{rest % 60:02d} h (mind. 11 h, § 5 ArbZG)")
        # Tag ohne Arbeit: Ruhezeit zum Folgetag ist automatisch erfüllt
        prev_end = r.last_end
        results.append(r)
    return results


def fmt_minutes(minutes: int, signed: bool = False) -> str:
    sign = "-" if minutes < 0 else ("+" if signed and minutes > 0 else "")
    m = abs(int(minutes))
    return f"{sign}{m // 60}:{m % 60:02d}"
