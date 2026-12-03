"""Fachlogik mit Datenbankzugriff: Stempeln, Auswertungen, Salden, Korrekturen."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app import sysconfig
from app.config import settings
from app.holidays import public_holidays
from app.models import Absence, Holiday, TimeEvent, User, user_approvers
from app.timecalc import DayResult, Event, build_day, compute_days

TZ = settings.timezone

# Welcher Stempel ist im jeweiligen Zustand erlaubt?
ALLOWED_NEXT = {
    "off": ("in",),
    "working": ("break_start", "out"),
    "break": ("break_end", "out"),
}
KIND_LABELS = {
    "in": "Kommen",
    "break_start": "Pause Start",
    "break_end": "Pause Ende",
    "out": "Gehen",
}


class StampError(Exception):
    pass


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def local_today(now: datetime | None = None) -> date:
    return (now or now_utc()).astimezone(TZ).date()


def day_bounds_utc(start: date, end: date) -> tuple[datetime, datetime]:
    a = datetime.combine(start, time.min, TZ).astimezone(timezone.utc)
    b = datetime.combine(end + timedelta(days=1), time.min, TZ).astimezone(timezone.utc)
    return a, b


def load_events(db: Session, user_id: int, start: date, end: date, *, include_voided=False) -> list[TimeEvent]:
    a, b = day_bounds_utc(start, end)
    q = select(TimeEvent).where(TimeEvent.user_id == user_id, TimeEvent.ts >= a, TimeEvent.ts < b)
    if not include_voided:
        q = q.where(TimeEvent.voided_at.is_(None))
    return list(db.scalars(q.order_by(TimeEvent.ts, TimeEvent.id)))


def to_calc(events: list[TimeEvent]) -> list[Event]:
    return [Event(e.kind, e.ts, e.id) for e in events if e.voided_at is None]


def _company_days(db: Session, state: str, start: date, end: date) -> list[Holiday]:
    return list(db.scalars(select(Holiday).where(Holiday.state == state, Holiday.day.between(start, end))))


def holidays_for(db: Session, state: str, start: date, end: date) -> dict[date, str]:
    """Ganztägig freie Tage: gesetzliche Feiertage + vom Arbeitgeber ganz freigegebene Tage."""
    days: dict[date, str] = {}
    for y in range(start.year, end.year + 1):
        days.update(public_holidays(state, y))
    for h in _company_days(db, state, start, end):
        if not h.half_day:
            days[h.day] = h.name
    return days


def half_days_for(db: Session, state: str, start: date, end: date) -> dict[date, str]:
    """Vom Arbeitgeber halb freigegebene Tage (z. B. Heiligabend, Silvester): Soll wird halbiert."""
    legal = {}
    for y in range(start.year, end.year + 1):
        legal.update(public_holidays(state, y))
    return {h.day: h.name for h in _company_days(db, state, start, end) if h.half_day and h.day not in legal}


def load_absences(db: Session, user_id: int, start: date, end: date,
                  statuses: tuple[str, ...] = ("approved",)) -> list[Absence]:
    q = select(Absence).where(Absence.user_id == user_id, Absence.status.in_(statuses),
                              Absence.start_date <= end, Absence.end_date >= start)
    return list(db.scalars(q.order_by(Absence.start_date, Absence.id)))


# Krank geht vor Urlaub/Gleitzeit (§ 9 BUrlG: Krankheitstage im Urlaub zählen nicht als Urlaub)
ABSENCE_PRIORITY = {"sick": 0, "parental": 1, "school": 2, "vacation": 3, "flextime": 4}


def absence_map(db: Session, user_id: int, start: date, end: date) -> dict[date, tuple[str, bool]]:
    """Genehmigte Abwesenheiten je Tag: Tag -> (Art, halber Tag)."""
    out: dict[date, tuple[str, bool]] = {}
    for a in load_absences(db, user_id, start, end):
        d = max(a.start_date, start)
        while d <= min(a.end_date, end):
            cur = out.get(d)
            if cur is None or ABSENCE_PRIORITY[a.kind] < ABSENCE_PRIORITY[cur[0]]:
                out[d] = (a.kind, a.half_day)
            d += timedelta(days=1)
    return out


def day_results(db: Session, user: User, start: date, end: date, now: datetime | None = None) -> list[DayResult]:
    now = now or now_utc()
    events = to_calc(load_events(db, user.id, start - timedelta(days=1), end))
    return compute_days(
        start, end, events,
        schedules=user.schedules,
        holidays=holidays_for(db, user.state, start, end),
        half_days=half_days_for(db, user.state, start, end),
        tz=TZ,
        entry_date=user.entry_date,
        exit_date=user.exit_date,
        now=now,
        auto_break=sysconfig.rule(db, "auto_break_deduction", settings.auto_break_deduction),
        absences=absence_map(db, user.id, start, end),
    )


@dataclass
class Balance:
    until: date
    minutes: int  # Saldo inkl. Startwert bis einschließlich 'until'


def balance(db: Session, user: User, until: date, now: datetime | None = None) -> Balance:
    """Saldo bis 'until' – höchstens bis gestern: der laufende Tag und die Zukunft zählen nicht."""
    now = now or now_utc()
    until = min(until, local_today(now) - timedelta(days=1))
    start = max(user.balance_start_date, user.entry_date)
    if until < start:
        return Balance(until, user.opening_balance_minutes)
    results = day_results(db, user, start, until, now)
    expire = sysconfig.rule(db, "overtime_expires_year_end", settings.overtime_expires_year_end)
    total = user.opening_balance_minutes
    year = start.year
    for r in results:
        if r.day.year != year:
            if expire:
                total = min(total, 0)  # Plusstunden verfallen zum Jahreswechsel, Minusstunden bleiben
            year = r.day.year
        total += r.diff_minutes
    return Balance(until, total)


def today_result(db: Session, user: User, now: datetime | None = None) -> DayResult:
    now = now or now_utc()
    today = local_today(now)
    return day_results(db, user, today, today, now)[0]


def current_status(db: Session, user: User, now: datetime | None = None) -> str:
    now = now or now_utc()
    today = local_today(now)
    events = to_calc(load_events(db, user.id, today, today))
    if not events:
        return "off"
    return build_day(events, tz=TZ, now=now).status


def stamp(db: Session, user: User, kind: str, *, ip: str | None, source: str = "web") -> TimeEvent:
    """Stempelt mit Serverzeit. Prüft, ob der Stempel im aktuellen Zustand erlaubt ist."""
    if kind not in KIND_LABELS:
        raise StampError("Unbekannte Stempelart")
    if not user.is_active:
        raise StampError("Konto ist deaktiviert")
    now = now_utc()
    today = local_today(now)
    if today < user.entry_date or (user.exit_date and today > user.exit_date):
        raise StampError("Außerhalb des Beschäftigungszeitraums")
    # Sperrt die Zeile des Benutzers -> Doppelklick / zwei Tabs erzeugen keine Doppelstempel
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    status = current_status(db, user, now)
    if kind not in ALLOWED_NEXT[status]:
        raise StampError(f"'{KIND_LABELS[kind]}' ist gerade nicht möglich")
    ev = TimeEvent(user_id=user.id, kind=kind, ts=now, source=source, created_by_id=user.id)
    db.add(ev)
    db.flush()
    write_audit(db, "stamp", actor_id=user.id, entity_type="time_event", entity_id=ev.id, ip=ip,
                details={"kind": kind, "ts": now.isoformat(), "source": source})
    return ev


def add_correction(
    db: Session, *, actor: User, target: User, kind: str, local_dt: datetime, reason: str, ip: str | None
) -> TimeEvent:
    if kind not in KIND_LABELS:
        raise StampError("Unbekannte Stempelart")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise StampError("Bitte einen Grund angeben")
    ts = local_dt.replace(tzinfo=TZ).astimezone(timezone.utc)
    if ts > now_utc() + timedelta(minutes=1):
        raise StampError("Stempel in der Zukunft sind nicht erlaubt")
    ev = TimeEvent(user_id=target.id, kind=kind, ts=ts, source="correction", note=reason[:500],
                   created_by_id=actor.id)
    db.add(ev)
    db.flush()
    write_audit(db, "correction_add", actor_id=actor.id, entity_type="time_event", entity_id=ev.id,
                ip=ip, details={"user_id": target.id, "kind": kind, "ts": ts.isoformat(), "reason": reason})
    return ev


def void_event(db: Session, *, actor: User, event: TimeEvent, reason: str, ip: str | None) -> None:
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise StampError("Bitte einen Grund angeben")
    if event.voided_at is not None:
        raise StampError("Stempel ist bereits storniert")
    event.voided_at = now_utc()
    event.voided_by_id = actor.id
    event.void_reason = reason[:500]
    write_audit(db, "correction_void", actor_id=actor.id, entity_type="time_event", entity_id=event.id,
                ip=ip, details={"user_id": event.user_id, "kind": event.kind, "ts": event.ts.isoformat(),
                                "reason": reason})


# ---------------------------------------------------------------- Berechtigungen

def team_of(db: Session, manager: User) -> list[User]:
    """Mitarbeiter, für die 'manager' als Vorgesetzter eingetragen ist."""
    q = (select(User).join(user_approvers, user_approvers.c.user_id == User.id)
         .where(user_approvers.c.approver_id == manager.id).order_by(User.last_name, User.first_name))
    return list(db.scalars(q))


def is_approver_of(viewer: User, target: User) -> bool:
    return viewer.id != target.id and any(a.id == viewer.id for a in target.approvers)


def can_correct(viewer: User, target: User) -> bool:
    """Stempel eines anderen direkt korrigieren: Admin, Personal, eingetragene Vorgesetzte."""
    if viewer.is_admin:
        return True
    if viewer.id == target.id:
        return False
    return viewer.is_hr or is_approver_of(viewer, target)


def can_view(db: Session, viewer: User, target: User) -> bool:
    if viewer.id == target.id or viewer.sees_all:
        return True
    return is_approver_of(viewer, target)


def visible_users(db: Session, viewer: User) -> list[User]:
    if viewer.sees_all:
        return list(db.scalars(select(User).order_by(User.last_name, User.first_name)))
    users = {u.id: u for u in team_of(db, viewer)}
    users[viewer.id] = viewer
    return sorted(users.values(), key=lambda u: (u.last_name, u.first_name))


def search_users(db: Session, term: str) -> list[User]:
    like = f"%{term.strip()}%"
    return list(db.scalars(select(User).where(or_(
        User.first_name.ilike(like), User.last_name.ilike(like), User.personnel_no.ilike(like)
    )).order_by(User.last_name)))
