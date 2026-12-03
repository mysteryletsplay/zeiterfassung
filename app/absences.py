"""Abwesenheiten: Anträge, Genehmigung, Krankmeldung, Urlaubskonto, Benachrichtigungen."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import mailer, sysconfig
from app.audit import write_audit
from app.config import settings
from app.models import Absence, User
from app.services import (
    half_days_for,
    holidays_for,
    is_approver_of,
    load_absences,
    local_today,
    now_utc,
)
from app.timecalc import schedule_for

KIND_LABELS = {
    "vacation": "Urlaub",
    "flextime": "Gleitzeittag",
    "sick": "Krank",
    "school": "Schule",
    "parental": "Elternzeit",
}
STATUS_LABELS = {
    "requested": "beantragt",
    "approved": "genehmigt",
    "rejected": "abgelehnt",
    "cancelled": "storniert",
}
# müssen genehmigt werden
REQUEST_KINDS = ("vacation", "flextime")
# dürfen sich mit einer Krankmeldung überschneiden (Krank geht vor)
SICK_MAY_OVERLAP = ("vacation", "flextime")
MAX_DAYS = 400


class AbsenceError(Exception):
    pass


def _fmt_day(d: date) -> str:
    return f"{d.day:02d}.{d.month:02d}.{d.year}"


def fmt_range(a: Absence) -> str:
    if a.start_date == a.end_date:
        return _fmt_day(a.start_date) + (" (halber Tag)" if a.half_day else "")
    return f"{_fmt_day(a.start_date)} - {_fmt_day(a.end_date)}"


def fmt_days(x: float) -> str:
    return f"{x:.1f}".replace(".", ",").replace(",0", "")


# ---------------------------------------------------------------- Arbeitstage & Urlaubskonto

def workdays(db: Session, user: User, start: date, end: date) -> list[tuple[date, float]]:
    """Arbeitstage mit Anteil: Soll > 0 laut Arbeitszeitmodell, ohne Feiertage, innerhalb der
    Beschäftigung. Halb freie Tage (z. B. Heiligabend) zählen 0,5."""
    hol = holidays_for(db, user.state, start, end)
    half = half_days_for(db, user.state, start, end)
    out = []
    d = start
    while d <= end:
        employed = d >= user.entry_date and (user.exit_date is None or d <= user.exit_date)
        sched = schedule_for(d, user.schedules)
        if employed and d not in hol and sched is not None and sched.minutes_for_weekday(d.weekday()) > 0:
            out.append((d, 0.5 if d in half else 1.0))
        d += timedelta(days=1)
    return out


def _sick_days(db: Session, user: User, start: date, end: date) -> set[date]:
    days: set[date] = set()
    for s in load_absences(db, user.id, start, end):
        if s.kind == "sick":
            d = s.start_date
            while d <= s.end_date:
                days.add(d)
                d += timedelta(days=1)
    return days


def charged_days(db: Session, absence: Absence, *, year: int | None = None,
                 sick: set[date] | None = None) -> list[tuple[date, float]]:
    """Welche Tage einer Abwesenheit als (Urlaubs-)Tage zählen. Krankheitstage zählen nicht (§ 9 BUrlG)."""
    user = absence.user if absence.user is not None else db.get(User, absence.user_id)
    start, end = absence.start_date, absence.end_date
    if year is not None:
        start, end = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        if start > end:
            return []
    if sick is None:
        sick = _sick_days(db, user, start, end) if absence.kind != "sick" else set()
    # Halbtags-Abwesenheit kostet 0,5 Tage; an einem halb freien Tag (z. B. Heiligabend) ebenfalls 0,5
    cap = 0.5 if absence.half_day else 1.0
    return [(d, min(cap, f)) for d, f in workdays(db, user, start, end) if d not in sick]


def day_count(db: Session, absence: Absence) -> float:
    return sum(v for _, v in charged_days(db, absence))


def account_start(user: User) -> date:
    return max(user.balance_start_date, user.entry_date)


def _carry_expiry(db: Session, year: int) -> date | None:
    v = sysconfig.rule(db, "vacation_carryover_until", settings.vacation_carryover_until)
    if not v:
        return None
    month, day = (int(x) for x in v.split("-"))
    return date(year, month, day)


def _entitlement(user: User, year: int) -> float:
    """Jahresanspruch. Startjahr = 'Resturlaub zum Start'. Ein-/Austrittsjahr anteilig (§ 5 BUrlG)."""
    if year == account_start(user).year:
        return float(user.opening_vacation_days or 0)
    full = float(user.vacation_days_per_year or 0)
    months = 12
    if user.entry_date.year == year:
        months = 12 - user.entry_date.month + (1 if user.entry_date.day == 1 else 0)
    if user.exit_date and user.exit_date.year == year and user.exit_date.month <= 6:
        last_full = user.exit_date.month - (0 if user.exit_date == _month_end(user.exit_date) else 1)
        months = min(months, max(0, last_full))
    if months >= 12:
        return full
    raw = full * months / 12
    whole = math.floor(raw)
    # Bruchteile ab einem halben Tag werden aufgerundet (§ 5 Abs. 2 BUrlG)
    return float(whole + 1) if raw - whole >= 0.5 else float(whole)


def _month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


@dataclass
class VacationAccount:
    year: int
    entitlement: float = 0.0
    carryover: float = 0.0
    carryover_expires: date | None = None
    carryover_at_risk: float = 0.0  # verfällt, wenn nicht bis zum Stichtag genommen
    carryover_expired: float = 0.0  # bereits verfallen
    taken: float = 0.0  # genehmigt, bis heute
    planned: float = 0.0  # genehmigt, ab morgen
    requested: float = 0.0  # beantragt, noch nicht entschieden
    year_end: float = 0.0  # was am Jahresende übrig bleibt (inkl. beantragter Tage)
    active: bool = True

    @property
    def available(self) -> float:
        """Verfügbar für neue Anträge (heute betrachtet)."""
        return self.entitlement + self.carryover - self.carryover_expired - self.taken - self.planned - self.requested


def _year_numbers(db: Session, user: User, year: int, statuses: tuple[str, ...],
                  extra: Absence | None = None) -> tuple[float, float, list[tuple[date, float, str]]]:
    """Anspruch, Übertrag und alle Urlaubstage des Jahres (Tag, Wert, Status)."""
    start = max(date(year, 1, 1), account_start(user))
    end = date(year, 12, 31)
    absences = [a for a in load_absences(db, user.id, start, end, statuses) if a.kind == "vacation"]
    if extra is not None:
        absences.append(extra)
    sick = _sick_days(db, user, start, end)
    days: list[tuple[date, float, str]] = []
    for a in absences:
        for d, v in charged_days(db, a, year=year, sick=sick):
            if d >= start:
                days.append((d, v, a.status))
    carry = 0.0
    if year > account_start(user).year:
        carry = _year_end(db, user, year - 1)
    return _entitlement(user, year), carry, days


def _year_end(db: Session, user: User, year: int) -> float:
    """Resturlaub am Ende des Jahres (nur genehmigte Tage) -> Übertrag ins Folgejahr."""
    ent, carry, days = _year_numbers(db, user, year, ("approved",))
    used = sum(v for _, v, _ in days)
    expiry = _carry_expiry(db, year)
    usable = carry if expiry is None else min(carry, sum(v for d, v, _ in days if d <= expiry))
    return ent + usable - used


def vacation_account(db: Session, user: User, year: int, *, today: date | None = None,
                     extra: Absence | None = None) -> VacationAccount:
    today = today or local_today()
    if year < account_start(user).year:
        return VacationAccount(year=year, active=False)
    ent, carry, days = _year_numbers(db, user, year, ("approved", "requested"), extra)
    acc = VacationAccount(year=year, entitlement=ent, carryover=carry)
    for d, v, status in days:
        if status == "requested":
            acc.requested += v
        elif d <= today:
            acc.taken += v
        else:
            acc.planned += v
    expiry = _carry_expiry(db, year)
    used = sum(v for _, v, _ in days)
    if expiry is None or carry <= 0:
        acc.year_end = ent + carry - used
    else:
        acc.carryover_expires = expiry
        usable = min(carry, sum(v for d, v, _ in days if d <= expiry))
        if today > expiry:
            acc.carryover_expired = carry - usable
        else:
            acc.carryover_at_risk = carry - usable
        acc.year_end = ent + usable - used
    return acc


# ---------------------------------------------------------------- Berechtigungen

def can_decide(actor: User, absence: Absence) -> bool:
    if actor.id == absence.user_id:
        return False
    return actor.sees_all or is_approver_of(actor, absence.user)


def can_manage(actor: User, target: User) -> bool:
    """Darf die Abwesenheiten eines anderen sehen und erfassen."""
    return actor.id != target.id and (actor.sees_all or is_approver_of(actor, target))


def recordable_kinds(actor: User, target: User) -> list[str]:
    """Welche Arten 'actor' für 'target' direkt (ohne Antrag) eintragen darf."""
    if actor.id == target.id:
        return ["sick"]
    if actor.sees_all:
        return list(KIND_LABELS)
    if is_approver_of(actor, target):
        return ["sick"]
    return []


def can_cancel(actor: User, absence: Absence, today: date | None = None) -> bool:
    today = today or local_today()
    if absence.status in ("rejected", "cancelled"):
        return False
    if actor.id != absence.user_id:
        return actor.sees_all or is_approver_of(actor, absence.user)
    if absence.status == "requested":
        return True
    # eigener genehmigter Urlaub/Gleitzeittag nur, solange er noch nicht begonnen hat
    return absence.kind in REQUEST_KINDS and absence.start_date > today


def pending_for(db: Session, approver: User) -> list[Absence]:
    """Offene Anträge, über die 'approver' entscheiden darf."""
    q = select(Absence).where(Absence.status == "requested").order_by(Absence.start_date, Absence.id)
    return [a for a in db.scalars(q) if can_decide(approver, a)]


# ---------------------------------------------------------------- Anlegen, Entscheiden, Stornieren

def _validate(db: Session, user: User, kind: str, start: date, end: date, half: bool,
              *, ignore_id: int | None = None) -> Absence:
    if kind not in KIND_LABELS:
        raise AbsenceError("Unbekannte Abwesenheitsart")
    if end < start:
        raise AbsenceError("Das Ende liegt vor dem Beginn")
    if (end - start).days > MAX_DAYS:
        raise AbsenceError("Zeitraum zu lang")
    if half:
        if start != end:
            raise AbsenceError("Halbe Tage nur für einen einzelnen Tag")
        if not sysconfig.rule(db, "allow_half_days", settings.allow_half_days) or kind not in ("vacation", "flextime", "sick"):
            raise AbsenceError("Halbe Tage sind hier nicht möglich")
    if start < user.entry_date or (user.exit_date and end > user.exit_date):
        raise AbsenceError("Zeitraum liegt außerhalb der Beschäftigung")
    if kind in ("vacation", "flextime") and start < account_start(user):
        raise AbsenceError("Zeitraum liegt vor dem Start des Kontos")

    for other in load_absences(db, user.id, start, end, ("requested", "approved")):
        if other.id == ignore_id:
            continue
        if not (kind == "sick" and other.kind in SICK_MAY_OVERLAP):
            raise AbsenceError(
                f"Überschneidet sich mit {KIND_LABELS[other.kind]} ({fmt_range(other)}, "
                f"{STATUS_LABELS[other.status]})")

    a = Absence(user_id=user.id, kind=kind, start_date=start, end_date=end, half_day=half)
    a.user = user
    if kind in ("vacation", "flextime") and not charged_days(db, a):
        raise AbsenceError("Im Zeitraum liegen keine Arbeitstage")
    return a


def _check_vacation(db: Session, user: User, absence: Absence, *, include_self: bool) -> None:
    if absence.kind != "vacation":
        return
    for year in range(absence.start_date.year, absence.end_date.year + 1):
        acc = vacation_account(db, user, year, extra=absence if include_self else None)
        if not acc.active:
            raise AbsenceError(f"Für {year} gibt es noch kein Urlaubskonto")
        if acc.year_end < 0:
            need = sum(v for _, v in charged_days(db, absence, year=year))
            free = acc.year_end + need
            hint = ""
            if acc.carryover_expires and absence.end_date > acc.carryover_expires and acc.carryover:
                hint = f" (Resturlaub aus dem Vorjahr nur bis {_fmt_day(acc.carryover_expires)})"
            raise AbsenceError(
                f"Nicht genug Urlaub {year}: benötigt {fmt_days(need)} Tage, verfügbar "
                f"{fmt_days(max(free, 0))}{hint}")


def request_absence(db: Session, *, actor: User, kind: str, start: date, end: date, half: bool,
                    note: str, ip: str | None) -> Absence:
    """Mitarbeiter beantragt Urlaub oder einen Gleitzeittag."""
    if kind not in REQUEST_KINDS:
        raise AbsenceError("Diese Abwesenheit kann nicht beantragt werden")
    db.execute(select(User.id).where(User.id == actor.id).with_for_update())  # parallele Anträge
    a = _validate(db, actor, kind, start, end, half)
    _check_vacation(db, actor, a, include_self=True)
    a.status = "requested"
    a.note = (note or "").strip()[:500] or None
    a.created_by_id = actor.id
    db.add(a)
    db.flush()
    days = day_count(db, a)
    write_audit(db, "absence_request", actor_id=actor.id, entity_type="absence", entity_id=a.id, ip=ip,
                details={"user_id": actor.id, "kind": kind, "start": start.isoformat(),
                         "end": end.isoformat(), "half": half, "days": days})
    approvers = [u for u in actor.approvers if u.is_active] or _hr_users(db)
    body = (f"{actor.full_name} hat {KIND_LABELS[kind]} beantragt:\n\n"
            f"Zeitraum: {fmt_range(a)}\nArbeitstage: {fmt_days(days)}\n")
    if a.note:
        body += f"Bemerkung: {a.note}\n"
    body += "\nBitte in der Zeiterfassung unter \"Anträge\" genehmigen oder ablehnen."
    mailer.queue(db, [u.email for u in approvers], f"Antrag: {KIND_LABELS[kind]} {actor.full_name}", body)
    return a


def record_absence(db: Session, *, actor: User, target: User, kind: str, start: date, end: date,
                   half: bool, note: str, ip: str | None) -> Absence:
    """Direkt eintragen (ohne Genehmigung): Krankmeldung, Schule, Elternzeit, Nachtrag durch Personal."""
    if kind not in recordable_kinds(actor, target):
        raise AbsenceError("Keine Berechtigung für diese Abwesenheit")
    db.execute(select(User.id).where(User.id == target.id).with_for_update())
    a = _validate(db, target, kind, start, end, half)
    _check_vacation(db, target, a, include_self=True)
    a.status = "approved"
    a.note = (note or "").strip()[:500] or None
    a.created_by_id = actor.id
    a.decided_by_id = actor.id
    a.decided_at = now_utc()
    db.add(a)
    db.flush()
    write_audit(db, "absence_record", actor_id=actor.id, entity_type="absence", entity_id=a.id, ip=ip,
                details={"user_id": target.id, "kind": kind, "start": start.isoformat(),
                         "end": end.isoformat(), "half": half})
    if kind == "sick":
        # Vorgesetzte und Personal informieren - ohne Bemerkung (kann Gesundheitsdaten enthalten)
        to = {u.email for u in target.approvers if u.is_active and u.id != actor.id}
        to |= {u.email for u in _hr_users(db) if u.id != actor.id}
        who = "hat sich" if actor.id == target.id else f"wurde von {actor.full_name}"
        mailer.queue(db, sorted(to), f"Krankmeldung: {target.full_name}",
                     f"{target.full_name} {who} krank gemeldet.\n\nZeitraum: {fmt_range(a)}\n")
    elif actor.id != target.id:
        mailer.queue(db, [target.email], f"{KIND_LABELS[kind]} eingetragen",
                     f"Für dich wurde {KIND_LABELS[kind]} eingetragen: {fmt_range(a)}.\n"
                     f"Eingetragen von: {actor.full_name}\n")
    return a


def decide(db: Session, *, actor: User, absence: Absence, approve: bool, note: str,
           ip: str | None) -> None:
    if not can_decide(actor, absence):
        raise AbsenceError("Keine Berechtigung")
    db.execute(select(User.id).where(User.id == absence.user_id).with_for_update())
    db.refresh(absence)
    if absence.status != "requested":
        raise AbsenceError(f"Antrag ist bereits {STATUS_LABELS[absence.status]}")
    note = (note or "").strip()[:500]
    if approve:
        _check_vacation(db, absence.user, absence, include_self=False)
    elif len(note) < 3:
        raise AbsenceError("Bitte bei einer Ablehnung einen Grund angeben")
    absence.status = "approved" if approve else "rejected"
    absence.decided_by_id = actor.id
    absence.decided_at = now_utc()
    absence.decision_note = note or None
    write_audit(db, "absence_approve" if approve else "absence_reject", actor_id=actor.id,
                entity_type="absence", entity_id=absence.id, ip=ip,
                details={"user_id": absence.user_id, "kind": absence.kind, "note": note})
    word = "genehmigt" if approve else "abgelehnt"
    body = (f"Dein Antrag wurde {word}.\n\n{KIND_LABELS[absence.kind]}: {fmt_range(absence)}\n"
            f"Entschieden von: {actor.full_name}\n")
    if note:
        body += f"Bemerkung: {note}\n"
    mailer.queue(db, [absence.user.email], f"{KIND_LABELS[absence.kind]} {word}", body)


def cancel(db: Session, *, actor: User, absence: Absence, reason: str, ip: str | None) -> None:
    if not can_cancel(actor, absence):
        raise AbsenceError("Stornieren nicht möglich")
    reason = (reason or "").strip()[:500]
    own = actor.id == absence.user_id
    if not own and len(reason) < 3:
        raise AbsenceError("Bitte einen Grund angeben")
    was = absence.status
    absence.status = "cancelled"
    write_audit(db, "absence_cancel", actor_id=actor.id, entity_type="absence", entity_id=absence.id, ip=ip,
                details={"user_id": absence.user_id, "kind": absence.kind, "was": was, "reason": reason})
    label = f"{KIND_LABELS[absence.kind]} {fmt_range(absence)}"
    if own:
        to = [u.email for u in absence.user.approvers if u.is_active]
        if absence.kind == "sick":
            to += [u.email for u in _hr_users(db)]
        mailer.queue(db, to, f"Storniert: {KIND_LABELS[absence.kind]} {absence.user.full_name}",
                     f"{absence.user.full_name} hat storniert: {label}\n")
    else:
        mailer.queue(db, [absence.user.email], f"Storniert: {KIND_LABELS[absence.kind]}",
                     f"Storniert von {actor.full_name}: {label}\nGrund: {reason}\n")


def _hr_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).where(User.role == "hr", User.is_active.is_(True))))


# ---------------------------------------------------------------- Kalender

def calendar_rows(db: Session, viewer: User, users: list[User], start: date, end: date
                  ) -> list[tuple[User, dict[date, tuple[str, str]]]]:
    """Je Mitarbeiter: Tag -> (CSS-Klasse, Text). Kollegen ohne Berechtigung sehen nur 'abwesend'."""
    rows = []
    for u in users:
        full = u.id == viewer.id or viewer.sees_all or is_approver_of(viewer, u)
        days: dict[date, tuple[str, str]] = {}
        for a in load_absences(db, u.id, start, end, ("approved", "requested")):
            d = max(a.start_date, start)
            while d <= min(a.end_date, end):
                if not full:
                    if a.status == "approved":
                        days[d] = ("absent", "abwesend")
                else:
                    cls = a.kind + (" pending" if a.status == "requested" else "")
                    text = KIND_LABELS[a.kind] + (" (beantragt)" if a.status == "requested" else "")
                    if a.half_day:
                        text += ", halber Tag"
                    if d not in days or days[d][0].startswith(("vacation", "flextime")):
                        days[d] = (cls, text)
                d += timedelta(days=1)
        rows.append((u, days))
    return rows
